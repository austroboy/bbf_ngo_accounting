from django.contrib import admin

from .models import Account, Budget, Donor, JournalLine, Project, Voucher


class LineInline(admin.TabularInline):
    model = JournalLine
    extra = 0


@admin.register(Voucher)
class VoucherAdmin(admin.ModelAdmin):
    list_display = ("number", "date", "type", "status", "party", "created_by")
    list_filter = ("type", "status", "source")
    search_fields = ("number", "narration", "party")
    inlines = [LineInline]


admin.site.register([Account, Donor, Project, Budget])
