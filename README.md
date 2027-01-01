# django-machine-process

[![Tests](https://github.com/ArchiveBox/django-machine-process/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ArchiveBox/django-machine-process/actions/workflows/tests.yml)
![Django 6.0+](https://img.shields.io/badge/Django-6.0%2B-0C4B33?logo=django&logoColor=white)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-306998?logo=python&logoColor=white)

⚙️ **Run commands, monitor processes and search past runs in Django admin.**

![Searchable Django admin history of commands that package and verify files](https://raw.githubusercontent.com/ArchiveBox/django-machine-process/main/docs/images/processes.png)

- Compare commands, program versions, settings and output across runs.
- Filter by machine or exit code and trace related processes.
- Follow logs and monitor CPU and memory usage.
- Stop individual processes or several at once.

```mermaid
flowchart LR
    Machine -->|runs| Command
    Program[Program version] --> Command
    Settings --> Command
    Command --> Output[Output and exit code]
    Command -->|starts| Child[Child process]
```

1. **Install**

   ```sh
   uv add git+https://github.com/ArchiveBox/django-machine-process.git
   ```

2. **`settings.py`** · Django app named `jobs`

   ```python
   INSTALLED_APPS += ["django_machine_process", "jobs"]
   ```

3. **[`jobs/models.py`](https://github.com/ArchiveBox/django-machine-process/blob/main/tests/jobs/models.py)** · Define all five models in the same Django app.

   ```python
   from django_machine_process import models


   class Machine(models.Machine):
       pass


   class NetworkInterface(models.NetworkInterface):
       pass


   class Binary(models.Binary):
       pass


   class Process(models.Process):
       pass


   class ConfigSet(models.ConfigSet):
       pass
   ```

   ```sh
   uv run manage.py makemigrations jobs
   uv run manage.py migrate
   ```

4. **[`jobs/admin.py`](https://github.com/ArchiveBox/django-machine-process/blob/main/tests/jobs/admin.py)** · Register the four admin pages. Limit access to trusted operators who can inspect logs and stop processes.

   ```python
   from django.contrib import admin
   from django_machine_process.admin import MachineAdmin, NetworkInterfaceAdmin, BinaryAdmin, ProcessAdmin
   from .models import Machine, NetworkInterface, Binary, Process

   admin.site.register(Machine, MachineAdmin)
   admin.site.register(NetworkInterface, NetworkInterfaceAdmin)
   admin.site.register(Binary, BinaryAdmin)
   admin.site.register(Process, ProcessAdmin)
   ```

5. **Record a file checksum** · Django shell, from a directory containing `pyproject.toml`

   ```python
   from pathlib import Path
   from shutil import which
   from subprocess import check_output
   from tempfile import mkdtemp
   from jobs.models import Binary, Machine, Process

   openssl = which("openssl")
   version = check_output([openssl, "version"], text=True).split()[1]
   binary = Binary.from_json({"name": "openssl", "abspath": openssl, "version": version})
   run = Process.objects.create(
       machine=Machine.current(),
       binary=binary,
       cmd=[openssl, "dgst", "-sha256", str(Path("pyproject.toml").resolve())],
       pwd=mkdtemp(),
   )
   run.launch()
   print(run.exit_code, run.stdout)
   ```

🖥️ **Optional diagrams** · [django-admin-change-form](https://github.com/ArchiveBox/django-admin-change-form) connects the process, installed program and machine at the top of each record.

```sh
uv add django-admin-change-form
```

```python
INSTALLED_APPS += ["django_admin_change_form"]
```

![A completed process links to the machine and OpenSSL version it used](https://raw.githubusercontent.com/ArchiveBox/django-machine-process/main/docs/images/process.png)

**Binary** · Check the installed program’s location, version and recent commands.

![OpenSSL installation with its version, installation state and linked process](https://raw.githubusercontent.com/ArchiveBox/django-machine-process/main/docs/images/binary.png)

**Provider** · Select an installation provider to compare the programs it supplies on one machine.

![Programs found on the machine's PATH with their versions and recent process IDs](https://raw.githubusercontent.com/ArchiveBox/django-machine-process/main/docs/images/provider.png)

🔗 [Django abstract models](https://docs.djangoproject.com/en/6.0/topics/db/models/#abstract-base-classes) · [Python subprocess](https://docs.python.org/3/library/subprocess.html) · psutil ([PyPI](https://pypi.org/project/psutil/), [GitHub](https://github.com/giampaolo/psutil)) · abxpkg ([PyPI](https://pypi.org/project/abxpkg/), [GitHub](https://github.com/ArchiveBox/abxpkg)) · [django-abx-search](https://github.com/ArchiveBox/django-abx-search)

[Machine and process models](https://github.com/ArchiveBox/ArchiveBox/blob/dev/archivebox/machine/models.py) · [Django admin integration](https://github.com/ArchiveBox/ArchiveBox/blob/dev/archivebox/machine/admin.py)

## API Reference

[`django_machine_process/change_form.html`](#django_machine_processchange_formhtml) · [`django_machine_process/change_diagram.html`](#django_machine_processchange_diagramhtml) · [`django_machine_process/change_list.html`](#django_machine_processchange_listhtml)

- `admin` · [`MachineModelAdmin`](#machinemodeladmin) · [`MachineAdmin`](#machineadmin) · [`NetworkInterfaceAdmin`](#networkinterfaceadmin) · [`BinaryAdmin`](#binaryadmin) · [`ProcessExitCodeFilter`](#processexitcodefilter) · [`ProcessChangeList`](#processchangelist) · [`ProcessAdmin`](#processadmin)
- `detect` · [`cgroup_paths`](#cgroup_paths) · [`cpu_load_percent`](#cpu_load_percent) · [`cpu_capacity`](#cpu_capacity) · [`get_live_system_stats`](#get_live_system_stats) · [`get_vm_info`](#get_vm_info) · [`get_public_ip`](#get_public_ip) · [`get_local_ip`](#get_local_ip) · [`ip_addrs`](#ip_addrs) · [`mac_addrs`](#mac_addrs) · [`get_dns_server`](#get_dns_server) · [`get_host_network`](#get_host_network) · [`get_os_info`](#get_os_info) · [`read_pressure`](#read_pressure) · [`get_host_stats`](#get_host_stats) · [`get_host_guid`](#get_host_guid)
- `env_util` · [`stringify_env_value`](#stringify_env_value) · [`is_sensitive_config_key`](#is_sensitive_config_key) · [`is_redacted_env_key`](#is_redacted_env_key) · [`redact_env`](#redact_env) · [`env_to_dotenv_text`](#env_to_dotenv_text) · [`env_to_shell_exports`](#env_to_shell_exports)
- `models` · [`get_current_pid_namespace`](#get_current_pid_namespace) · [`canonical_binary_name`](#canonical_binary_name) · [`ModelWithHealthStats`](#modelwithhealthstats) · [`sanitize_machine_config`](#sanitize_machine_config) · [`MachineManager`](#machinemanager) · [`Machine`](#machine) · [`NetworkInterfaceManager`](#networkinterfacemanager) · [`NetworkInterface`](#networkinterface) · [`BinaryManager`](#binarymanager) · [`Binary`](#binary) · [`ProcessEnv`](#processenv) · [`ProcessEnvField`](#processenvfield) · [`ProcessEnvContains`](#processenvcontains) · [`ProcessQuerySet`](#processqueryset) · [`ProcessManager`](#processmanager) · [`Process`](#process) · [`ConfigSetQuerySet`](#configsetqueryset) · [`ConfigSet`](#configset)

### `django_machine_process/change_form.html`

With `django_admin_change_form` installed, the [model admins](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/admin.py)
use this [template](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/templates/django_machine_process/change_form.html)
when you open a machine, binary or process. Extend it and override `toolbar_title` to change
the heading or `change_diagram` to replace the diagram above the fields.

### `django_machine_process/change_diagram.html`

The [diagram](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/templates/django_machine_process/change_diagram.html)
reads the saved relationships in `machine_diagram`. Follow a command back to its program,
installation provider and machine. On a process page, select a child process to open its own
branch of the process tree.

### `django_machine_process/change_list.html`

Selecting a provider opens the [binary list](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/templates/django_machine_process/change_list.html)
filtered by `machine_id` and `binprovider`. When the list has results, the admin uses the first
row to build the provider diagram. The links use the Django admin URLs for your
[registered models](https://github.com/ArchiveBox/django-machine-process/blob/main/tests/jobs/admin.py).

### `MachineModelAdmin`

[`from django_machine_process.admin import MachineModelAdmin`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/admin.py#L77)

```python
class MachineModelAdmin(admin.ModelAdmin):
    def admin_url(self, name): ...

    def get_form(self, request, obj=None, change=False, **kwargs): ...

    def machine_diagram(self, request, obj, *, provider=False): ...

    def render_change_form(self, request, context, add=False, change=False, form_url="", obj=None): ...
```

### `MachineAdmin`

[`from django_machine_process.admin import MachineAdmin`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/admin.py#L164)

```python
class MachineAdmin(MachineModelAdmin):
    @admin.display(description="Public IP", ordering="networkinterface__ip_public")
    def ips(self, machine): ...

    @admin.display(description="Health", ordering="health")
    def health_display(self, obj): ...

    @admin.display(description="ID", ordering="id")
    def id_display(self, machine): ...
```

### `NetworkInterfaceAdmin`

[`from django_machine_process.admin import NetworkInterfaceAdmin`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/admin.py#L303)

```python
class NetworkInterfaceAdmin(admin.ModelAdmin):
    @admin.display(description="Machine", ordering="machine__id")
    def machine_info(self, iface): ...

    @admin.display(description="Health", ordering="health")
    def health_display(self, obj): ...
```

### `BinaryAdmin`

[`from django_machine_process.admin import BinaryAdmin`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/admin.py#L411)

```python
class BinaryAdmin(MachineModelAdmin):
    def changelist_view(self, request, extra_context=None): ...

    def get_form(self, request, obj=None, change=False, **kwargs): ...

    @admin.display(description="Machine", ordering="machine__id")
    def machine_info(self, binary): ...

    @admin.display(description="Health", ordering="health")
    def health_display(self, obj): ...
```

### `ProcessExitCodeFilter`

[`from django_machine_process.admin import ProcessExitCodeFilter`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/admin.py#L486)

```python
class ProcessExitCodeFilter(admin.AllValuesFieldListFilter):
    def __init__(self, *args, **kwargs): ...
```

### `ProcessChangeList`

[`from django_machine_process.admin import ProcessChangeList`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/admin.py#L500)

```python
class ProcessChangeList(ChangeList):
    def get_results(self, request): ...
```

### `ProcessAdmin`

[`from django_machine_process.admin import ProcessAdmin`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/admin.py#L526)

```python
class ProcessAdmin(MachineModelAdmin):
    def get_changelist(self, request, **kwargs): ...

    def get_queryset(self, request): ...

    @admin.action(description="Kill selected processes", permissions=["change"])
    def kill_processes(self, request, queryset): ...

    @action(label="Kill", description="Kill this process if it is still running", attrs={"class": "deletelink"}, methods=("POST",))
    def kill_process(self, request, obj): ...

    @admin.display(description="Machine", ordering="machine__id")
    def machine_info(self, process): ...

    @admin.display(description="Binary", ordering="binary__name")
    def binary_info(self, process): ...

    def binary_label(self, process): ...

    @admin.display(description="Binary", ordering="binary__name")
    def binary_link(self, process): ...

    @admin.display(description="Network Interface", ordering="iface__id")
    def iface_link(self, process): ...

    @admin.display(description="Command", ordering="cmd")
    def cmd_str(self, process): ...

    @admin.display(description="Status", ordering="status")
    def status_badge(self, process): ...

    @admin.display(description="Duration", ordering="runtime_sort")
    def duration_display(self, process): ...

    @admin.display(description="Command")
    def cmd_display(self, process): ...

    @admin.display(description="Environment")
    def env_display(self, process): ...

    @admin.display(description="Stdout")
    def stdout_display(self, process): ...

    @admin.display(description="Stderr")
    def stderr_display(self, process): ...
```

### `cgroup_paths`

[`from django_machine_process.detect import cgroup_paths`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/detect.py#L25)

```python
def cgroup_paths() -> list[Path]: ...
```

### `cpu_load_percent`

[`from django_machine_process.detect import cpu_load_percent`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/detect.py#L40)

```python
def cpu_load_percent(load: float, capacity: float) -> float: ...
```

### `cpu_capacity`

[`from django_machine_process.detect import cpu_capacity`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/detect.py#L47)

```python
def cpu_capacity() -> float: ...
```

### `get_live_system_stats`

[`from django_machine_process.detect import get_live_system_stats`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/detect.py#L166)

```python
def get_live_system_stats(data_dir: Path, *, subdir: str | None = None, previous: dict[str, Any] | None = None) -> dict[str, Any]: ...
```

Sample CPU, memory and disk use for a background monitor.

Pass the previous result to calculate changes such as disk transfer rates.

### `get_vm_info`

[`from django_machine_process.detect import get_vm_info`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/detect.py#L243)

```python
def get_vm_info(*, env_root=None): ...
```

### `get_public_ip`

[`from django_machine_process.detect import get_public_ip`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/detect.py#L312)

```python
def get_public_ip(*, env_root=None) -> str: ...
```

### `get_local_ip`

[`from django_machine_process.detect import get_local_ip`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/detect.py#L343)

```python
def get_local_ip(remote_ip: str = "1.1.1.1", remote_port: int = 80) -> str: ...
```

### `ip_addrs`

[`from django_machine_process.detect import ip_addrs`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/detect.py#L353)

```python
def ip_addrs(addrs): ...
```

### `mac_addrs`

[`from django_machine_process.detect import mac_addrs`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/detect.py#L357)

```python
def mac_addrs(addrs): ...
```

### `get_dns_server`

[`from django_machine_process.detect import get_dns_server`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/detect.py#L361)

```python
def get_dns_server(*, env_root=None) -> str: ...
```

### `get_host_network`

[`from django_machine_process.detect import get_host_network`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/detect.py#L384)

```python
def get_host_network(*, env_root=None) -> dict[str, Any]: ...
```

Find the active network interface and its local, public and DNS addresses.

Public IP detection can contact external services.

### `get_os_info`

[`from django_machine_process.detect import get_os_info`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/detect.py#L412)

```python
def get_os_info() -> dict[str, Any]: ...
```

Return operating system and architecture details for a machine record.

### `read_pressure`

[`from django_machine_process.detect import read_pressure`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/detect.py#L435)

```python
def read_pressure(path: Path, signal: str) -> tuple[int, float]: ...
```

Read a Linux pressure file for `some` or `full` stalls.

Return total stalled microseconds and the ten-second average percentage.

### `get_host_stats`

[`from django_machine_process.detect import get_host_stats`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/detect.py#L445)

```python
def get_host_stats(*, package_dir=PACKAGE_DIR, tmp_dir: str | None = None) -> dict[str, Any]: ...
```

Collect machine statistics, including CPU, memory and disk space for program and temporary files.

### `get_host_guid`

[`from django_machine_process.detect import get_host_guid`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/detect.py#L508)

```python
def get_host_guid() -> str: ...
```

Return a machine identifier derived from the system ID and processor architecture.

If the system ID is unavailable, the hostname takes its place.

### `stringify_env_value`

[`from django_machine_process.env_util import stringify_env_value`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/env_util.py#L9)

```python
def stringify_env_value(value: Any) -> str: ...
```

### `is_sensitive_config_key`

[`from django_machine_process.env_util import is_sensitive_config_key`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/env_util.py#L19)

```python
def is_sensitive_config_key(key): ...
```

### `is_redacted_env_key`

[`from django_machine_process.env_util import is_redacted_env_key`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/env_util.py#L23)

```python
def is_redacted_env_key(key: str, sensitive=is_sensitive_config_key) -> bool: ...
```

### `redact_env`

[`from django_machine_process.env_util import redact_env`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/env_util.py#L29)

```python
def redact_env(env: dict[str, Any] | None, sensitive=is_sensitive_config_key) -> dict[str, Any]: ...
```

Return a copy without names containing `KEY` or matching the supplied test for sensitive names.

Filtering uses variable names alone.

### `env_to_dotenv_text`

[`from django_machine_process.env_util import env_to_dotenv_text`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/env_util.py#L39)

```python
def env_to_dotenv_text(env: dict[str, Any] | None, sensitive=is_sensitive_config_key) -> str: ...
```

Format filtered environment variables as shell-quoted assignments, one per line.

Skip invalid names and `None` values.

### `env_to_shell_exports`

[`from django_machine_process.env_util import env_to_shell_exports`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/env_util.py#L52)

```python
def env_to_shell_exports(env: dict[str, Any] | None, sensitive=is_sensitive_config_key) -> str: ...
```

Return space-separated, shell-quoted assignments for a command. Omit sensitive names and `None` values.

### `get_current_pid_namespace`

[`from django_machine_process.models import get_current_pid_namespace`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L50)

```python
def get_current_pid_namespace() -> str: ...
```

Identify the local process ID namespace.

Linux containers can assign the same process ID to different programs.

### `canonical_binary_name`

[`from django_machine_process.models import canonical_binary_name`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L61)

```python
def canonical_binary_name(name: Any) -> str: ...
```

Trim the supplied name and take the filename when given a path to a program.

### `ModelWithHealthStats`

[`from django_machine_process.models import ModelWithHealthStats`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L69)

```python
class ModelWithHealthStats(models.Model):
    @property
    def admin_change_url(self) -> str: ...

    @property
    def health(self) -> int: ...

    def increment_health_stats(self, success: bool): ...
```

Inherit the success and failure counters and provide a `modified_at` field. Record each outcome with `increment_health_stats()`.

### `sanitize_machine_config`

[`from django_machine_process.models import sanitize_machine_config`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L99)

```python
def sanitize_machine_config(config: dict[str, Any] | None, *, lib_dir: str | Path | None = None) -> dict[str, Any]: ...
```

Return a copy of machine settings without empty or missing `*_BINARY` paths.

Bare command names and existing paths outside the library directory are preserved.

### `MachineManager`

[`from django_machine_process.models import MachineManager`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L128)

```python
class MachineManager(models.Manager):
    def current(self) -> Machine: ...
```

### `Machine`

[`from django_machine_process.models import Machine`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L133)

```python
class Machine(ModelWithHealthStats):
    @classmethod
    def identity_filter(cls, guid): ...

    def needs_recheck(self): ...

    def reconcile_config(self): ...

    @classmethod
    def current_readonly(cls, *, fields: Iterable[str] | None = None) -> Self | None: ...

    @classmethod
    def current(cls) -> Self: ...

    def save(self, *args, **kwargs): ...
```

Subclass this model to identify the computer that runs each command.

Call [`Machine.current()`](#machinecurrent) before creating a process. On first use it looks up the host ID, creates a row
if needed and refreshes stale hardware and operating system details. Later calls reuse the cached row.
Use [`current_readonly()`](#machinecurrent_readonly) for a lookup without writes.

#### `Machine.reconcile_config`

```python
def reconcile_config(self): ...
```

Override this method to apply external settings when the local machine is first loaded.

#### `Machine.current_readonly`

```python
@classmethod
def current_readonly(cls, *, fields: Iterable[str] | None = None) -> Self | None: ...
```

Find the local machine without registering it.

Returns `None` if absent. Supply field names to load only those fields and the machine identifier.

#### `Machine.current`

```python
@classmethod
def current(cls) -> Self: ...
```

Get or register the local machine.

The first call checks for stale hardware details and later calls reuse the cached instance.

### `NetworkInterfaceManager`

[`from django_machine_process.models import NetworkInterfaceManager`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L283)

```python
class NetworkInterfaceManager(models.Manager):
    def current(self) -> NetworkInterface: ...
```

### `NetworkInterface`

[`from django_machine_process.models import NetworkInterface`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L288)

```python
class NetworkInterface(ModelWithHealthStats):
    @classmethod
    def current(cls, refresh: bool = False) -> Self: ...
```

Subclass this model to record which network a machine used.

Call [`NetworkInterface.current()`](#networkinterfacecurrent) when a job needs the local and public IP addresses and DNS server. It
reuses the last known interface or detects and saves one. Pass `refresh=True` to check for changes once
cached details expire. Detection may contact an external service.

#### `NetworkInterface.current`

```python
@classmethod
def current(cls, refresh: bool = False) -> Self: ...
```

Return the latest known interface for this machine.

If none exists, discover it. Set `refresh=True` to repeat detection when the cached information is old.

### `BinaryManager`

[`from django_machine_process.models import BinaryManager`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L389)

```python
class BinaryManager(models.Manager.from_queryset(PagedQuerySet)):
    def get_valid_binary(self, name: str, machine: Machine | None = None) -> Binary | None: ...
```

### `Binary`

[`from django_machine_process.models import Binary`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L409)

```python
class Binary(ModelWithHealthStats):
    @property
    def is_valid(self) -> bool: ...

    @property
    def can_install(self) -> bool: ...

    @cached_property
    def binary_info(self) -> dict: ...

    @property
    def output_dir(self): ...

    @classmethod
    def from_json(cls, record: dict[str, Any], overrides: dict[str, Any] | None = None): ...

    def symlink_to_lib_bin(self, lib_bin_dir: str | Path) -> Path | None: ...

    def symlink_to_lib_bin_after_commit(self, lib_bin_dir: str | Path) -> None: ...
```

Subclass this model to track installed programs and pending installations per machine.

Link a [`Process`](#process) to the specific program it ran. The path, version and checksum distinguish
installations, so older commands keep their original program details.

#### `Binary.is_valid`

```python
@property
def is_valid(self) -> bool: ...
```

True when the record has a path and its status is installed.

#### `Binary.from_json`

```python
@classmethod
def from_json(cls, record: dict[str, Any], overrides: dict[str, Any] | None = None): ...
```

Call after discovering a program or requesting installation.

Pass a dictionary with `name` and either `abspath` for an installed program or `binproviders` to queue
installation. This creates or updates the local machine’s record and returns it, or returns `None` for
incomplete input.

### `ProcessEnv`

[`from django_machine_process.models import ProcessEnv`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L644)

```python
class ProcessEnv(DeferredAttribute): ...
```

### `ProcessEnvField`

[`from django_machine_process.models import ProcessEnvField`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L674)

```python
class ProcessEnvField(models.JSONField):
    def deconstruct(self): ...

    def pre_save(self, model_instance, add): ...
```

### `ProcessEnvContains`

[`from django_machine_process.models import ProcessEnvContains`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L691)

```python
@ProcessEnvField.register_lookup
class ProcessEnvContains(IContains):
    def as_sql(self, compiler, connection): ...
```

### `ProcessQuerySet`

[`from django_machine_process.models import ProcessQuerySet`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L744)

```python
class ProcessQuerySet(PagedQuerySet):
    def update(self, **kwargs): ...
```

### `ProcessManager`

[`from django_machine_process.models import ProcessManager`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L752)

```python
class ProcessManager(models.Manager.from_queryset(ProcessQuerySet)):
    def current(self) -> Process: ...

    def get_by_pid(self, pid: int, machine: Machine | None = None) -> Process | None: ...
```

### `Process`

[`from django_machine_process.models import Process`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L796)

```python
class Process(models.Model):
    @classmethod
    def current_env(cls): ...

    def unowned_exit_code(self) -> int: ...

    def save(self, *args, **kwargs): ...

    def get_process_env_value(self, key): ...

    @property
    def cmd_version(self) -> str: ...

    @property
    def bin_abspath(self) -> str: ...

    def safe_update(self, update_fields: dict[str, Any], *, refresh: bool = True, extra_filter: dict[str, Any] | None = None) -> bool: ...

    def update_and_requeue(self, **kwargs) -> bool: ...

    def mark_running(
        self,
        *,
        process_type: str | None = None,
        pwd: str | Path | None = None,
        worker_type: str = "",
        timeout: int | None = None,
        **fields: object,
    ) -> None: ...

    def heartbeat(self) -> None: ...

    def mark_exited(self, *, exit_code: int = 0) -> None: ...

    @classmethod
    def current_readonly(cls) -> Self | None: ...

    @classmethod
    def current(cls) -> Self: ...

    @classmethod
    def cleanup_stale_running(cls, machine: Machine | None = None) -> int: ...

    @property
    def root(self) -> Self: ...

    @property
    def ancestors(self) -> list[Self]: ...

    @property
    def depth(self) -> int: ...

    def get_descendants(self, include_self: bool = False): ...

    @property
    def shares_pid_namespace(self) -> bool: ...

    @property
    def proc(self) -> psutil.Process | None: ...

    @property
    def is_running(self) -> bool: ...

    def is_alive(self) -> bool: ...

    def get_memory_info(self) -> dict | None: ...

    def get_cpu_percent(self) -> float | None: ...

    def get_children_pids(self) -> list[int]: ...

    @property
    def stdout_file(self) -> Path | None: ...

    @property
    def stderr_file(self) -> Path | None: ...

    @property
    def runtime_dir(self) -> Path | None: ...

    def tail_stdout(self, lines: int = 50, follow: bool = False): ...

    def tail_stderr(self, lines: int = 50, follow: bool = False): ...

    def pipe_stdout(self, lines: int = 10, follow: bool = True): ...

    def pipe_stderr(self, lines: int = 10, follow: bool = True): ...

    def ensure_log_files(self) -> None: ...

    def launch(self, background: bool = False, cwd: str | None = None, *, stdin: bytes | None = None) -> Self: ...

    def kill(self, signal_num: int = 15) -> bool: ...

    def read_logs(self): ...

    def poll(self) -> int | None: ...

    def wait(self, timeout: int | None = None) -> int: ...

    def terminate(self, graceful_timeout: float = 5.0) -> bool: ...

    def kill_tree(self, graceful_timeout: float = 2.0) -> int: ...

    def kill_children_db(self) -> int: ...

    @classmethod
    def get_running(cls, process_type: str | None = None, machine: Machine | None = None) -> QuerySet[Process]: ...

    @classmethod
    def get_running_count(cls, process_type: str | None = None, machine: Machine | None = None) -> int: ...

    @classmethod
    def stop_all(cls, process_type: str | None = None, machine: Machine | None = None, graceful: bool = True) -> int: ...

    @classmethod
    def get_next_worker_id(cls, process_type: str = "worker", machine: Machine | None = None) -> int: ...
```

Each [process record](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py) stores the argument list in `cmd` and a directory for `stdout.log` and `stderr.log` in `pwd`. Set `parent` to link related runs. Pass `cwd` to [`launch()`](#processlaunch) to run a command in a different directory.

```python
check = Process.objects.create(machine=run.machine, binary=binary, cmd=run.cmd, pwd=mkdtemp())
check.launch(background=True)
exit_code = check.wait(timeout=60)
for line in check.tail_stdout(lines=20):
    print(line)
```

- **Read output** · [`launch()`](#processlaunch) waits for completion by default. For a background run, call [`poll()`](#processpoll) to check
  for an exit code or [`wait()`](#processwait) to wait for it. Follow output with `tail_stdout(follow=True)` and
  `tail_stderr(follow=True)`.
- **Monitor local commands** · Check [`get_cpu_percent()`](#processget_cpu_percent) and [`get_memory_info()`](#processget_memory_info). Use [`terminate()`](#processterminate) to stop a
  single command or [`kill_tree()`](#processkill_tree) to include its descendants.
- **Track a command already running** · Call [`Process.current()`](#processcurrent) inside a Python command and [`mark_exited()`](#processmark_exited)
  at shutdown. Run [`Process.cleanup_stale_running()`](#processcleanup_stale_running) on each machine to reconcile records left by interrupted
  jobs.
- **Customize Django admin** · Override `toolbar_title` or `change_diagram` in the [change form](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/templates/django_machine_process/change_form.html). The [diagram](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/templates/django_machine_process/change_diagram.html) links to child processes and a [list of programs](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/templates/django_machine_process/change_list.html) filtered by machine and provider.

#### `Process.mark_running`

```python
def mark_running(
    self,
    *,
    process_type: str | None = None,
    pwd: str | Path | None = None,
    worker_type: str = "",
    timeout: int | None = None,
    **fields: object,
) -> None: ...
```

Mark the record as running, clear its retry time and save any supplied details about its role.

#### `Process.heartbeat`

```python
def heartbeat(self) -> None: ...
```

Update the modification time so monitors can see that a worker is still active.

#### `Process.mark_exited`

```python
def mark_exited(self, *, exit_code: int = 0) -> None: ...
```

Record the exit code and end time, then clear the retry time.

#### `Process.current_readonly`

```python
@classmethod
def current_readonly(cls) -> Self | None: ...
```

Return the cached record for the current process, or `None` if it has not registered in this interpreter.

#### `Process.current`

```python
@classmethod
def current(cls) -> Self: ...
```

Call from a running Python command to register the command itself.

The first call matches the process ID and start time against saved records or creates a row with the
command, machine and parent. Later calls reuse that record. Call [`mark_exited()`](#processmark_exited) on shutdown to save the
exit code and end time.

#### `Process.cleanup_stale_running`

```python
@classmethod
def cleanup_stale_running(cls, machine: Machine | None = None) -> int: ...
```

Mark stale process records as exited and return the number updated.

Run this periodically on each machine to reconcile interrupted jobs.

#### `Process.get_descendants`

```python
def get_descendants(self, include_self: bool = False): ...
```

Return a Django queryset of all recorded children and their descendants.

#### `Process.is_running`

```python
@property
def is_running(self) -> bool: ...
```

Check the live local process. For a different machine or process ID namespace, use the saved status.

#### `Process.get_memory_info`

```python
def get_memory_info(self) -> dict | None: ...
```

Return resident and virtual memory in bytes as `rss` and `vms`, or `None` if unavailable.

#### `Process.get_cpu_percent`

```python
def get_cpu_percent(self) -> float | None: ...
```

Sample local CPU use for a tenth of a second. Return a percentage or `None` if unavailable.

#### `Process.tail_stdout`

```python
def tail_stdout(self, lines: int = 50, follow: bool = False): ...
```

Yield recent lines of standard output. Use `follow=True` to keep waiting for new lines.

#### `Process.tail_stderr`

```python
def tail_stderr(self, lines: int = 50, follow: bool = False): ...
```

Yield recent lines of standard error. Use `follow=True` to keep waiting for new lines.

#### `Process.launch`

```python
def launch(self, background: bool = False, cwd: str | None = None, *, stdin: bytes | None = None) -> Self: ...
```

Run the saved command, record its process ID and start time, and return this record.

The default call waits for completion and saves `stdout`, `stderr` and `exit_code`. Use
`background=True` to return after startup, then call [`poll()`](#processpoll) or [`wait()`](#processwait) to record completion. Only
foreground commands accept `stdin` bytes.

#### `Process.poll`

```python
def poll(self) -> int | None: ...
```

Check a background command without waiting.

Return `None` while it runs. On completion, save the logs, end time and exit code, then return the code.

#### `Process.wait`

```python
def wait(self, timeout: int | None = None) -> int: ...
```

Wait for a background command and record its result through [`poll()`](#processpoll).

Return the exit code or raise `TimeoutError` when the limit in seconds expires. The default limit comes
from the process record.

#### `Process.terminate`

```python
def terminate(self, graceful_timeout: float = 5.0) -> bool: ...
```

Ask a local process to stop, then force it to exit after the timeout in seconds.

Mark the row as exited and return whether the operation succeeded.

#### `Process.kill_tree`

```python
def kill_tree(self, graceful_timeout: float = 2.0) -> int: ...
```

Stop this local process and its operating system descendants together.

Allow `graceful_timeout` seconds before forcing exit and return the number stopped.

### `ConfigSetQuerySet`

[`from django_machine_process.models import ConfigSetQuerySet`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L2065)

```python
class ConfigSetQuerySet(models.QuerySet):
    def update(self, **kwargs): ...

    def delete(self): ...

    def bulk_update(self, objs, fields, batch_size=None): ...

    def bulk_create(self, objs, *args, **kwargs): ...
```

### `ConfigSet`

[`from django_machine_process.models import ConfigSet`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L2080)

```python
class ConfigSet(models.Model):
    @property
    def machine(self) -> Machine: ...

    def save(self, *args, **kwargs): ...

    def delete(self, *args, **kwargs): ...

    @staticmethod
    def overrides(config, inherited): ...

    @classmethod
    def from_config(cls, config: dict, *, created_from_label: str, created_from=None, parent: ConfigSet | None = None) -> Self: ...

    def get_config(self) -> dict: ...
```

Subclass this model to keep an append-only history of the settings used by each run.

Use [`from_config()`](#configsetfrom_config) when settings change. Each new record identifies the process that saved it. Call
[`get_config()`](#configsetget_config) to rebuild earlier settings from saved values, even after defaults change.

#### `ConfigSet.from_config`

```python
@classmethod
def from_config(cls, config: dict, *, created_from_label: str, created_from=None, parent: ConfigSet | None = None) -> Self: ...
```

Pass all current settings and a label identifying their source.

If you supply a parent, this saves only changed values and the names of removed keys. It excludes keys
marked sensitive and returns the new record.

#### `ConfigSet.get_config`

```python
def get_config(self) -> dict: ...
```

Rebuild the saved configuration by applying overrides and removals in order from the root.
Read saved values because callers may have edited a dict in memory.
