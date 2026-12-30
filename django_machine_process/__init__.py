"""### `django_machine_process/change_form.html`

With `django_admin_change_form` installed, the [model admins](django_machine_process/admin.py)
use this [template](django_machine_process/templates/django_machine_process/change_form.html)
when you open a machine, binary or process. Extend it and override `toolbar_title` to change
the heading or `change_diagram` to replace the diagram above the fields.

### `django_machine_process/change_diagram.html`

The [diagram](django_machine_process/templates/django_machine_process/change_diagram.html)
reads the saved relationships in `machine_diagram`. Follow a command back to its program,
installation provider and machine. On a process page, select a child process to open its own
branch of the process tree.

### `django_machine_process/change_list.html`

Selecting a provider opens the [binary list](django_machine_process/templates/django_machine_process/change_list.html)
filtered by `machine_id` and `binprovider`. When the list has results, the admin uses the first
row to build the provider diagram. The links use the Django admin URLs for your
[registered models](tests/jobs/admin.py).
"""
