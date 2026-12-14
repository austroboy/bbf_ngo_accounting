"""Automatic audit trail: every create / update / delete on tracked models is logged
with who did it, when, from which IP and exactly which fields changed."""
from decimal import Decimal

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.db.models.signals import post_delete, post_save, pre_save
from django.db.models.fields.files import FieldFile

from .middleware import get_current_ip, get_current_user

SKIP_FIELDS = {"updated_at", "created_at", "password", "last_login"}


def _val(v):
    if v is None:
        return None
    if isinstance(v, (int, float, bool, str)):
        return v
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, FieldFile):
        return v.name or None
    return str(v)


def snapshot(instance):
    data = {}
    for f in instance._meta.concrete_fields:
        if f.name in SKIP_FIELDS:
            continue
        if f.is_relation:
            rid = getattr(instance, f.attname)
            if rid is None:
                data[f.name] = None
            else:
                try:
                    data[f.name] = str(getattr(instance, f.name))
                except Exception:
                    data[f.name] = rid
        else:
            data[f.name] = _val(getattr(instance, f.attname))
    return data


def write_log(action, instance=None, changes=None, user=None, repr_text=None):
    from .models import AuditLog
    user = user or get_current_user()
    AuditLog.objects.create(
        user=user if (user and user.pk) else None,
        username=getattr(user, "username", "") or "system",
        action=action,
        model_name=instance._meta.verbose_name.title() if instance is not None else "",
        object_id=str(instance.pk) if instance is not None and instance.pk else "",
        object_repr=(repr_text or (str(instance) if instance is not None else ""))[:250],
        changes=changes or {},
        ip_address=get_current_ip(),
    )


def _pre_save(sender, instance, **kwargs):
    if instance.pk:
        try:
            instance._audit_old = snapshot(sender.objects.get(pk=instance.pk))
        except sender.DoesNotExist:
            instance._audit_old = None
    else:
        instance._audit_old = None


def _post_save(sender, instance, created, **kwargs):
    if getattr(instance, "_skip_audit", False):
        return
    new = snapshot(instance)
    if created:
        write_log("create", instance, {k: [None, v] for k, v in new.items() if v not in (None, "", False)})
    else:
        old = getattr(instance, "_audit_old", None) or {}
        diff = {k: [old.get(k), v] for k, v in new.items() if old.get(k) != v}
        if diff:
            write_log("update", instance, diff)


def _post_delete(sender, instance, **kwargs):
    write_log("delete", instance, {k: [v, None] for k, v in snapshot(instance).items() if v not in (None, "")})


def register(*models):
    for m in models:
        pre_save.connect(_pre_save, sender=m, dispatch_uid=f"audit_pre_{m.__name__}")
        post_save.connect(_post_save, sender=m, dispatch_uid=f"audit_post_{m.__name__}")
        post_delete.connect(_post_delete, sender=m, dispatch_uid=f"audit_del_{m.__name__}")


def _on_login(sender, request, user, **kwargs):
    write_log("login", user=user, repr_text=user.username)


def _on_logout(sender, request, user, **kwargs):
    if user:
        write_log("logout", user=user, repr_text=user.username)


def _on_failed(sender, credentials, request=None, **kwargs):
    write_log("login_failed", repr_text=f"Failed login for '{credentials.get('username', '')}'")


user_logged_in.connect(_on_login, dispatch_uid="audit_login")
user_logged_out.connect(_on_logout, dispatch_uid="audit_logout")
user_login_failed.connect(_on_failed, dispatch_uid="audit_login_failed")
