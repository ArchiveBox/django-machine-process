# django-machine-process

[![Tests](https://github.com/ArchiveBox/django-machine-process/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ArchiveBox/django-machine-process/actions/workflows/tests.yml)
![Django 6.0+](https://img.shields.io/badge/Django-6.0%2B-0C4B33?logo=django&logoColor=white)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-306998?logo=python&logoColor=white)

⚙️ **Run commands from Django and keep a searchable history in the admin.** Each run records the machine, command, start time, exit code and output. You can see which version of a program ran after the process has exited and the operating system has reused its ID.

![Searchable Django admin history of commands that package and verify files](https://raw.githubusercontent.com/ArchiveBox/django-machine-process/main/docs/images/processes.png)

- **Investigate a failed run.** Filter by exit code, status or machine. Search commands, working directories, output and the environment each run used.
- **Trace a process tree.** Follow a parent command to its children, the program it used and the provider that installed it. Compare hardware, operating system and network details across machines.
- **Watch long jobs.** Launch in the background, follow both log files and sample local CPU and memory use. Operators can stop one process or a selection in the admin.
- **Recover after a restart.** Reconcile stale running records with local processes. Process IDs, start times and PID namespaces help distinguish a new process from an old one.
- **Reconstruct settings.** Share a saved configuration across runs. Each revision stores only changes and removed keys, leaving earlier values available for comparison.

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

2. **`settings.py`** · Django app named `jobs`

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

**Binary** · Inspect the program’s path, version and installation state. Follow its links to recent commands.

![OpenSSL installation with its version, installation state and linked process](https://raw.githubusercontent.com/ArchiveBox/django-machine-process/main/docs/images/binary.png)

**Provider** · Select an installation provider to compare the programs it supplies on one machine.

![Programs found on the machine's PATH with their versions and recent process IDs](https://raw.githubusercontent.com/ArchiveBox/django-machine-process/main/docs/images/provider.png)

🔗 [Django abstract models](https://docs.djangoproject.com/en/6.0/topics/db/models/#abstract-base-classes) · [Python subprocess](https://docs.python.org/3/library/subprocess.html) · psutil ([PyPI](https://pypi.org/project/psutil/), [GitHub](https://github.com/giampaolo/psutil)) · abxpkg ([PyPI](https://pypi.org/project/abxpkg/), [GitHub](https://github.com/ArchiveBox/abxpkg)) · [django-abx-search](https://github.com/ArchiveBox/django-abx-search)

[Machine and process models](https://github.com/ArchiveBox/ArchiveBox/blob/dev/archivebox/machine/models.py) · [Django admin integration](https://github.com/ArchiveBox/ArchiveBox/blob/dev/archivebox/machine/admin.py)

## API Reference

- **[Machine](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L131)** · `Machine.current()` identifies the host and updates stale hardware and operating system details. `current_readonly()` looks up an existing record.
- **[NetworkInterface](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L285)** · `NetworkInterface.current()` records local and public IP addresses and DNS servers. Public address detection can contact an external service.
- **[Binary](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L405)** · Pass `name` and `abspath` to `Binary.from_json()` for an installed program or `name` and `binproviders` to queue installation. Save the version and checksum to distinguish different installations.
- **[ConfigSet](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L2066)** · `ConfigSet.from_config()` records the source of a run’s settings and excludes fields marked sensitive. Pass a parent to store changes and removed keys. `get_config()` rebuilds the earlier values even after defaults change.

### `Process`

Each [process record](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L792) stores the argument list in `cmd` and a directory for `stdout.log` and `stderr.log` in `pwd`. Set `parent` to link related runs. Pass `cwd` to `launch()` to run a command in a different directory.

```python
check = Process.objects.create(machine=run.machine, binary=binary, cmd=run.cmd, pwd=mkdtemp())
check.launch(background=True)
exit_code = check.wait(timeout=60)
for line in check.tail_stdout(lines=20):
    print(line)
```

- **Read output** · `launch()` waits for completion by default. For a background run, call `poll()` to check for an exit code or `wait()` to wait for it. Follow output with `tail_stdout(follow=True)` and `tail_stderr(follow=True)`.
- **Monitor local commands** · Check `get_cpu_percent()` and `get_memory_info()`. Use `terminate()` to stop a single command or `kill_tree()` to include its descendants.
- **Track a command already running** · Call `Process.current()` inside a Python command and `mark_exited()` at shutdown. Run `Process.cleanup_stale_running()` on each machine to reconcile records left by interrupted jobs.
- **Customize Django admin** · Override `toolbar_title` or `change_diagram` in the [change form](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/templates/django_machine_process/change_form.html). The [diagram](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/templates/django_machine_process/change_diagram.html) links to child processes and a [list of programs](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/templates/django_machine_process/change_list.html) filtered by machine and provider.
