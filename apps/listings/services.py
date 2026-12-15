"""Изменения объявлений выполняются в транзакциях PostgreSQL."""
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import User
from .models import Item, Notification, AuditLog
from .permissions import public_items

BOOKING_DURATION = timedelta(minutes=30)
BOOKING_EVENT = 'Вещь забронирована'


def audit(actor, obj, action, before=None, note=''):
    fields = set(before or {}) | {'status'}
    state = {k: str(getattr(obj, k)) for k in sorted(fields) if hasattr(obj, k)}
    AuditLog.objects.create(actor=actor, entity=obj._meta.model_name, object_id=obj.pk,
                            action=action, before=before or {}, after=state, note=note)


def notify(user, title, message, url=''):
    if user is not None:
        Notification.objects.create(recipient=user, title=title, message=message, url=url)


def notify_moderators(title, message, url=''):
    recipients = User.objects.filter(is_active=True).filter(
        Q(role=User.Role.MODERATOR) | Q(is_superuser=True))
    Notification.objects.bulk_create([Notification(recipient=u, title=title, message=message, url=url) for u in recipients])


def clear_booking(item, reason):
    if item.is_reserved:
        notify(item.reserved_by, 'Бронь отменена', f'{item.title}. {reason}')
    item.reserved_by = None
    item.reserved_until = None


def queue_listing(item):
    clear_booking(item, 'Автор изменил объявление.')
    item.status = Item.Status.REVIEW
    item.review_reason = ''
    item.reviewed_at = item.reviewed_by = item.accepted_at = None
    if item.placement == Item.Placement.HOME:
        item.expires_at = None
    elif not item.expires_at:
        item.expires_at = timezone.now() + timedelta(hours=6)
    item.save()
    notify_moderators('Объявление на проверку', item.title, item.get_absolute_url())


@transaction.atomic
def submit_item(actor, form):
    if Item.objects.filter(registered_by=actor, created_at__gte=timezone.now()-timedelta(minutes=1)).count() >= 5:
        raise ValidationError('Слишком много новых объявлений. Подождите минуту.')
    item = form.save(commit=False)
    item.registered_by = item.donor = actor
    queue_listing(item)
    audit(actor, item, 'Объявление создано')
    return item


@transaction.atomic
def edit_item(actor, item_id, form):
    obj = Item.objects.select_for_update().get(pk=item_id)
    if not actor.is_moderator and obj.donor_id != actor.pk:
        raise PermissionDenied
    if obj.status not in (Item.Status.REVIEW, Item.Status.REJECTED, Item.Status.AVAILABLE, Item.Status.EXPIRED):
        raise ValidationError('Объявление уже закрыто.')
    previous = {name: str(getattr(obj, name)) for name in ('status', 'title', 'placement', 'condition')}
    for name in form.Meta.fields:
        if name in form.cleaned_data:
            value = form.cleaned_data[name]
            setattr(obj, name, '' if name == 'photo' and value is False else value)
    if obj.expires_at and obj.expires_at <= timezone.now() and obj.placement == 'street':
        if not form.files.get('photo'):
            raise ValidationError('Метка устарела. Добавьте новое фото.')
        obj.expires_at = None
    queue_listing(obj)
    audit(actor, obj, 'Объявление отредактировано', previous)
    return obj


@transaction.atomic
def review_item(actor, item_id, action, reason='', revision=None):
    if not actor.is_moderator:
        raise PermissionDenied
    item = Item.objects.select_for_update().get(pk=item_id)
    if item.status != Item.Status.REVIEW or (revision is not None and revision != item.updated_at.isoformat()):
        raise ValidationError('Объявление изменилось. Откройте его заново.')
    if action not in ('approve', 'reject'):
        raise ValidationError('Неизвестное решение.')
    if action == 'reject' and not reason.strip():
        raise ValidationError('Укажите причину отказа.')
    previous = {'status': item.status}
    if action == 'approve':
        if item.expires_at and item.expires_at <= timezone.now():
            raise ValidationError('Срок отметки истёк.')
        item.status = Item.Status.AVAILABLE
        item.accepted_at = timezone.now()
    else:
        item.status = Item.Status.REJECTED
    item.review_reason = reason
    item.reviewed_by = actor
    item.reviewed_at = timezone.now()
    item.save()
    audit(actor, item, 'Объявление опубликовано' if action == 'approve' else 'Объявление отклонено', previous, reason)
    notify(item.donor, 'Объявление проверено', f'{item.title}. {item.get_status_display()}. {reason}', item.get_absolute_url())
    return item


@transaction.atomic
def withdraw_item(actor, item_id, reason):
    item = Item.objects.select_for_update().get(pk=item_id)
    if not actor.is_moderator and item.donor_id != actor.pk:
        raise PermissionDenied
    if item.status not in (Item.Status.REVIEW, Item.Status.AVAILABLE, Item.Status.REJECTED):
        raise ValidationError('Объявление уже закрыто.')
    previous = {'status': item.status}
    clear_booking(item, 'Объявление закрыто.')
    item.status = Item.Status.WITHDRAWN
    item.save()
    audit(actor, item, 'Объявление закрыто', previous, reason)
    return item


@transaction.atomic
def book_item(actor, item_id):
    # Сначала блокируем аккаунт, чтобы нельзя было занять две вещи параллельно.
    User.objects.select_for_update().get(pk=actor.pk)
    item = Item.objects.select_for_update().get(pk=item_id)
    now = timezone.now()
    if actor.pk == item.donor_id or not public_items().filter(pk=item.pk).exists():
        raise ValidationError('Вещь недоступна для брони.')
    if Item.objects.filter(reserved_by=actor, reserved_until__gt=now).exists():
        raise ValidationError('У вас уже есть бронь. Отменить её можно в кабинете.')
    if AuditLog.objects.filter(actor=actor, entity='item', object_id=item_id, action=BOOKING_EVENT,
                               created_at__gt=now-timedelta(hours=1)).exists():
        raise ValidationError('Повторная бронь этой вещи доступна через час после начала предыдущей.')
    item.reserved_until = now + BOOKING_DURATION
    if item.expires_at:
        item.reserved_until = min(item.reserved_until, item.expires_at)
    item.reserved_by = actor
    item.save(update_fields=['reserved_by', 'reserved_until'])
    audit(actor, item, BOOKING_EVENT, note=item.reserved_until.isoformat())
    notify(item.donor, BOOKING_EVENT, item.title, item.get_absolute_url())
    return item


@transaction.atomic
def cancel_booking(actor, item_id):
    item = Item.objects.select_for_update().get(pk=item_id)
    if item.reserved_by_id != actor.pk:
        raise PermissionDenied
    item.reserved_by = item.reserved_until = None
    item.save(update_fields=['reserved_by', 'reserved_until'])
    audit(actor, item, 'Бронь отменена')
    return item


@transaction.atomic
def signal_item(actor, item_id, kind):
    from .models import ItemAction
    if not actor.is_authenticated:
        raise PermissionDenied
    if kind != ItemAction.Kind.COMPLAINT:
        raise ValidationError('Неизвестная отметка.')
    obj = Item.objects.select_for_update().get(pk=item_id)
    if obj.status != Item.Status.AVAILABLE or (obj.expires_at and obj.expires_at <= timezone.now()):
        raise ValidationError('Это объявление уже закрыто.')
    _, created = ItemAction.objects.get_or_create(item=obj, user=actor, kind=kind)
    if not created:
        return obj
    notify_moderators('Жалоба на отметку', f'Проверьте объявление №{obj.pk}.', obj.get_absolute_url())
    if actor.is_moderator or obj.actions.filter(kind=kind).count() >= 2:
        clear_booking(obj, 'Публикация отправлена на проверку.')
        obj.reviewed_by = obj.reviewed_at = None
        obj.status = Item.Status.REVIEW
        obj.review_reason = 'Сообщения пользователей о подозрительной отметке.'
        obj.save()
    audit(actor, obj, 'Жалоба на объявление', note=kind)
    return obj
