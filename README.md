# django-machine-process

[![Tests](https://github.com/ArchiveBox/django-machine-process/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ArchiveBox/django-machine-process/actions/workflows/tests.yml)
![Django 6.0+](https://img.shields.io/badge/Django-6.0%2B-0C4B33?logo=django&logoColor=white)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-306998?logo=python&logoColor=white)

⚙️ **Run commands from Django and keep a searchable history in the admin.** Each run records the machine, command, start time, exit code and output. You can see which version of a program ran after the process has exited and the operating system has reused its ID.

![Searchable Django admin history of commands that package and verify files](https://raw.githubusercontent.com/ArchiveBox/django-machine-process/main/docs/images/processes.png)

- **Machine** records hardware, operating system and disk space. **NetworkInterface** records the network used by a process.
- **Binary** identifies an installed program by machine, path and version.
- **Process** tracks one command and its child processes. **ConfigSet** lets multiple runs share a saved configuration while keeping individual overrides.

```mermaid
flowchart LR
    Machine -->|runs| Process
    Machine -->|has| Binary
    Binary -->|used by| Process
    NetworkInterface --> Process
    ConfigSet --> Process
    Process -->|starts| Child[Child process]
```

1. **Install**

   ```sh
   uv add git+https://github.com/ArchiveBox/django-machine-process.git
   ```

2. **`settings.py`** · Use an existing Django app or create one with `uv run manage.py startapp jobs`.

   ```python
   INSTALLED_APPS += ["django_machine_process", "jobs"]
   ```

3. **[`jobs/models.py`](https://github.com/ArchiveBox/django-machine-process/blob/main/tests/jobs/models.py)** · Django creates the tables in your app. Keep all five models together so Django can connect their foreign keys.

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

5. **Run a command** · Use a separate working directory per run for `stdout.log` and `stderr.log`.

   ```python
   import sys
   from tempfile import mkdtemp
   from jobs.models import Machine, Process

   run = Process.objects.create(machine=Machine.current(), cmd=[sys.executable, "-m", "site"], pwd=mkdtemp())
   run.launch()
   print(run.exit_code, run.stdout)
   ```

🖥️ **Optional diagrams** · [django-admin-change-form](https://github.com/ArchiveBox/django-admin-change-form) connects the process, installed program and machine at the top of each record.

```sh
uv add git+https://github.com/ArchiveBox/django-admin-change-form.git
```

```python
INSTALLED_APPS += ["django_admin_change_form"]
```

![A completed process links to the machine and OpenSSL version it used](https://raw.githubusercontent.com/ArchiveBox/django-machine-process/main/docs/images/process.png)

![OpenSSL installation with its version, installation state and linked process](https://raw.githubusercontent.com/ArchiveBox/django-machine-process/main/docs/images/binary.png)

![Programs found on the machine's PATH with their versions and recent process IDs](https://raw.githubusercontent.com/ArchiveBox/django-machine-process/main/docs/images/provider.png)

🔗 [Django abstract models](https://docs.djangoproject.com/en/6.0/topics/db/models/#abstract-base-classes) · [Python subprocess](https://docs.python.org/3/library/subprocess.html) · psutil ([PyPI](https://pypi.org/project/psutil/), [GitHub](https://github.com/giampaolo/psutil)) · abxpkg ([PyPI](https://pypi.org/project/abxpkg/), [GitHub](https://github.com/ArchiveBox/abxpkg)) · [django-abx-search](https://github.com/ArchiveBox/django-abx-search)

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

[`from django_machine_process.models import Machine`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L131)

Subclass this model to identify the computer that runs each command.

Call `Machine.current()` before creating a process. On first use it looks up the host ID, creates a row
if needed and refreshes stale hardware and operating system details. Later calls reuse the cached row.
Use `current_readonly()` for a lookup without writes.

### `NetworkInterface`

[`from django_machine_process.models import NetworkInterface`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L285)

Subclass this model to record which network a machine used.

Call `NetworkInterface.current()` when a job needs the local and public IP addresses and DNS server. It
reuses the last known interface or detects and saves one. Pass `refresh=True` to check for changes once
cached details expire. Detection may contact an external service.

### `Binary`

[`from django_machine_process.models import Binary`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L405)

Subclass this model to track installed programs and pending installations per machine.

Link a [`Process`](#process) to the specific program it ran. The path, version and checksum distinguish
installations, so older commands keep their original program details.

#### `Binary.from_json`

Call after discovering a program or requesting installation.

Pass a dictionary with `name` and either `abspath` for an installed program or `binproviders` to queue
installation. This creates or updates the local machine’s record and returns it, or returns `None` for
incomplete input.

`from_json(record: dict[str, Any], overrides: dict[str, Any] | None = None)`

### `Process`

[`from django_machine_process.models import Process`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L789)

Subclass this model to store one row per command.

Before calling [`launch()`](#processlaunch), create a row with `machine`, a list of command arguments in `cmd` and a
separate working directory in `pwd` for the logs. Set `parent` to link related runs. Inspect `root`,
`ancestors` and `get_descendants()` to follow that history.

#### `Process.current`

Call from a running Python command to register the command itself.

The first call matches the process ID and start time against saved records or creates a row with the
command, machine and parent. Later calls reuse that record. Call `mark_exited()` on shutdown to save the
exit code and end time.

`current() -> Self`

#### `Process.launch`

Run the saved command, record its process ID and start time, and return this record.

The default call waits for completion and saves `stdout`, `stderr` and `exit_code`. Use
`background=True` to return after startup, then call [`poll()`](#processpoll) or [`wait()`](#processwait) to record completion. Only
foreground commands accept `stdin` bytes.

`launch(background=False, cwd=None, *, stdin=None)`

#### `Process.poll`

Check a background command without waiting.

Return `None` while it runs. On completion, save the logs, end time and exit code, then return the code.

`poll() -> int | None`

#### `Process.wait`

Wait for a background command and record its result through [`poll()`](#processpoll).

Return the exit code or raise `TimeoutError` when the limit in seconds expires. The default limit comes
from the process record.

`wait(timeout: int | None = None) -> int`

#### `Process.terminate`

Ask a local process to stop, then force it to exit after the timeout in seconds.

Mark the row as exited and return whether the operation succeeded.

`terminate(graceful_timeout: float = 5.0) -> bool`

### `ConfigSet`

[`from django_machine_process.models import ConfigSet`](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L2063)

Subclass this model to keep an append-only history of the settings used by each run.

Use [`from_config()`](#configsetfrom_config) when settings change. Each new record identifies the process that saved it. Call
`get_config()` to rebuild earlier settings from saved values, even after defaults change.

#### `ConfigSet.from_config`

Pass all current settings and a label identifying their source.

If you supply a parent, this saves only changed values and the names of removed keys. It excludes keys
marked sensitive and returns the new record.

`from_config(config, *, created_from_label, created_from=None, parent=None)`
