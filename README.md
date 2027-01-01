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

[`django_machine_process/change_form.html`](#django_machine_processchange_formhtml) · [`django_machine_process/change_diagram.html`](#django_machine_processchange_diagramhtml) · [`django_machine_process/change_list.html`](#django_machine_processchange_listhtml) · [`Machine`](#machine) · [`NetworkInterface`](#networkinterface) · [`Binary`](#binary) · [`Process`](#process) · [`ConfigSet`](#configset)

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

### `Machine`

[`from django_machine_process.models import Machine`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L130)

```text
class Machine(ModelWithHealthStats):
    @classmethod
    def identity_filter(cls, guid): ...
    def needs_recheck(self): ...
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

#### `Machine.current_readonly`

Find the local machine without registering it.

Returns `None` if absent. Supply field names to load only those fields and the machine identifier.

#### `Machine.current`

Get or register the local machine.

The first call checks for stale hardware details and later calls reuse the cached instance.

### `NetworkInterface`

[`from django_machine_process.models import NetworkInterface`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L286)

```text
class NetworkInterface(ModelWithHealthStats):
    @classmethod
    def current(cls, refresh: bool = False) -> Self: ...
```

Subclass this model to record which network a machine used.

Call [`NetworkInterface.current()`](#networkinterfacecurrent) when a job needs the local and public IP addresses and DNS server. It
reuses the last known interface or detects and saves one. Pass `refresh=True` to check for changes once
cached details expire. Detection may contact an external service.

#### `NetworkInterface.current`

Return the latest known interface for this machine.

If none exists, discover it. Set `refresh=True` to repeat detection when the cached information is old.

### `Binary`

[`from django_machine_process.models import Binary`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L407)

```text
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

True when the record has a path and its status is installed.

#### `Binary.from_json`

Call after discovering a program or requesting installation.

Pass a dictionary with `name` and either `abspath` for an installed program or `binproviders` to queue
installation. This creates or updates the local machine’s record and returns it, or returns `None` for
incomplete input.

### `Process`

[`from django_machine_process.models import Process`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L794)

```text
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
    def safe_update(
        self, update_fields: dict[str, Any], *, refresh: bool = True,
        extra_filter: dict[str, Any] | None = None,
    ) -> bool: ...
    def update_and_requeue(self, **kwargs) -> bool: ...
    def mark_running(
        self, *, process_type: str | None = None, pwd: str | Path | None = None,
        worker_type: str = '', timeout: int | None = None, **fields: object,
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
    def launch(
        self, background: bool = False, cwd: str | None = None, *,
        stdin: bytes | None = None,
    ) -> Self: ...
    def kill(self, signal_num: int = 15) -> bool: ...
    def read_logs(self): ...
    def poll(self) -> int | None: ...
    def wait(self, timeout: int | None = None) -> int: ...
    def terminate(self, graceful_timeout: float = 5.0) -> bool: ...
    def kill_tree(self, graceful_timeout: float = 2.0) -> int: ...
    def kill_children_db(self) -> int: ...
    @classmethod
    def get_running(
        cls, process_type: str | None = None, machine: Machine | None = None,
    ) -> QuerySet[Process]: ...
    @classmethod
    def get_running_count(
        cls, process_type: str | None = None, machine: Machine | None = None,
    ) -> int: ...
    @classmethod
    def stop_all(
        cls, process_type: str | None = None, machine: Machine | None = None,
        graceful: bool = True,
    ) -> int: ...
    @classmethod
    def get_next_worker_id(
        cls, process_type: str = 'worker', machine: Machine | None = None,
    ) -> int: ...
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

Mark the record as running, clear its retry time and save any supplied details about its role.

#### `Process.heartbeat`

Update the modification time so monitors can see that a worker is still active.

#### `Process.mark_exited`

Record the exit code and end time, then clear the retry time.

#### `Process.current_readonly`

Return the cached record for the current process, or `None` if it has not registered in this interpreter.

#### `Process.current`

Call from a running Python command to register the command itself.

The first call matches the process ID and start time against saved records or creates a row with the
command, machine and parent. Later calls reuse that record. Call [`mark_exited()`](#processmark_exited) on shutdown to save the
exit code and end time.

#### `Process.cleanup_stale_running`

Mark stale process records as exited and return the number updated.

Run this periodically on each machine to reconcile interrupted jobs.

#### `Process.get_descendants`

Return a Django queryset of all recorded children and their descendants.

#### `Process.is_running`

Check the live local process. For a different machine or process ID namespace, use the saved status.

#### `Process.get_memory_info`

Return resident and virtual memory in bytes as `rss` and `vms`, or `None` if unavailable.

#### `Process.get_cpu_percent`

Sample local CPU use for a tenth of a second. Return a percentage or `None` if unavailable.

#### `Process.tail_stdout`

Yield recent lines of standard output. Use `follow=True` to keep waiting for new lines.

#### `Process.tail_stderr`

Yield recent lines of standard error. Use `follow=True` to keep waiting for new lines.

#### `Process.launch`

Run the saved command, record its process ID and start time, and return this record.

The default call waits for completion and saves `stdout`, `stderr` and `exit_code`. Use
`background=True` to return after startup, then call [`poll()`](#processpoll) or [`wait()`](#processwait) to record completion. Only
foreground commands accept `stdin` bytes.

#### `Process.poll`

Check a background command without waiting.

Return `None` while it runs. On completion, save the logs, end time and exit code, then return the code.

#### `Process.wait`

Wait for a background command and record its result through [`poll()`](#processpoll).

Return the exit code or raise `TimeoutError` when the limit in seconds expires. The default limit comes
from the process record.

#### `Process.terminate`

Ask a local process to stop, then force it to exit after the timeout in seconds.

Mark the row as exited and return whether the operation succeeded.

#### `Process.kill_tree`

Stop this local process and its operating system descendants together.

Allow `graceful_timeout` seconds before forcing exit and return the number stopped.

### `ConfigSet`

[`from django_machine_process.models import ConfigSet`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L2078)

```text
class ConfigSet(models.Model):
    @property
    def machine(self) -> Machine: ...
    def save(self, *args, **kwargs): ...
    def delete(self, *args, **kwargs): ...
    @staticmethod
    def overrides(config, inherited): ...
    @classmethod
    def from_config(
        cls, config: dict, *, created_from_label: str, created_from=None,
        parent: ConfigSet | None = None,
    ) -> Self: ...
    def get_config(self) -> dict: ...
```

Subclass this model to keep an append-only history of the settings used by each run.

Use [`from_config()`](#configsetfrom_config) when settings change. Each new record identifies the process that saved it. Call
[`get_config()`](#configsetget_config) to rebuild earlier settings from saved values, even after defaults change.

#### `ConfigSet.from_config`

Pass all current settings and a label identifying their source.

If you supply a parent, this saves only changed values and the names of removed keys. It excludes keys
marked sensitive and returns the new record.

#### `ConfigSet.get_config`

Rebuild the saved configuration by applying overrides and removals in order from the root.
Read saved values because callers may have edited a dict in memory.
