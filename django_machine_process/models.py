from __future__ import annotations

import json
import os
import socket
import sys
import time
import uuid
from collections.abc import Iterable
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast

from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError, connections, models, transaction
from django.db.models import F, Q, QuerySet
from django.db.models.lookups import IContains
from django.db.models.query_utils import DeferredAttribute
from django.utils import timezone
from django.utils.functional import cached_property
from django_abx_search.pagination.models import PagedQuerySet

from . import detect
from .env_util import is_sensitive_config_key

_psutil: Any | None = None
try:
    import psutil as _psutil_import

    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False
else:
    _psutil = _psutil_import

if TYPE_CHECKING:
    import psutil
else:
    psutil = cast(Any, _psutil)

MACHINE_RECHECK_INTERVAL = 7 * 24 * 60 * 60
NETWORK_INTERFACE_RECHECK_INTERVAL = 1 * 60 * 60
PID_REUSE_WINDOW = timedelta(hours=24)  # Max age for considering a PID match valid
PROCESS_TIMEOUT_GRACE = timedelta(seconds=30)  # Extra margin before force-cleaning timed-out RUNNING rows
START_TIME_TOLERANCE = 5.0  # Seconds tolerance for start time matching


def get_current_pid_namespace() -> str:
    """Identify the local process ID namespace.

    Linux containers can assign the same process ID to different programs.
    """
    try:
        return os.readlink("/proc/self/ns/pid")
    except OSError:
        return f"host:{socket.gethostname()}"


def canonical_binary_name(name: Any) -> str:
    """Trim the supplied name and take the filename when given a path to a program."""
    name = str(name or "").strip()
    if "/" in name or "\\" in name or name.startswith("~"):
        return Path(name).expanduser().name
    return name


class ModelWithHealthStats(models.Model):
    """Inherit the success and failure counters and provide a `modified_at` field. Record each outcome with `increment_health_stats()`."""

    num_uses_failed = models.PositiveIntegerField(default=0)
    num_uses_succeeded = models.PositiveIntegerField(default=0)

    class Meta:
        abstract = True

    @property
    def admin_change_url(self) -> str:
        return f"/admin/{self._meta.app_label}/{self._meta.model_name}/{self.pk}/change/"

    @property
    def health(self) -> int:
        # Percentage of successful uses, rounded to a whole number. Returns zero before the first use.
        total = max(self.num_uses_failed + self.num_uses_succeeded, 1)
        return round((self.num_uses_succeeded / total) * 100)

    def increment_health_stats(self, success: bool):
        # Increment the success or failure count in the database. Reload the instance to see the new count.
        field = "num_uses_succeeded" if success else "num_uses_failed"
        type(self).objects.filter(pk=self.pk).update(
            **{
                field: F(field) + 1,
                "modified_at": timezone.now(),
            },
        )


def sanitize_machine_config(config: dict[str, Any] | None, *, lib_dir: str | Path | None = None) -> dict[str, Any]:
    """Return a copy of machine settings without empty or missing `*_BINARY` paths.

    Bare command names and existing paths outside the library directory are preserved.
    """
    if not isinstance(config, dict):
        return {}

    sanitized = dict(config)
    for key, value in list(sanitized.items()):
        if not str(key).endswith("_BINARY"):
            continue
        if not isinstance(value, str):
            continue
        value = value.strip()
        if not value:
            sanitized.pop(key, None)
            continue
        if "/" in value or value.startswith("~"):
            try:
                path = Path(value).expanduser()
                if not path.exists():
                    sanitized.pop(key, None)
                    continue
            except OSError:
                sanitized.pop(key, None)
    return sanitized


class MachineManager(models.Manager):
    def current(self) -> Machine:
        return self.model.current()


class Machine(ModelWithHealthStats):
    """Subclass this model to identify the computer that runs each command.

    Call `Machine.current()` before creating a process. On first use it looks up the host ID, creates a row
    if needed and refreshes stale hardware and operating system details. Later calls reuse the cached row.
    Use `current_readonly()` for a lookup without writes.
    """

    emoji: str = "🖥️"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    modified_at = models.DateTimeField(auto_now=True)
    guid = models.CharField(max_length=64, default=None, null=False, unique=True, editable=False)
    hostname = models.CharField(max_length=63, default=None, null=False)
    hw_in_docker = models.BooleanField(default=False, null=False)
    hw_in_vm = models.BooleanField(default=False, null=False)
    hw_manufacturer = models.CharField(max_length=63, default=None, null=False)
    hw_product = models.CharField(max_length=63, default=None, null=False)
    hw_uuid = models.CharField(max_length=255, default=None, null=False)
    os_arch = models.CharField(max_length=15, default=None, null=False)
    os_family = models.CharField(max_length=15, default=None, null=False)
    os_platform = models.CharField(max_length=63, default=None, null=False)
    os_release = models.CharField(max_length=63, default=None, null=False)
    os_kernel = models.CharField(max_length=255, default=None, null=False)
    stats = models.JSONField(default=dict, null=True, blank=True)
    config = models.JSONField(
        default=dict,
        null=True,
        blank=True,
        help_text="Machine-specific config overrides.",
    )
    num_uses_failed = models.PositiveIntegerField(default=0)
    num_uses_succeeded = models.PositiveIntegerField(default=0)

    objects = MachineManager()  # pyright: ignore[reportIncompatibleVariableOverride]
    networkinterface_set: models.Manager[NetworkInterface]

    class Meta(ModelWithHealthStats.Meta):
        abstract = True

    _current = None
    get_host_guid = staticmethod(detect.get_host_guid)
    get_vm_info: staticmethod[[], dict[str, Any]] = staticmethod(detect.get_vm_info)
    get_host_stats: staticmethod[[], dict[str, Any]] = staticmethod(detect.get_host_stats)
    initial_config = staticmethod(dict)

    @classmethod
    def identity_filter(cls, guid):
        return Q(guid=guid)

    def needs_recheck(self):
        return timezone.now() >= self.modified_at + timedelta(seconds=MACHINE_RECHECK_INTERVAL)

    def reconcile_config(self):
        """Override this method to apply external settings when the local machine is first loaded."""

    @classmethod
    def current_readonly(cls, *, fields: Iterable[str] | None = None) -> Self | None:
        """Find the local machine without registering it.

        Returns `None` if absent. Supply field names to load only those fields and the machine identifier.
        """
        guid = cls.get_host_guid()
        machines = cls.objects.filter(cls.identity_filter(guid))
        if fields is not None:
            # Frequent liveness checks need identity only, not config/stats JSON
            # and hardware details. Keep GUID loaded for the existing preference
            # when both legacy and architecture-specific records match.
            machines = machines.only(*fields, "guid")

        def is_legacy(machine: Machine) -> bool:
            return machine.guid != guid

        return min(machines, key=is_legacy, default=None)

    @classmethod
    def current(cls) -> Self:
        """Get or register the local machine.

        The first call checks for stale hardware details and later calls reuse the cached instance.
        """
        if cls._current is not None:
            return cls._current

        # Host detection, sanitation, and config reconciliation run only on
        # initial registration, never on cached reads.
        machine = cls.current_readonly()
        if machine is None:
            machine, _ = cls.objects.get_or_create(
                guid=cls.get_host_guid(),
                defaults=dict(
                    hostname=socket.gethostname(),
                    config=cls.initial_config(),
                    **detect.get_os_info(),
                    **cls.get_vm_info(),
                    stats=cls.get_host_stats(),
                ),
            )

        needs_recheck = machine.needs_recheck()
        machine.reconcile_config()
        if needs_recheck:
            for key, value in {
                "hostname": socket.gethostname(),
                **detect.get_os_info(),
                **cls.get_vm_info(),
                "stats": cls.get_host_stats(),
            }.items():
                setattr(machine, key, value)
            machine.save(
                update_fields=[
                    "hostname",
                    "hw_in_docker",
                    "hw_in_vm",
                    "hw_manufacturer",
                    "hw_product",
                    "hw_uuid",
                    "os_arch",
                    "os_family",
                    "os_platform",
                    "os_release",
                    "os_kernel",
                    "stats",
                    "modified_at",
                ],
            )
        machine = cls._sanitize_config(machine)
        # Publish only after initialization is complete.
        cls._current = machine
        return machine

    @classmethod
    def _sanitize_config(cls, machine: Self) -> Self:
        sanitized = sanitize_machine_config(machine.config)
        current = machine.config or {}
        if sanitized != current:
            machine.config = sanitized
            machine.save(update_fields=["config", "modified_at"])
        return machine

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        update_fields = kwargs.get("update_fields")
        if type(self)._current is not None and type(self)._current.pk == self.pk:
            for field in self._meta.concrete_fields:
                if field.attname in self.__dict__ and (update_fields is None or field.name in update_fields):
                    setattr(type(self)._current, field.attname, self.__dict__[field.attname])


class NetworkInterfaceManager(models.Manager):
    def current(self) -> NetworkInterface:
        return self.model.current()


class NetworkInterface(ModelWithHealthStats):
    """Subclass this model to record which network a machine used.

    Call `NetworkInterface.current()` when a job needs the local and public IP addresses and DNS server. It
    reuses the last known interface or detects and saves one. Pass `refresh=True` to check for changes once
    cached details expire. Detection may contact an external service.
    """

    emoji: str = "🌐"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    modified_at = models.DateTimeField(auto_now=True)
    machine = models.ForeignKey("Machine", on_delete=models.CASCADE, default=None, null=False)
    mac_address = models.CharField(max_length=17, default=None, null=False, editable=False)
    ip_public = models.GenericIPAddressField(default=None, null=False, editable=False)
    ip_local = models.GenericIPAddressField(default=None, null=False, editable=False)
    dns_server = models.GenericIPAddressField(default=None, null=False, editable=False)
    hostname = models.CharField(max_length=63, default="", null=False)
    iface = models.CharField(max_length=15, default="", null=False)
    # Keep historical values in existing databases after removing geolocation.
    isp = models.CharField(max_length=63, default="", null=False)
    city = models.CharField(max_length=63, default="", null=False)
    region = models.CharField(max_length=63, default="", null=False)
    country = models.CharField(max_length=63, default="", null=False)
    objects = NetworkInterfaceManager()  # pyright: ignore[reportIncompatibleVariableOverride]
    machine_id: uuid.UUID

    class Meta(ModelWithHealthStats.Meta):
        abstract = True
        unique_together = (("machine", "ip_public", "ip_local", "dns_server"),)
        constraints = [
            models.UniqueConstraint(
                fields=["machine", "ip_public", "ip_local", "dns_server"],
                name="unique_network_interface_identity",
            ),
        ]

    _current = None
    get_host_network: staticmethod[[], dict[str, Any]] = staticmethod(detect.get_host_network)

    @classmethod
    def current(cls, refresh: bool = False) -> Self:
        """Return the latest known interface for this machine.

        If none exists, discover it. Set `refresh=True` to repeat detection when the cached information is old.
        """
        machine = cls._meta.get_field("machine").related_model.current()
        if cls._current and cls._current.machine_id == machine.id:
            if not refresh:
                # Callers that pass refresh=False are asking for attribution to
                # the currently known interface, not for public-IP probing.
                # Maintenance paths create many short-lived services per run;
                # expiring this in-memory object by age forced every job to
                # hit external network APIs even though Process rows only need
                # a stable existing FK. Active downloading paths opt into live
                # detection with refresh=True.
                return cls._current
            if timezone.now() < cls._current.modified_at + timedelta(seconds=NETWORK_INTERFACE_RECHECK_INTERVAL):
                return cls._current
        cls._current = None

        if not refresh:
            cls._current = cls.objects.filter(machine=machine).order_by("-modified_at", "-created_at").first()
            if cls._current is not None:
                return cls._current

        net_info = cls.get_host_network()
        lookup = dict(
            machine=machine,
            ip_public=net_info.pop("ip_public"),
            ip_local=net_info.pop("ip_local"),
            dns_server=net_info.pop("dns_server"),
        )
        cls._current = cls.objects.filter(**lookup).order_by("-modified_at", "-created_at").first()
        if cls._current is None:
            try:
                cls._current = cls.objects.create(**lookup, **net_info)
            except IntegrityError:
                cls._current = cls.objects.filter(**lookup).order_by("-modified_at", "-created_at").first()
                if cls._current is None:
                    raise
        else:
            # Avoid update_or_create() here: command startup calls this before
            # leadership handoff, and SQLite should not take a write lock unless
            # the cached interface metadata is actually stale.
            stale = timezone.now() >= cls._current.modified_at + timedelta(seconds=NETWORK_INTERFACE_RECHECK_INTERVAL)
            if refresh or stale:
                updates = ["modified_at"]
                for key, value in net_info.items():
                    if cls._current.__dict__.get(key) != value:
                        setattr(cls._current, key, value)
                        updates.append(key)
                # Renew an expired check even on a stable network. Otherwise
                # every later job blocks on public IP detection again.
                if stale or len(updates) > 1:
                    cls._current.save(update_fields=updates)
        assert cls._current is not None
        return cls._current


class BinaryManager(models.Manager.from_queryset(PagedQuerySet)):  # ty: ignore[unsupported-base]
    # Look up program installations through `Binary.objects`.

    def get_valid_binary(self, name: str, machine: Machine | None = None) -> Binary | None:
        # Find the most recently updated record with that name and a saved path.
        #
        # Defaults to the current machine and returns `None` if no record matches.
        machine = machine or self.model._meta.get_field("machine").related_model.current()
        return (
            self.filter(
                machine=machine,
                name__iexact=name,
            )
            .exclude(abspath="")
            .exclude(abspath__isnull=True)
            .order_by("-modified_at")
            .first()
        )


class Binary(ModelWithHealthStats):
    """Subclass this model to track installed programs and pending installations per machine.

    Link a `Process` to the specific program it ran. The path, version and checksum distinguish
    installations, so older commands keep their original program details.
    """

    emoji: str = "🔧"

    if TYPE_CHECKING:
        process_set: models.Manager[Process]

    class StatusChoices(models.TextChoices):
        QUEUED = "queued", "Queued"
        INSTALLED = "installed", "Installed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    modified_at = models.DateTimeField(auto_now=True)
    machine = models.ForeignKey("Machine", on_delete=models.CASCADE, null=False)

    # Binary metadata
    name = models.CharField(max_length=63, default="", null=False, blank=True, db_index=True)
    binproviders = models.CharField(
        max_length=127,
        default="env",
        null=False,
        blank=True,
        help_text="Comma-separated list of allowed providers: apt,brew,pip,npm,env",
    )
    overrides = models.JSONField(
        default=dict,
        blank=True,
        help_text="Provider-specific overrides: {'apt': {'install_args': ['pkg']}, ...}",
    )

    # Installation results (populated after installation)
    binprovider = models.CharField(
        max_length=31,
        default="",
        null=False,
        blank=True,
        help_text="Provider that successfully installed this binary",
    )
    abspath = models.CharField(max_length=255, default="", null=False, blank=True)
    version = models.CharField(max_length=32, default="", null=False, blank=True)
    sha256 = models.CharField(max_length=64, default="", null=False, blank=True)

    # Durable queue lifecycle fields

    status = models.CharField(choices=StatusChoices.choices, default=StatusChoices.QUEUED, max_length=16, db_index=True)
    retry_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        default=timezone.now,
        help_text="When to retry this binary installation",
    )

    # Health stats
    num_uses_failed = models.PositiveIntegerField(default=0)
    num_uses_succeeded = models.PositiveIntegerField(default=0)

    machine_id: uuid.UUID

    objects: ClassVar[BinaryManager] = BinaryManager()  # pyright: ignore[reportIncompatibleVariableOverride]

    class Meta:
        abstract = True
        verbose_name = "Binary"
        verbose_name_plural = "Binaries"
        unique_together = (("machine", "name", "abspath", "version", "sha256"),)

    def __str__(self) -> str:
        return f"{self.name}@{self.binprovider}+{self.abspath}@{self.version}"

    @property
    def is_valid(self) -> bool:
        """True when the record has a path and its status is installed."""
        return bool(self.abspath) and self.status == self.StatusChoices.INSTALLED

    @property
    def can_install(self) -> bool:
        # True when the record has a program name and installation providers.
        return bool(self.name and self.binproviders)

    @cached_property
    def binary_info(self) -> dict:
        # A cached dictionary of the program name, path, version, provider and installation status.
        return {
            "name": self.name,
            "abspath": self.abspath,
            "version": self.version,
            "binprovider": self.binprovider,
            "is_valid": self.is_valid,
        }

    @property
    def output_dir(self):
        return Path(self.abspath).parent if self.abspath else None

    @classmethod
    def from_json(cls, record: dict[str, Any], overrides: dict[str, Any] | None = None):
        """Call after discovering a program or requesting installation.

        Pass a dictionary with `name` and either `abspath` for an installed program or `binproviders` to queue
        installation. This creates or updates the local machine’s record and returns it, or returns `None` for
        incomplete input.
        """
        name = canonical_binary_name(record.get("name"))
        if not name:
            return None

        from abxpkg.config import resolve_env_projection

        abspath = record.get("abspath") or ""
        if abspath:
            # Keep virtualenv launchers intact when resolving projected paths.
            abspath = resolve_env_projection(abspath)
        if not abspath and "binproviders" not in record and "overrides" not in record:
            return None

        defaults = {
            "binprovider": record.get("binprovider", "env"),
            "status": cls.StatusChoices.INSTALLED if abspath else cls.StatusChoices.QUEUED,
        }
        # A new request is due by default. A repeated one may already be
        # claimed by a worker, so only a completed installation clears its lease.
        if abspath:
            defaults["retry_at"] = None
        if "binproviders" in record:
            defaults["binproviders"] = record["binproviders"]
        if "overrides" in record:
            defaults["overrides"] = record["overrides"] if isinstance(record["overrides"], dict) else {}

        # A name is not an installation identity: migrations and multiple
        # providers legitimately keep several paths/versions of the same tool.
        # Match the model's unique key so registration cannot overwrite binary
        # metadata referenced by historical Processes or raise MultipleObjectsReturned.
        # A resolved path is sufficient; the CLI deliberately permits no version.
        binary, _ = cls.objects.update_or_create(
            machine=cls._meta.get_field("machine").related_model.current(),
            name=name,
            abspath=abspath,
            version=record.get("version") or "",
            sha256=record.get("sha256") or "",
            defaults=defaults,
        )

        return binary

    def _allowed_binproviders(self) -> set[str] | None:
        # Return the allowed binproviders for this binary, or None for wildcard.
        providers = str(self.binproviders or "").strip()
        if not providers or providers == "*":
            return None
        return {provider.strip() for provider in providers.split(",") if provider.strip()}

    def symlink_to_lib_bin(self, lib_bin_dir: str | Path) -> Path | None:
        # Expose the program under its command name in the given directory.
        #
        # This can replace an existing file. Returns the resulting path or `None` on failure.
        import sys
        from pathlib import Path

        if not self.abspath:
            return None

        binary_abspath = Path(self.abspath).resolve()
        lib_bin_dir = Path(lib_bin_dir).resolve()
        binary_parts = binary_abspath.parts
        try:
            app_index = next(index for index, part in enumerate(binary_parts) if part.endswith(".app"))
        except StopIteration:
            app_index = -1

        # Create the derived convenience bin dir if it doesn't exist.
        try:
            lib_bin_dir.mkdir(parents=True, exist_ok=True)
        except (OSError, PermissionError) as e:
            print(f"Failed to create lib/bin convenience dir {lib_bin_dir}: {e}", file=sys.stderr)
            return None

        # Expose the canonical Binary.name in the convenience bin dir. Some providers point
        # abspath at implementation files like cli.js or manifest.json; those
        # are valid targets, but they are not user-facing binary names.
        binary_name = canonical_binary_name(self.name) or binary_abspath.name
        symlink_path = lib_bin_dir / binary_name

        if app_index != -1 and len(binary_parts) > app_index + 2 and binary_parts[app_index + 1 : app_index + 3] == ("Contents", "MacOS"):
            if symlink_path.exists() or symlink_path.is_symlink():
                try:
                    symlink_path.unlink()
                except (OSError, PermissionError) as e:
                    print(f"Failed to remove existing file at {symlink_path}: {e}", file=sys.stderr)
                    return None
            return binary_abspath

        # Remove existing symlink/file if it exists
        if symlink_path.exists() or symlink_path.is_symlink():
            try:
                # Check if it's already pointing to the right place
                if symlink_path.is_symlink() and symlink_path.resolve() == binary_abspath:
                    # Already correctly symlinked, nothing to do
                    return symlink_path

                # Remove old symlink/file
                symlink_path.unlink()
            except (OSError, PermissionError) as e:
                print(f"Failed to remove existing file at {symlink_path}: {e}", file=sys.stderr)
                return None

        # Create new symlink
        try:
            symlink_path.symlink_to(binary_abspath)
            return symlink_path
        except (OSError, PermissionError) as e:
            print(f"Failed to create symlink {symlink_path} -> {binary_abspath}: {e}", file=sys.stderr)
            return None

    def symlink_to_lib_bin_after_commit(self, lib_bin_dir: str | Path) -> None:
        # Create the command link after the database transaction commits.
        #
        # Reload the saved path so rolled-back changes cannot affect the filesystem.
        binary_id = self.id
        lib_bin_path = Path(lib_bin_dir)

        def create_symlink() -> None:
            binary = type(self).objects.filter(id=binary_id).first()
            if binary is not None:
                binary.symlink_to_lib_bin(lib_bin_path)

        transaction.on_commit(create_symlink)


class ProcessEnv(DeferredAttribute):
    # Keep Process.env lazy, including on a Process loaded by select_related().

    def __set__(self, instance, values):
        # A data descriptor also runs for non-deferred fields in __dict__.
        vars(instance)["env"] = values
        # Assignment replaces the entire environment. Preserve the inherited
        # keys so save() can detach when the replacement omits one of them.
        if not instance._state.adding:
            vars(instance)["_env_replaced"] = True

    def __get__(self, instance, cls=None):
        values = super().__get__(instance, cls)
        if instance is None:
            return values
        process = cast("Process", instance)
        if not process.config_set_id:
            return values
        # Cache the actual dict so callers can still use process.env.update().
        # A field assignment or refresh_from_db replaces the dict.
        fields = vars(process)
        if fields.get("_env_config_id") != process.config_set_id:
            fields["_env_config"] = cast("ConfigSet", process.config_set).get_config()
            fields["_env_config_id"] = process.config_set_id
            if not fields.get("_env_replaced"):
                # Nested edits must not change the comparison used by pre_save.
                values = fields["env"] = deepcopy(fields["_env_config"]) | values
        return values


class ProcessEnvField(models.JSONField):
    descriptor_class = ProcessEnv

    def deconstruct(self):
        # The existing JSON column only needs a different Python accessor.
        name, _, args, kwargs = super().deconstruct()
        return name, "django.db.models.JSONField", args, kwargs

    def pre_save(self, model_instance, add):
        env = super().pre_save(model_instance, add)
        # Saving a Process after reading env must not copy shared keys back.
        if cast("Process", model_instance).config_set_id:
            return model_instance.config_set.overrides(env, vars(model_instance)["_env_config"])
        return env


@ProcessEnvField.register_lookup
class ProcessEnvContains(IContains):
    def as_sql(self, compiler, connection):
        inline, params = super().as_sql(compiler, connection)
        if not self.rhs_is_direct_value() or not isinstance(self.lhs, models.expressions.Col):
            return inline, params
        # Find matching keys once, then pass them only to children that
        # still inherit them. A raw search of all parents would resurrect
        # removed settings. Keep this subquery independent of Process rows.
        alias = compiler.quote_name(self.lhs.alias)
        # The concrete app owns both tables. Respect custom db_table names and quote
        # them separately from the ORM alias used for this particular join.
        process = self.lhs.target.model
        process_table = connection.ops.quote_name(process._meta.db_table)
        config_table = connection.ops.quote_name(process._meta.get_field("config_set").related_model._meta.db_table)
        if connection.vendor == "postgresql":
            entries = "jsonb_each_text(c.config)"
            inherited = "NOT (c.config ? m.key OR c.removed_keys ? m.key)"
            # Keep the recursive CTE out of a correlated PostgreSQL subplan.
            predicate = f"{alias}.id IN"
            visible = f"""
                SELECT p.id FROM {process_table} p JOIN matches m ON p.config_set_id = m.id
                WHERE NOT (p.env ? m.key)
            """
        else:
            entries = "json_each(c.config)"
            inherited = """
                NOT EXISTS (SELECT 1 FROM json_each(c.config) WHERE key = m.key)
                AND NOT EXISTS (SELECT 1 FROM json_each(c.removed_keys) WHERE value = m.key)
            """
            # SQLite indexes the materialized matches by id. Check inline
            # overrides only for matching keys, without another Process scan.
            predicate = "EXISTS"
            visible = f"""
                SELECT 1 FROM matches m WHERE m.id = {alias}.config_set_id
                AND NOT EXISTS (SELECT 1 FROM json_each({alias}.env) WHERE key = m.key)
            """
        sql = rf"""
            ({inline} OR {predicate} (
                WITH RECURSIVE matches(id, key) AS MATERIALIZED (
                    SELECT c.id, entry.key FROM {config_table} c, {entries} entry
                    WHERE UPPER(entry.key) LIKE UPPER(%s) ESCAPE '\'
                        OR UPPER(CAST(entry.value AS text)) LIKE UPPER(%s) ESCAPE '\'
                    UNION ALL
                    SELECT c.id, m.key FROM {config_table} c
                    JOIN matches m ON c.parent_id = m.id WHERE {inherited}
                )
                {visible}
            ))
        """
        term = "%" + connection.ops.prep_for_like_query(str(self.rhs)) + "%"
        return sql, (*params, term, term)


class ProcessQuerySet(PagedQuerySet):
    def update(self, **kwargs):
        # A direct environment replacement must detach the prior inherited keys.
        if "env" in kwargs and "config_set" not in kwargs and "config_set_id" not in kwargs:
            kwargs["config_set_id"] = None
        return super().update(**kwargs)


class ProcessManager(models.Manager.from_queryset(ProcessQuerySet)):
    # Find running programs through `Process.objects`.

    def current(self) -> Process:
        # Get the Process record for the current OS process.
        return self.model.current()

    def get_by_pid(self, pid: int, machine: Machine | None = None) -> Process | None:
        # Look up a running process by its local operating system ID.
        #
        # Return `None` if the recorded start time does not match or the process cannot be verified.
        if not PSUTIL_AVAILABLE:
            return None

        machine = machine or self.model._meta.get_field("machine").related_model.current()

        # Get the actual process start time from OS
        try:
            os_proc = psutil.Process(pid)
            os_start_time = os_proc.create_time()
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            # Process doesn't exist - any DB record with this PID is stale
            return None

        # Query candidates: same machine, same PID, still RUNNING
        candidates = self.filter(
            machine=machine,
            pid=pid,
            status=self.model.StatusChoices.RUNNING,
        ).order_by("-started_at")

        current_pid_namespace = get_current_pid_namespace()
        for candidate in candidates:
            if candidate.get_process_env_value(candidate.pid_namespace_key) not in (None, current_pid_namespace):
                continue
            # Validate start time matches (within tolerance)
            if candidate.started_at:
                db_start_time = candidate.started_at.timestamp()
                if abs(db_start_time - os_start_time) < START_TIME_TOLERANCE:
                    return candidate

        return None


class Process(models.Model):
    """Each [process record](django_machine_process/models.py) stores the argument list in `cmd` and a directory for `stdout.log` and `stderr.log` in `pwd`. Set `parent` to link related runs. Pass `cwd` to `launch()` to run a command in a different directory.

    ```python
    check = Process.objects.create(machine=run.machine, binary=binary, cmd=run.cmd, pwd=mkdtemp())
    check.launch(background=True)
    exit_code = check.wait(timeout=60)
    for line in check.tail_stdout(lines=20):
        print(line)
    ```

    - **Read output** · `launch()` waits for completion by default. For a background run, call `poll()` to check
      for an exit code or `wait()` to wait for it. Follow output with `tail_stdout(follow=True)` and
      `tail_stderr(follow=True)`.
    - **Monitor local commands** · Check `get_cpu_percent()` and `get_memory_info()`. Use `terminate()` to stop a
      single command or `kill_tree()` to include its descendants.
    - **Track a command already running** · Call `Process.current()` inside a Python command and `mark_exited()`
      at shutdown. Run `Process.cleanup_stale_running()` on each machine to reconcile records left by interrupted
      jobs.
    - **Customize Django admin** · Override `toolbar_title` or `change_diagram` in the [change form](django_machine_process/templates/django_machine_process/change_form.html). The [diagram](django_machine_process/templates/django_machine_process/change_diagram.html) links to child processes and a [list of programs](django_machine_process/templates/django_machine_process/change_list.html) filtered by machine and provider.
    """

    _current = None
    pid_namespace_key = "_PID_NAMESPACE"
    stdout_file_key = "_STDOUT_FILE"
    stderr_file_key = "_STDERR_FILE"
    process_env_keys = frozenset({pid_namespace_key, stdout_file_key, stderr_file_key})
    unmanaged_types = ()
    successful_exit_codes = (0,)
    emoji: str = "⚙️"

    class StatusChoices(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        EXITED = "exited", "Exited"

    # Concrete models can replace the closed choices enum while keeping
    # the roles used for process detection and cleanup.
    if TYPE_CHECKING:
        TypeChoices = models.TextChoices
    else:

        class TypeChoices(models.TextChoices):
            WORKER = "worker", "Worker"
            CLI = "cli", "CLI"
            BINARY = "binary", "Binary"

    # A long-lived worker can legitimately outlive an individual command's timeout.
    timeout_types: ClassVar[tuple[str, ...]] = (TypeChoices.BINARY,)

    # Primary fields
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    modified_at = models.DateTimeField(auto_now=True)

    # Machine FK - required (every process runs on a machine)
    machine = models.ForeignKey(
        "Machine",
        on_delete=models.CASCADE,
        null=False,
        related_name="process_set",
        help_text="Machine where this process executed",
    )

    # Parent process (optional)
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="children",
        help_text="Parent process that spawned this process",
    )

    process_type = models.CharField(
        max_length=16,
        choices=TypeChoices.choices,
        default=TypeChoices.CLI,
        db_index=True,
        help_text="Type of process (cli, worker, binary)",
    )

    worker_type = models.CharField(
        max_length=32,
        default="",
        null=False,
        blank=True,
        db_index=True,
        help_text="Worker role name for worker/orchestrator subprocesses",
    )

    # Execution metadata
    pwd = models.CharField(
        max_length=512,
        default="",
        null=False,
        blank=True,
        help_text="Working directory for process execution",
    )
    cmd = models.JSONField(
        default=list,
        null=False,
        blank=True,
        help_text="Command as array of arguments",
    )
    # Reverse lookups are unindexed. Batch them when deleting process history.
    config_set = models.ForeignKey(
        "ConfigSet",
        null=True,
        blank=True,
        editable=False,
        db_index=False,
        on_delete=models.PROTECT,
        related_name="processes",
    )
    config_set_id: uuid.UUID | None
    env = ProcessEnvField(
        default=dict,
        null=False,
        blank=True,
        help_text="Environment variables for process",
    )
    timeout = models.IntegerField(
        default=120,
        null=False,
        help_text="Timeout in seconds",
    )

    # Process results
    pid = models.IntegerField(
        default=None,
        null=True,
        blank=True,
        help_text="OS process ID",
    )
    exit_code = models.IntegerField(
        default=None,
        null=True,
        blank=True,
        help_text="Process exit code (0 = success)",
    )
    stdout = models.TextField(
        default="",
        null=False,
        blank=True,
        help_text="Standard output from process",
    )
    stderr = models.TextField(
        default="",
        null=False,
        blank=True,
        help_text="Standard error from process",
    )

    # Timing
    started_at = models.DateTimeField(
        default=None,
        null=True,
        blank=True,
        help_text="When process was launched",
    )
    ended_at = models.DateTimeField(
        default=None,
        null=True,
        blank=True,
        help_text="When process completed/terminated",
    )

    # Optional FKs
    binary = models.ForeignKey(
        "Binary",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="process_set",
        help_text="Binary used by this process",
    )
    iface = models.ForeignKey(
        "NetworkInterface",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="process_set",
        help_text="Network interface used by this process",
    )

    # Durable process lifecycle fields
    status = models.CharField(
        max_length=16,
        choices=StatusChoices.choices,
        default=StatusChoices.QUEUED,
        db_index=True,
    )
    retry_at = models.DateTimeField(
        default=timezone.now,
        null=True,
        blank=True,
        db_index=True,
        help_text="When to retry this process",
    )

    machine_id: uuid.UUID
    parent_id: uuid.UUID | None
    binary_id: uuid.UUID | None
    iface_id: uuid.UUID | None
    children: models.QuerySet[Process]
    objects = ProcessManager()  # pyright: ignore[reportIncompatibleVariableOverride]

    class Meta:
        abstract = True
        verbose_name = "Process"
        verbose_name_plural = "Processes"

    @classmethod
    def _detect_process_type(cls) -> str:
        return cls.TypeChoices.CLI

    @classmethod
    def current_env(cls):
        return {cls.pid_namespace_key: get_current_pid_namespace()}

    def unowned_exit_code(self) -> int:
        return 0

    def __str__(self) -> str:
        cmd_str = " ".join(self.cmd[:3]) if self.cmd else "(no cmd)"
        return f"Process[{self.id}] {cmd_str} ({self.status})"

    def save(self, *args, **kwargs):
        fields = kwargs.get("update_fields")
        if (fields is None or "env" in fields) and "env" in vars(self) and self.config_set_id:
            # Deleting an inherited key requires a complete replacement. History
            # remains available to every other Process sharing the ConfigSet.
            env = self.env
            if not vars(self)["_env_config"].keys() <= env.keys():
                self.config_set = None
                if fields is not None:
                    kwargs["update_fields"] = {*fields, "config_set"}

        super().save(*args, **kwargs)

    def get_process_env_value(self, key):
        # Log paths and retention only need inline keys.
        # Reading the resolved env here would fetch a deferred config_set_id
        # for every owner, even when checking an ordinary running process.
        env = vars(self)["env"] if key in self.process_env_keys and "env" in vars(self) else self.env
        return env.get(key) if isinstance(env, dict) else None

    # Properties that delegate to related objects
    @property
    def cmd_version(self) -> str:
        # Version of the linked program, or an empty string when no program is linked.
        return self.binary.version if self.binary else ""

    @property
    def bin_abspath(self) -> str:
        # Path of the linked program, or an empty string when no program is linked.
        return self.binary.abspath if self.binary else ""

    def safe_update(self, update_fields: dict[str, Any], *, refresh: bool = True, extra_filter: dict[str, Any] | None = None) -> bool:
        # Write fields only if the row’s modification time still matches and any extra filters pass.
        #
        # Return whether the database accepted the update.
        values = dict(update_fields)
        values.setdefault("modified_at", timezone.now())
        queryset = type(self).objects.filter(pk=self.pk, modified_at=self.modified_at)
        if extra_filter:
            queryset = queryset.filter(**extra_filter)
        updated = queryset.update(**values)
        if refresh:
            try:
                self.refresh_from_db()
            except type(self).DoesNotExist:
                pass
        return updated == 1

    def update_and_requeue(self, **kwargs) -> bool:
        # Save changes only if `modified_at` and `retry_at` still match.
        #
        # Pass a new `retry_at` to schedule the next attempt.
        return self.safe_update(
            dict(kwargs),
            extra_filter={"retry_at": self.retry_at},
        )

    def mark_running(
        self,
        *,
        process_type: str | None = None,
        pwd: str | Path | None = None,
        worker_type: str = "",
        timeout: int | None = None,
        **fields: object,
    ) -> None:
        """Mark the record as running, clear its retry time and save any supplied details about its role."""
        updates = ["status", "retry_at", "modified_at"]
        self.status = self.StatusChoices.RUNNING
        self.retry_at = None
        pid_namespace = get_current_pid_namespace()
        if self.get_process_env_value(self.pid_namespace_key) != pid_namespace:
            self.env = {**self.env, self.pid_namespace_key: pid_namespace}
            updates.append("env")
        if process_type is not None and self.process_type != process_type:
            self.process_type = process_type
            updates.append("process_type")
        if worker_type and self.worker_type != worker_type:
            self.worker_type = worker_type
            updates.append("worker_type")
        if pwd is not None and self.pwd != str(pwd):
            self.pwd = str(pwd)
            updates.append("pwd")
        # Save concrete model fields in the same write so observers see them
        # as soon as the process becomes visible as running.
        for name, value in fields.items():
            if value is not None and getattr(self, name) != value:
                setattr(self, name, value)
                updates.append(name)
        if timeout is not None and self.timeout != timeout:
            self.timeout = timeout
            updates.append("timeout")
        self.save(update_fields=updates)

    def heartbeat(self) -> None:
        """Update the modification time so monitors can see that a worker is still active."""
        self.save(update_fields=["modified_at"])

    def mark_exited(self, *, exit_code: int = 0) -> None:
        """Record the exit code and end time, then clear the retry time."""
        if self.status == self.StatusChoices.EXITED and self.exit_code == exit_code:
            return
        self.status = self.StatusChoices.EXITED
        self.exit_code = exit_code
        self.ended_at = self.ended_at or timezone.now()
        self.retry_at = None
        self.save(update_fields=["status", "exit_code", "ended_at", "retry_at", "modified_at"])

    # =========================================================================
    # Process.current() and hierarchy methods
    # =========================================================================

    @classmethod
    def current_readonly(cls) -> Self | None:
        """Return the cached record for the current process, or `None` if it has not registered in this interpreter."""
        if cls._current is not None and cls._current.pid == os.getpid():
            return cls._current
        return None

    @classmethod
    def current(cls) -> Self:
        """Call from a running Python command to register the command itself.

        The first call matches the process ID and start time against saved records or creates a row with the
        command, machine and parent. Later calls reuse that record. Call `mark_exited()` on shutdown to save the
        exit code and end time.
        """

        current_pid = os.getpid()

        # This is process identity, not a health check. A live Python process
        # cannot reuse its own PID, and a fork fails current_readonly's PID
        # check. Expiring this cache by modified_at made every call after 60s
        # query the database and touch logs until something else saved the row.
        # Explicit lifecycle/recovery code owns liveness and interface refresh.
        cached = cls.current_readonly()
        if cached is not None:
            return cached
        cls._current = None

        machine = cls._meta.get_field("machine").related_model.current()
        # Process identity must also work offline. Discovering a fresh interface
        # probes the public IP over DNS/HTTPS, delaying every first CLI/server
        # start. Reuse known attribution here; network services
        # explicitly discover/refresh it before doing network work.
        iface = machine.networkinterface_set.all().order_by("-modified_at", "-created_at").first()

        # Get actual process start time from OS for validation
        os_start_time = None
        if PSUTIL_AVAILABLE:
            try:
                os_proc = psutil.Process(current_pid)
                os_start_time = os_proc.create_time()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        # Try to find existing Process for this PID on this machine
        # Filter by: machine + PID + RUNNING + start time matches
        if os_start_time:
            candidates = cls.objects.filter(
                machine=machine,
                pid=current_pid,
                status=cls.StatusChoices.RUNNING,
            ).order_by("-started_at")

            current_pid_namespace = get_current_pid_namespace()
            existing = next(
                (
                    candidate
                    for candidate in candidates
                    if candidate.get_process_env_value(candidate.pid_namespace_key) in (None, current_pid_namespace)
                ),
                None,
            )
            if existing and existing.started_at:
                db_start_time = existing.started_at.timestamp()
                if abs(db_start_time - os_start_time) < START_TIME_TOLERANCE:
                    cls._current = existing
                    if existing.iface_id != (iface.pk if iface else None):
                        existing.iface = iface
                        existing.save(update_fields=["iface", "modified_at"])
                    existing.ensure_log_files()
                    return existing

        # No valid existing record - create new one
        parent = cls._find_parent_process(machine)
        process_type = cls._detect_process_type()

        # Use psutil cmdline if available (matches what proc() will validate against)
        # Otherwise fall back to sys.argv
        cmd = sys.argv
        if PSUTIL_AVAILABLE:
            try:
                os_proc = psutil.Process(current_pid)
                cmd = os_proc.cmdline()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        # Use psutil start time if available (more accurate than timezone.now())
        if os_start_time:
            started_at = datetime.fromtimestamp(os_start_time, tz=timezone.get_current_timezone())
        else:
            started_at = timezone.now()

        env = cls.current_env()

        cls._current = cls.objects.create(
            machine=machine,
            parent=parent,
            process_type=process_type,
            cmd=cmd,
            env=env,
            pwd=os.getcwd(),
            pid=current_pid,
            started_at=started_at,
            status=cls.StatusChoices.RUNNING,
            iface=iface,
        )
        assert cls._current is not None
        cls._current.ensure_log_files()
        return cls._current

    @classmethod
    def _find_parent_process(cls, machine: Machine | None = None) -> Self | None:
        # Find the parent Process record by looking up PPID.
        #
        # IMPORTANT: Validates against PID reuse by checking:
        # 1. Same machine (PIDs are only unique per machine)
        # 2. Start time matches OS process start time
        # 3. Process is still RUNNING and recent
        #
        # Returns None if parent is not a registered process.
        if not PSUTIL_AVAILABLE:
            return None

        ppid = os.getppid()
        machine = machine or cls._meta.get_field("machine").related_model.current()

        # Get parent process start time from OS
        try:
            os_parent = psutil.Process(ppid)
            os_parent_start = os_parent.create_time()
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            return None  # Parent process doesn't exist

        # Find matching Process record
        candidates = cls.objects.filter(
            machine=machine,
            pid=ppid,
            status=cls.StatusChoices.RUNNING,
        ).order_by("-started_at")

        current_pid_namespace = get_current_pid_namespace()
        for candidate in candidates:
            if candidate.get_process_env_value(candidate.pid_namespace_key) not in (None, current_pid_namespace):
                continue
            if candidate.started_at:
                db_start_time = candidate.started_at.timestamp()
                time_diff = abs(db_start_time - os_parent_start)
                if time_diff < START_TIME_TOLERANCE:
                    return candidate

        return None  # No matching parent process

    @classmethod
    def cleanup_stale_running(cls, machine: Machine | None = None) -> int:
        """Mark stale process records as exited and return the number updated.

        Run this periodically on each machine to reconcile interrupted jobs.
        """
        cleaned = 0

        # Top-level commands own their lifecycle and may run in another Docker
        # PID namespace while sharing this database. Their takeover helpers
        # validate and finalize them; local psutil cannot do so safely.
        stale = cls.objects.filter(status=cls.StatusChoices.RUNNING).exclude(
            process_type__in=cls.unmanaged_types,
        )
        # Numeric PIDs and namespace inodes can coincide on different hosts.
        # Only the local supervisor can establish that a process has exited.
        stale = stale.filter(machine=machine or cls._meta.get_field("machine").related_model.current())

        # Close each bounded read before inspecting processes or writing their state.
        for proc in cast(PagedQuerySet, stale.order_by("pk")).paged_iterator(chunk_size=100):
            shares_pid_namespace = proc.shares_pid_namespace
            if shares_pid_namespace and proc.poll() is not None:
                cleaned += 1
                continue

            is_stale = False

            if proc.started_at and proc.process_type in cls.timeout_types:
                timeout_seconds = max(int(proc.timeout or 0), 0)
                timeout_deadline = proc.started_at + timedelta(seconds=timeout_seconds) + PROCESS_TIMEOUT_GRACE
                if timeout_seconds > 0 and timezone.now() >= timeout_deadline:
                    is_stale = True

            # A locally verified live process can legitimately run for days.
            # Age is only a fallback when its PID namespace cannot be inspected.
            if not is_stale and not shares_pid_namespace and proc.started_at and proc.started_at < timezone.now() - PID_REUSE_WINDOW:
                is_stale = True
            elif not is_stale and shares_pid_namespace and PSUTIL_AVAILABLE and proc.pid is not None:
                # Check if OS process still exists with matching start time
                try:
                    os_proc = psutil.Process(proc.pid)
                    if proc.started_at:
                        db_start = proc.started_at.timestamp()
                        os_start = os_proc.create_time()
                        if abs(db_start - os_start) > START_TIME_TOLERANCE:
                            is_stale = True  # PID reused by different process
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    is_stale = True  # Process no longer exists

            if is_stale:
                proc.mark_exited(
                    exit_code=proc.exit_code if proc.exit_code is not None else proc.unowned_exit_code(),
                )
                cleaned += 1

        return cleaned

    # =========================================================================
    # Tree traversal properties
    # =========================================================================

    @property
    def root(self) -> Self:
        # The topmost recorded process in this family, or this process if it has no parent.
        proc = self
        while proc.parent_id:
            proc = proc.parent
        return proc

    @property
    def ancestors(self) -> list[Self]:
        # Recorded parents in order from the immediate parent to the root.
        ancestors = []
        proc = self.parent
        while proc:
            ancestors.append(proc)
            proc = proc.parent
        return ancestors

    @property
    def depth(self) -> int:
        # Number of recorded parents between this process and the root. The root has depth zero.
        return len(self.ancestors)

    def get_descendants(self, include_self: bool = False):
        """Return a Django queryset of all recorded children and their descendants."""
        if include_self:
            pks = [self.pk]
        else:
            pks = []

        children = list(self.children.values_list("pk", flat=True))
        while children:
            pks.extend(children)
            children = list(type(self).objects.filter(parent_id__in=children).values_list("pk", flat=True))

        return type(self).objects.filter(pk__in=pks)

    # =========================================================================
    # Validated psutil access via .proc property
    # =========================================================================

    @property
    def shares_pid_namespace(self) -> bool:
        # True when the recorded machine and process ID namespace allow local process checks.
        machine_model = self._meta.get_field("machine").related_model
        machine = machine_model._current or machine_model.current_readonly(fields=("id", "guid"))
        if machine is None or self.machine_id != machine.id:
            return False
        recorded_namespace = self.get_process_env_value(self.pid_namespace_key)
        return recorded_namespace in (None, get_current_pid_namespace())

    @property
    def proc(self) -> psutil.Process | None:
        # The local `psutil.Process` matching this record, or `None` when unavailable.
        #
        # A recorded start time helps detect reused process IDs.
        if not PSUTIL_AVAILABLE:
            return None

        if not self.shares_pid_namespace:
            return None

        # Can't get psutil.Process if we don't have a PID
        if not self.pid:
            return None

        # Can't validate processes on other machines
        machine = self._meta.get_field("machine").related_model.current_readonly(fields=("id", "guid"))
        if machine is None or self.machine_id != machine.id:
            return None

        try:
            os_proc = psutil.Process(self.pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            return None  # Process no longer exists

        # Validate start time matches to prevent PID reuse confusion
        if self.started_at:
            try:
                os_start_time = os_proc.create_time()
            except psutil.NoSuchProcess:
                return None
            db_start_time = self.started_at.timestamp()

            if abs(os_start_time - db_start_time) > START_TIME_TOLERANCE:
                # PID has been reused by a different process!
                return None

        # Optionally validate command matches (extra safety)
        if self.cmd:
            try:
                os_cmdline = os_proc.cmdline()
                if os_cmdline and self.cmd:
                    db_binary = self.cmd[0] if self.cmd else ""
                    if db_binary:
                        db_binary_name = Path(db_binary).name
                        cmd_matches = any(arg == db_binary or Path(arg).name == db_binary_name for arg in os_cmdline if arg)
                        if not cmd_matches:
                            return None  # Different command, PID reused
            except (psutil.AccessDenied, psutil.ZombieProcess):
                pass  # Can't check cmdline, trust start time match
            except psutil.NoSuchProcess:
                # A concurrent waiter can reap the child after the start-time
                # match. Only a still-present process can be a candidate here.
                return None

        return os_proc

    @property
    def is_running(self) -> bool:
        """Check the live local process. For a different machine or process ID namespace, use the saved status."""
        if not self.shares_pid_namespace:
            return self.status == self.StatusChoices.RUNNING

        proc = self.proc
        if proc is None:
            return False
        try:
            # Treat zombies as not running (they should be reaped)
            if proc.status() == psutil.STATUS_ZOMBIE:
                return False
        except Exception:
            pass
        return proc.is_running()

    def is_alive(self) -> bool:
        # Alias for is_running, for compatibility with subprocess.Popen API.
        return self.is_running

    def get_memory_info(self) -> dict | None:
        """Return resident and virtual memory in bytes as `rss` and `vms`, or `None` if unavailable."""
        proc = self.proc
        if proc:
            try:
                mem = proc.memory_info()
                return {"rss": mem.rss, "vms": mem.vms}
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return None

    def get_cpu_percent(self) -> float | None:
        """Sample local CPU use for a tenth of a second. Return a percentage or `None` if unavailable."""
        proc = self.proc
        if proc:
            try:
                return proc.cpu_percent(interval=0.1)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return None

    def get_children_pids(self) -> list[int]:
        # Return operating system IDs for all local descendants, including grandchildren.
        proc = self.proc
        if proc:
            try:
                return [child.pid for child in proc.children(recursive=True)]
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return []

    # =========================================================================
    # Lifecycle methods (launch, kill, poll, wait)
    # =========================================================================

    @property
    def stdout_file(self) -> Path | None:
        # Path to the standard output log, or `None` if no path or working directory is recorded.
        recorded = self.get_process_env_value(self.stdout_file_key)
        if isinstance(recorded, str) and recorded:
            return Path(recorded)
        runtime_dir = self.runtime_dir
        return runtime_dir / "stdout.log" if runtime_dir else None

    @property
    def stderr_file(self) -> Path | None:
        # Path to the standard error log, or `None` if no path or working directory is recorded.
        recorded = self.get_process_env_value(self.stderr_file_key)
        if isinstance(recorded, str) and recorded:
            return Path(recorded)
        runtime_dir = self.runtime_dir
        return runtime_dir / "stderr.log" if runtime_dir else None

    @property
    def runtime_dir(self) -> Path | None:
        return Path(self.pwd) if self.pwd else None

    def tail_stdout(self, lines: int = 50, follow: bool = False):
        """Yield recent lines of standard output. Use `follow=True` to keep waiting for new lines."""
        if not self.stdout_file or not self.stdout_file.exists():
            return

        if follow:
            # Follow mode - yield new lines as they appear (tail -f)
            import time

            with open(self.stdout_file) as f:
                # Seek to end minus roughly 'lines' worth of bytes
                f.seek(0, 2)  # Seek to end
                file_size = f.tell()
                # Rough estimate: 100 bytes per line
                seek_pos = max(0, file_size - (lines * 100))
                f.seek(seek_pos)

                # Skip partial line if we seeked to middle
                if seek_pos > 0:
                    f.readline()

                # Yield existing lines
                for line in f:
                    yield line.rstrip("\n")

                # Now follow for new lines
                while True:
                    line = f.readline()
                    if line:
                        yield line.rstrip("\n")
                    else:
                        time.sleep(0.1)  # Wait before checking again
        else:
            # Just get last N lines (tail -n)
            try:
                content = self.stdout_file.read_text()
                for line in content.splitlines()[-lines:]:
                    yield line
            except Exception:
                return

    def tail_stderr(self, lines: int = 50, follow: bool = False):
        """Yield recent lines of standard error. Use `follow=True` to keep waiting for new lines."""
        if not self.stderr_file or not self.stderr_file.exists():
            return

        if follow:
            # Follow mode - yield new lines as they appear (tail -f)
            import time

            with open(self.stderr_file) as f:
                # Seek to end minus roughly 'lines' worth of bytes
                f.seek(0, 2)  # Seek to end
                file_size = f.tell()
                # Rough estimate: 100 bytes per line
                seek_pos = max(0, file_size - (lines * 100))
                f.seek(seek_pos)

                # Skip partial line if we seeked to middle
                if seek_pos > 0:
                    f.readline()

                # Yield existing lines
                for line in f:
                    yield line.rstrip("\n")

                # Now follow for new lines
                while True:
                    line = f.readline()
                    if line:
                        yield line.rstrip("\n")
                    else:
                        time.sleep(0.1)  # Wait before checking again
        else:
            # Just get last N lines (tail -n)
            try:
                content = self.stderr_file.read_text()
                for line in content.splitlines()[-lines:]:
                    yield line
            except Exception:
                return

    def pipe_stdout(self, lines: int = 10, follow: bool = True):
        # Print the output log to standard output. Set `follow=False` to stop after the last existing line.
        import sys

        for line in self.tail_stdout(lines=lines, follow=follow):
            print(line, file=sys.stdout, flush=True)

    def pipe_stderr(self, lines: int = 10, follow: bool = True):
        # Print the error log to standard error. Set `follow=False` to stop after the last existing line.
        import sys

        for line in self.tail_stderr(lines=lines, follow=follow):
            print(line, file=sys.stderr, flush=True)

    def ensure_log_files(self) -> None:
        # Ensure stdout/stderr log files exist for this process.
        runtime_dir = self.runtime_dir
        if not runtime_dir:
            return
        try:
            runtime_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        try:
            if self.stdout_file:
                self.stdout_file.parent.mkdir(parents=True, exist_ok=True)
                self.stdout_file.touch(exist_ok=True)
            if self.stderr_file:
                self.stderr_file.parent.mkdir(parents=True, exist_ok=True)
                self.stderr_file.touch(exist_ok=True)
        except OSError:
            return

    def _build_env(self) -> dict:
        # Build environment dict for subprocess, merging stored env with system.
        import json

        env = os.environ.copy()

        # Convert all values to strings for subprocess.Popen
        if self.env:
            for key, value in self.env.items():
                if value is None:
                    continue
                elif isinstance(value, str):
                    env[key] = value  # Already a string, use as-is
                elif isinstance(value, bool):
                    env[key] = "True" if value else "False"
                elif isinstance(value, (int, float)):
                    env[key] = str(value)
                else:
                    # Lists, dicts, etc. - serialize to JSON
                    env[key] = json.dumps(value, default=str)

        return env

    def launch(self, background: bool = False, cwd: str | None = None, *, stdin: bytes | None = None) -> Self:
        """Run the saved command, record its process ID and start time, and return this record.

        The default call waits for completion and saves `stdout`, `stderr` and `exit_code`. Use
        `background=True` to return after startup, then call `poll()` or `wait()` to record completion. Only
        foreground commands accept `stdin` bytes.
        """
        import subprocess

        if background and stdin is not None:
            raise ValueError("stdin requires a foreground Process.launch()")

        # Validate pwd is set (required for output files)
        if not self.pwd:
            raise ValueError("Process.pwd must be set before calling launch()")

        # Use provided cwd or default to pwd
        working_dir = cwd or self.pwd

        stdout_path = self.stdout_file
        stderr_path = self.stderr_file
        if stdout_path:
            stdout_path.parent.mkdir(parents=True, exist_ok=True)
        if stderr_path:
            stderr_path.parent.mkdir(parents=True, exist_ok=True)
        if stdout_path is None or stderr_path is None:
            raise RuntimeError("Process log paths could not be determined")

        with open(stdout_path, "a") as out, open(stderr_path, "a") as err:
            proc = subprocess.Popen(
                self.cmd,
                cwd=working_dir,
                stdout=out,
                stderr=err,
                stdin=subprocess.PIPE if stdin is not None else None,
                env=self._build_env(),
            )

            # Get accurate start time from psutil if available
            if PSUTIL_AVAILABLE:
                try:
                    ps_proc = psutil.Process(proc.pid)
                    self.started_at = datetime.fromtimestamp(
                        ps_proc.create_time(),
                        tz=timezone.get_current_timezone(),
                    )
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    self.started_at = timezone.now()
            else:
                self.started_at = timezone.now()

            self.pid = proc.pid
            self.status = self.StatusChoices.RUNNING
            self.save()

            if not background:
                try:
                    if stdin is None:
                        proc.wait(timeout=self.timeout)
                    else:
                        # communicate writes while the child reads, avoiding a full
                        # pipe deadlock for input larger than 64K.
                        proc.communicate(input=stdin, timeout=self.timeout)
                    self.exit_code = proc.returncode
                except subprocess.TimeoutExpired:
                    import signal

                    proc.kill()
                    if stdin is None:
                        proc.wait()
                    else:
                        proc.communicate()
                    self.exit_code = 128 + signal.SIGKILL

                self.ended_at = timezone.now()
                if stdout_path.exists():
                    self.stdout = stdout_path.read_text(errors="replace")
                if stderr_path.exists():
                    self.stderr = stderr_path.read_text(errors="replace")
                self.status = self.StatusChoices.EXITED
                self.save()

        return self

    def kill(self, signal_num: int = 15) -> bool:
        # Send a signal to the matching local process and mark it exited.
        #
        # Returns whether the signal was sent. The default signal is SIGTERM.
        if not self.shares_pid_namespace:
            return False

        # Use validated psutil.Process to ensure we're killing the right process
        proc = self.proc
        if proc is None:
            # Process doesn't exist or PID was recycled - just update status
            if self.status != self.StatusChoices.EXITED:
                self.status = self.StatusChoices.EXITED
                self.ended_at = self.ended_at or timezone.now()
                self.save()
            return False

        try:
            # Safe to kill - we validated it's our process via start time match
            proc.send_signal(signal_num)

            # Update our record
            # Use standard Unix convention: 128 + signal number
            self.exit_code = 128 + signal_num
            self.ended_at = timezone.now()
            self.status = self.StatusChoices.EXITED
            self.save()

            return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, ProcessLookupError):
            # Process already exited between proc check and kill
            self.status = self.StatusChoices.EXITED
            self.ended_at = self.ended_at or timezone.now()
            self.save()
            return False

    def read_logs(self):
        # Load existing log files into the instance’s `stdout` and `stderr` attributes without saving the row.
        if self.stdout_file and self.stdout_file.exists():
            self.stdout = self.stdout_file.read_text(errors="replace")
        if self.stderr_file and self.stderr_file.exists():
            self.stderr = self.stderr_file.read_text(errors="replace")

    def poll(self) -> int | None:
        """Check a background command without waiting.

        Return `None` while it runs. On completion, save the logs, end time and exit code, then return the code.
        """
        if self.status == self.StatusChoices.EXITED:
            if self.exit_code == -1:
                self.exit_code = 137
                self.save(update_fields=["exit_code"])
            return self.exit_code

        if not self.is_running:
            # Reap child process if it's a zombie (best-effort)
            proc = self.proc
            reaped_exit_code = None
            if proc is not None:
                try:
                    reaped_exit_code = proc.wait(timeout=0.001)
                except Exception:
                    pass
            # A CLI child can persist its failure before exiting. This caller's
            # instance predates that update, so reread the durable result only
            # after exit instead of overwriting it with the default success code.
            self.refresh_from_db(fields=["status", "exit_code", "ended_at"])

            self.read_logs()

            if self.exit_code is None:
                self.exit_code = reaped_exit_code if reaped_exit_code is not None else self.unowned_exit_code()
            if self.exit_code == -1:
                self.exit_code = 137
            self.ended_at = self.ended_at or timezone.now()
            self.status = self.StatusChoices.EXITED
            # Another lifecycle writer may have cleared related rows since
            # this instance was loaded. Persist only the exit transition.
            self.save(update_fields=["stdout", "stderr", "exit_code", "ended_at", "status", "modified_at"])
            return self.exit_code

        return None  # Still running

    def wait(self, timeout: int | None = None) -> int:
        """Wait for a background command and record its result through `poll()`.

        Return the exit code or raise `TimeoutError` when the limit in seconds expires. The default limit comes
        from the process record.
        """

        timeout = timeout or self.timeout
        start = time.time()

        while True:
            exit_code = self.poll()
            if exit_code is not None:
                return exit_code

            if time.time() - start > timeout:
                raise TimeoutError(f"Process {self.id} did not exit within {timeout}s")

            time.sleep(0.1)

    def terminate(self, graceful_timeout: float = 5.0) -> bool:
        """Ask a local process to stop, then force it to exit after the timeout in seconds.

        Mark the row as exited and return whether the operation succeeded.
        """
        import signal

        proc = self.proc
        if proc is None:
            # Already dead - just update status
            if self.status != self.StatusChoices.EXITED:
                self.status = self.StatusChoices.EXITED
                self.ended_at = self.ended_at or timezone.now()
                self.save()
            return False

        try:
            # Step 1: Send SIGTERM for graceful shutdown
            proc.terminate()

            # Step 2: Wait for graceful exit
            try:
                exit_status = proc.wait(timeout=graceful_timeout)
                # Process exited gracefully
                # psutil.Process.wait() returns the exit status
                self.exit_code = exit_status if exit_status is not None else 0
                self.status = self.StatusChoices.EXITED
                self.ended_at = timezone.now()
                self.save()
                return True
            except psutil.TimeoutExpired:
                pass  # Still running, need to force kill

            # Step 3: Force kill with SIGKILL
            proc.kill()
            proc.wait(timeout=2)

            # Use standard Unix convention: 128 + signal number
            self.exit_code = 128 + signal.SIGKILL
            self.status = self.StatusChoices.EXITED
            self.ended_at = timezone.now()
            self.save()
            return True

        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            # Process already dead
            self.status = self.StatusChoices.EXITED
            self.ended_at = self.ended_at or timezone.now()
            self.save()
            return False

    def kill_tree(self, graceful_timeout: float = 2.0) -> int:
        """Stop this local process and its operating system descendants together.

        Allow `graceful_timeout` seconds before forcing exit and return the number stopped.
        """
        import os
        import signal

        if not self.shares_pid_namespace:
            return 0

        killed_count = 0
        used_sigkill = False
        proc = self.proc
        if proc is None:
            # Already dead
            if self.status != self.StatusChoices.EXITED:
                self.status = self.StatusChoices.EXITED
                self.ended_at = self.ended_at or timezone.now()
                self.save()
            return 0

        try:
            # Phase 1: Get all children and send SIGTERM to entire tree in parallel
            children = proc.children(recursive=True)
            deadline = time.time() + graceful_timeout

            # Send SIGTERM to all children first (non-blocking)
            for child in children:
                try:
                    os.kill(child.pid, signal.SIGTERM)
                except (OSError, ProcessLookupError):
                    pass

            # Send SIGTERM to parent
            try:
                os.kill(proc.pid, signal.SIGTERM)
            except (OSError, ProcessLookupError):
                pass

            # Phase 2: Poll all processes in parallel
            all_procs = children + [proc]
            still_running = {p.pid for p in all_procs}

            while still_running and time.time() < deadline:
                time.sleep(0.1)

                for pid in list(still_running):
                    try:
                        # Check if process exited
                        os.kill(pid, 0)  # Signal 0 checks if process exists
                    except (OSError, ProcessLookupError):
                        # Process exited
                        still_running.remove(pid)
                        killed_count += 1

            # Child processes can start in separate sessions while the
            # parent handles SIGTERM. Include them before killing the owner
            # reparents them and prevents the replacement from finding them.
            if still_running:
                targets = {child.pid: child for child in children if child.pid in still_running}
                try:
                    late_children = proc.children(recursive=True)
                    if proc.is_running():
                        targets.update((child.pid, child) for child in late_children)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
                if proc.pid in still_running:
                    targets[proc.pid] = proc
                for target in targets.values():
                    try:
                        target.kill()
                        killed_count += 1
                        used_sigkill = True
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass

            # Update self status
            if used_sigkill:
                self.exit_code = 128 + signal.SIGKILL
            else:
                self.exit_code = 128 + signal.SIGTERM if killed_count > 0 else 0
            self.status = self.StatusChoices.EXITED
            self.ended_at = timezone.now()
            self.save()

            return killed_count

        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            # Process tree already dead
            self.status = self.StatusChoices.EXITED
            self.ended_at = self.ended_at or timezone.now()
            self.save()
            return killed_count

    def kill_children_db(self) -> int:
        # Stop direct children marked running in the database and return the number stopped.
        killed = 0
        for child in self.children.filter(status=self.StatusChoices.RUNNING):
            if child.terminate():
                killed += 1
        return killed

    # =========================================================================
    # Class methods for querying processes
    # =========================================================================

    @classmethod
    def get_running(cls, process_type: str | None = None, machine: Machine | None = None) -> QuerySet[Process]:
        # Return records marked running on the selected machine. Defaults to the local machine.
        machine = machine or cls._meta.get_field("machine").related_model.current()
        qs = cls.objects.filter(
            machine=machine,
            status=cls.StatusChoices.RUNNING,
        )
        if process_type:
            qs = qs.filter(process_type=process_type)
        return qs

    @classmethod
    def get_running_count(cls, process_type: str | None = None, machine: Machine | None = None) -> int:
        # Count records marked running on the selected machine, optionally restricted to one process type.
        return cls.get_running(process_type=process_type, machine=machine).count()

    @classmethod
    def stop_all(cls, process_type: str | None = None, machine: Machine | None = None, graceful: bool = True) -> int:
        # Stop matching processes on the selected machine and return the number stopped.
        #
        # By default, allow each process to shut down gracefully.
        stopped = 0
        for proc in cls.get_running(process_type=process_type, machine=machine):
            if graceful:
                if proc.terminate():
                    stopped += 1
            else:
                if proc.kill():
                    stopped += 1
        return stopped

    @classmethod
    def get_next_worker_id(cls, process_type: str = "worker", machine: Machine | None = None) -> int:
        # Get the next available worker ID for spawning new workers.
        #
        # Simply returns count of running workers of this type.
        #
        # Args:
        #     process_type: Worker type to count
        #     machine: Machine to scope query
        #
        # Returns:
        #     Next available worker ID (0-indexed)
        return cls.get_running_count(process_type=process_type, machine=machine)


class ConfigSetQuerySet(models.QuerySet):
    # Bulk paths bypass Model.save(), including upserts that rewrite history.
    def update(self, **kwargs):
        raise ValueError("ConfigSet is append-only")

    def delete(self):
        raise ValueError("ConfigSet is append-only")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValueError("ConfigSet is append-only")

    def bulk_create(self, objs, *args, **kwargs):
        raise ValueError("ConfigSet is append-only")


class ConfigSet(models.Model):
    """Subclass this model to keep an append-only history of the settings used by each run.

    Use `from_config()` when settings change. Each new record identifies the process that saved it. Call
    `get_config()` to rebuild earlier settings from saved values, even after defaults change.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="children")
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    created_from_label = models.CharField(max_length=64)
    # Processes use UUIDs while Django users have integer IDs.
    created_from_type = models.ForeignKey(ContentType, on_delete=models.PROTECT, null=True, blank=True, db_index=False)
    created_from_id = models.CharField(max_length=64, null=True, blank=True)
    created_from = GenericForeignKey("created_from_type", "created_from_id")
    process = models.ForeignKey("Process", on_delete=models.PROTECT, related_name="config_sets", editable=False)
    config = models.JSONField(default=dict, blank=True)
    # Null, false, zero and an empty string can all be deliberate overrides.
    removed_keys = models.JSONField(default=list, blank=True)

    parent_id: uuid.UUID | None
    created_from_type_id: int | None
    process_id: uuid.UUID

    objects = ConfigSetQuerySet.as_manager()

    source_models = None
    is_sensitive_config_key = staticmethod(is_sensitive_config_key)

    class Meta:
        abstract = True
        # Reverse FK operations such as children.add() use the base manager.
        base_manager_name = "objects"
        indexes = [models.Index(fields=["created_from_type", "created_from_id"])]

    @property
    def machine(self) -> Machine:
        return self.process.machine

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("ConfigSet is append-only")
        if not self.created_from_label.strip():
            raise ValueError("ConfigSet requires a source label")
        # Requiring an existing parent also rules out cyclic inserts in one
        # transaction when FK checks are deferred until commit.
        if self.parent_id is not None and not type(self).objects.filter(pk=self.parent_id).exists():
            raise ValueError("ConfigSet requires a saved parent")
        if self.created_from_type_id is not None or self.created_from_id is not None:
            source = self.created_from
            if source is None or source._state.adding or (self.source_models is not None and source._meta.label not in self.source_models):
                raise ValueError("ConfigSet requires a saved configuration source")
        if not isinstance(self.config, dict) or not isinstance(self.removed_keys, list):
            raise ValueError("ConfigSet requires a config dictionary and a list of removed keys")
        if any(not isinstance(key, str) or key in self.config for key in self.removed_keys):
            raise ValueError("Removed config keys must be strings absent from the overrides")
        # Attribution belongs to the writer, even if the source is a different
        # process. Register lazily so constructing an instance never writes.
        self.process = self._meta.get_field("process").related_model.current()
        self.config = {key: value for key, value in self.config.items() if not self.is_sensitive_config_key(key)}
        kwargs["force_insert"] = True
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("ConfigSet is append-only")

    @staticmethod
    def overrides(config, inherited):
        # Python equality alone loses changes like true -> 1.
        return {
            key: value
            for key, value in config.items()
            if key not in inherited or json.dumps(value, sort_keys=True) != json.dumps(inherited[key], sort_keys=True)
        }

    @classmethod
    def from_config(cls, config: dict, *, created_from_label: str, created_from=None, parent: ConfigSet | None = None) -> Self:
        """Pass all current settings and a label identifying their source.

        If you supply a parent, this saves only changed values and the names of removed keys. It excludes keys
        marked sensitive and returns the new record.
        """
        inherited = parent.get_config() if parent is not None else {}
        return cls.objects.create(
            parent=parent,
            created_from_label=created_from_label,
            created_from=created_from,
            config=cls.overrides(config, inherited),
            removed_keys=sorted(inherited.keys() - config.keys()),
        )

    def get_config(self) -> dict:
        """Rebuild the saved configuration by applying overrides and removals in order from the root.
        Read saved values because callers may have edited a dict in memory.
        """
        db = connections[self._state.db or "default"]
        # One query for any depth. Cast JSON to text so SQLite and PostgreSQL
        # return the same values even when a driver handles JSONB natively.
        table = db.ops.quote_name(self._meta.db_table)
        with db.cursor() as cursor:
            cursor.execute(
                f"""
                WITH RECURSIVE parents(id, parent_id, depth) AS (
                    SELECT id, parent_id, 0 FROM {table} WHERE id = %s
                    UNION ALL
                    SELECT c.id, c.parent_id, p.depth + 1
                    FROM {table} c JOIN parents p ON c.id = p.parent_id
                )
                SELECT CAST(c.config AS text), CAST(c.removed_keys AS text)
                FROM parents p JOIN {table} c ON c.id = p.id
                ORDER BY p.depth DESC
                """,
                [self._meta.pk.get_db_prep_value(self.pk, db)],
            )
            rows = cursor.fetchall()
        if not rows:
            raise type(self).DoesNotExist(self.pk)
        config = {}
        for overrides, removed_keys in rows:
            for key in json.loads(removed_keys):
                config.pop(key, None)
            config.update(json.loads(overrides))
        return config
