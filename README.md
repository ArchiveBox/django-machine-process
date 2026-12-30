# django-machine-process

[![Tests](https://github.com/ArchiveBox/django-machine-process/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ArchiveBox/django-machine-process/actions/workflows/tests.yml)
![Django 6.0+](https://img.shields.io/badge/Django-6.0%2B-0C4B33?logo=django&logoColor=white)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-306998?logo=python&logoColor=white)

⚙️ **Run commands from Django and keep a searchable history in the admin.** Each run records the machine, command, start time, exit code and output. You can see which version of a program ran after the process has exited and the operating system has reused its ID.

![Searchable Django admin history of commands that package and verify files](docs/images/processes.png)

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

3. **[`jobs/models.py`](tests/jobs/models.py)** · Django creates the tables in your app. Keep all five models together so Django can connect their foreign keys.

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

4. **[`jobs/admin.py`](tests/jobs/admin.py)** · Register the four admin pages. Limit access to trusted operators who can inspect logs and stop processes.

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

![A completed process links to the machine and OpenSSL version it used](docs/images/process.png)

![OpenSSL installation with its version, installation state and linked process](docs/images/binary.png)

![Programs found on the machine's PATH with their versions and recent process IDs](docs/images/provider.png)

🔗 [Django abstract models](https://docs.djangoproject.com/en/6.0/topics/db/models/#abstract-base-classes) · [Python subprocess](https://docs.python.org/3/library/subprocess.html) · psutil ([PyPI](https://pypi.org/project/psutil/), [GitHub](https://github.com/giampaolo/psutil)) · abxpkg ([PyPI](https://pypi.org/project/abxpkg/), [GitHub](https://github.com/ArchiveBox/abxpkg)) · [Model integration](https://github.com/ArchiveBox/ArchiveBox/blob/dev/archivebox/machine/models.py) · [Admin integration](https://github.com/ArchiveBox/ArchiveBox/blob/dev/archivebox/machine/admin.py)
