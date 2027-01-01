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

- **[Machine](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L131)** · `Machine.current()` identifies the host and updates stale hardware and operating system details. `current_readonly()` looks up an existing record.
- **[NetworkInterface](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L285)** · `NetworkInterface.current()` records local and public IP addresses and DNS servers. Public address detection can contact an external service.
- **[Binary](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L405)** · Pass `name` and `abspath` to `Binary.from_json()` for an installed program or `name` and `binproviders` to queue installation. Save the version and checksum to distinguish different installations.
- **[ConfigSet](https://github.com/ArchiveBox/django-machine-process/blob/main/django_machine_process/models.py#L2066)** · `ConfigSet.from_config()` records a run’s settings and their sources, excluding sensitive fields. Pass a parent to track changes. Use `get_config()` to read the settings from a previous run.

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
