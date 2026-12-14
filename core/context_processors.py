from .fiscal import current_fy, today
from .models import Organization
from .permissions import perm_map


def app_context(request):
    ctx = {"org": Organization.get(), "current_fy": current_fy(), "today": today()}
    if request.user.is_authenticated:
        ctx["can"] = perm_map(request.user)
        if ctx["can"].get("approve"):
            from accounting.models import Voucher
            ctx["pending_count"] = Voucher.objects.filter(status=Voucher.PENDING).count()
    else:
        ctx["can"] = {}
    return ctx
