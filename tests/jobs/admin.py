from django.contrib import admin

from django_machine_process.admin import BinaryAdmin, MachineAdmin, NetworkInterfaceAdmin, ProcessAdmin

from .models import Binary, Machine, NetworkInterface, Process

admin.site.register(Machine, MachineAdmin)
admin.site.register(NetworkInterface, NetworkInterfaceAdmin)
admin.site.register(Binary, BinaryAdmin)
admin.site.register(Process, ProcessAdmin)
