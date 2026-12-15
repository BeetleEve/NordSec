from functools import wraps
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.db.models.expressions import RawSQL
from django.utils import timezone
from .models import Item


def moderator_required(view):
    @login_required
    @wraps(view)
    def guarded(request, *args, **kwargs):
        if not request.user.is_moderator:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return guarded


def current_items():
    return Item.objects.filter(Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()))


def public_items():
    return Item.objects.filter(pk__in=RawSQL('SELECT id FROM public.available_items', []))


def visible_items(user):
    if not user.is_authenticated:
        return public_items()
    if user.is_moderator:
        return Item.objects.all()
    return public_items() | Item.objects.filter(donor=user) | current_items().filter(
        status=Item.Status.AVAILABLE, reserved_by=user, reserved_until__gt=timezone.now())
