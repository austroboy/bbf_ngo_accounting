from django.contrib import admin

from .models import AuditLog, Organization, Role, UserProfile

admin.site.register([Organization, Role, UserProfile])


@admin.register(AuditLog)
class AuditAdmin(admin.ModelAdmin):
    list_display = ("timestamp", "username", "action", "model_name", "object_repr", "ip_address")
    list_filter = ("action", "model_name")

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
