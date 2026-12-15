import uuid
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from apps.accounts.models import User


def photo_path(instance, filename):
    return f'items/{uuid.uuid4().hex}.jpg'


class Timestamped(models.Model):
    created_at = models.DateTimeField('Создано', auto_now_add=True)
    updated_at = models.DateTimeField('Изменено', auto_now=True)

    class Meta:
        abstract = True


class Contact(models.Model):
    name = models.CharField('Имя для связи', max_length=150)
    phone = models.CharField('Телефон', max_length=30)

    class Meta:
        db_table = 'contacts'
        db_table_comment = 'Контакты участников передачи: имя и телефон'
        verbose_name = 'контакт'
        verbose_name_plural = 'контакты'
        constraints = [models.UniqueConstraint(fields=['name', 'phone'], name='unique_contact_details')]

    def __str__(self):
        return self.name


class ContactRecord(Timestamped):
    class Meta:
        abstract = True

    @property
    def contact_name(self):
        return getattr(self, '_contact_name', None) if hasattr(self, '_contact_name') else (self.contact.name if self.contact_id else '')

    @contact_name.setter
    def contact_name(self, value):
        self._contact_name = value

    @property
    def contact_phone(self):
        return getattr(self, '_contact_phone', None) if hasattr(self, '_contact_phone') else (self.contact.phone if self.contact_id else '')

    @contact_phone.setter
    def contact_phone(self, value):
        self._contact_phone = value

    def save(self, *args, **kwargs):
        if not self.contact_id or hasattr(self, '_contact_name') or hasattr(self, '_contact_phone'):
            self.contact, _ = Contact.objects.get_or_create(name=self.contact_name, phone=self.contact_phone)
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = set(kwargs['update_fields']) | {'contact'}
        super().save(*args, **kwargs)
        self.__dict__.pop('_contact_name', None)
        self.__dict__.pop('_contact_phone', None)


class Category(models.Model):
    name = models.CharField('Название', max_length=80, unique=True)
    slug = models.SlugField('Код', unique=True)
    illustration = models.CharField('Иллюстрация', max_length=30, default='other')
    order = models.PositiveSmallIntegerField('Порядок', default=0)

    class Meta:
        db_table = 'categories'
        db_table_comment = 'Категории вещей'
        ordering = ['order', 'name']
        verbose_name = 'категория'
        verbose_name_plural = 'категории'

    def __str__(self):
        return self.name


class Item(ContactRecord):
    class Status(models.TextChoices):
        REVIEW = 'review', 'На проверке'
        AVAILABLE = 'available', 'Доступна'
        DELIVERED = 'delivered', 'Передана'
        WITHDRAWN = 'withdrawn', 'Закрыто'
        REJECTED = 'rejected', 'Отклонено'
        EXPIRED = 'expired', 'Метка устарела'

    class Placement(models.TextChoices):
        HOME = 'home', 'У владельца'
        STREET = 'street', 'На улице'

    class Condition(models.TextChoices):
        NEW = 'new', 'Новая'
        EXCELLENT = 'excellent', 'Отличное'
        GOOD = 'good', 'Хорошее'
        REPAIR = 'repair', 'Нужен ремонт / на запчасти'
        UNKNOWN = 'unknown', 'Не проверено'

    donor = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name='Автор', on_delete=models.PROTECT, null=True, blank=True, related_name='donated_items')
    registered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='registered_items')
    contact = models.ForeignKey(Contact, on_delete=models.PROTECT, related_name='items')
    title = models.CharField('Название вещи', max_length=140)
    category = models.ForeignKey(Category, verbose_name='Категория', on_delete=models.PROTECT, related_name='items')
    description = models.TextField('Описание', max_length=3000, blank=True)
    condition = models.CharField('Состояние', max_length=20, choices=Condition.choices, default=Condition.UNKNOWN, blank=True)
    size = models.CharField('Размер / габариты', max_length=80, blank=True)
    district = models.CharField('Район', max_length=20, choices=User.District.choices)
    pickup_address = models.CharField('Адрес', max_length=250, blank=True)
    placement = models.CharField('Где находится вещь', max_length=10, choices=Placement.choices, default=Placement.HOME)
    latitude = models.DecimalField('Широта', max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField('Долгота', max_digits=9, decimal_places=6, null=True, blank=True)
    location_accuracy = models.PositiveIntegerField('Погрешность геолокации, м', null=True, blank=True)
    expires_at = models.DateTimeField('Метка видна до', null=True, blank=True, db_index=True)
    status = models.CharField('Статус', max_length=20, choices=Status.choices, default=Status.REVIEW, db_index=True)
    photo = models.ImageField('Фото', upload_to=photo_path, blank=True)
    review_reason = models.TextField('Причина решения', max_length=1500, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='reviewed_items')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField('Дата публикации', null=True, blank=True, db_index=True)

    reserved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                    related_name='booked_items', null=True, blank=True)
    reserved_until = models.DateTimeField('Бронь до', null=True, blank=True, db_index=True)

    @property
    def is_reserved(self):
        from django.utils import timezone
        return bool(self.reserved_until and self.reserved_until > timezone.now())

    donor_name = property(lambda self: self.contact_name, lambda self, value: setattr(self, 'contact_name', value))

    class Meta:
        db_table = 'items'
        db_table_comment = 'Объявления о вещах'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['status', 'category', 'district'], name='item_catalog_idx'), models.Index(fields=['placement', 'expires_at'], name='item_map_lifetime_idx')]
        constraints = [models.CheckConstraint(condition=(Q(latitude__isnull=True, longitude__isnull=True) | Q(latitude__isnull=False, longitude__isnull=False, latitude__gte=-90, latitude__lte=90, longitude__gte=-180, longitude__lte=180)), name='valid_item_coordinates'),
            models.CheckConstraint(condition=(Q(reserved_by__isnull=True, reserved_until__isnull=True) |
                (Q(reserved_by__isnull=False, reserved_until__isnull=False, status='available') &
                 ~Q(reserved_by=models.F('donor')) & (Q(expires_at__isnull=True) | Q(reserved_until__lte=models.F('expires_at'))))),
                name='valid_item_booking')]
        verbose_name = 'вещь'
        verbose_name_plural = 'вещи'

    def get_absolute_url(self):
        return reverse('item_detail', args=[self.pk])

    def __str__(self):
        return self.title


class Notification(models.Model):
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notifications')
    title = models.CharField(max_length=150)
    message = models.TextField(max_length=1500)
    url = models.CharField(max_length=250, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'notifications'
        db_table_comment = 'Уведомления пользователей'
        ordering = ['-created_at']


class ItemAction(models.Model):
    class Kind(models.TextChoices):
        FAVORITE = 'favorite', 'В избранном'
        COMPLAINT = 'unsafe', 'Жалоба'

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name='actions')
    kind = models.CharField(max_length=10, choices=Kind.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'item_actions'
        db_table_comment = 'Избранное и жалобы пользователей'
        constraints = [
            models.UniqueConstraint(fields=['item', 'user', 'kind'], name='one_action_per_kind'),
            models.CheckConstraint(condition=Q(kind__in=['favorite', 'unsafe']), name='known_item_action'),
        ]


class HelpRequest(Timestamped):
    class Status(models.TextChoices):
        OPEN = 'open', 'Ищем волонтёра'
        TAKEN = 'taken', 'Волонтёр откликнулся'
        DONE = 'done', 'Выполнено'
        CANCELLED = 'cancelled', 'Запрос закрыт'

    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name='help_requests')
    requester = models.ForeignKey(User, on_delete=models.PROTECT, related_name='help_requested')
    volunteer = models.ForeignKey(User, on_delete=models.PROTECT, related_name='help_taken', null=True, blank=True)
    kind = models.CharField('Какая помощь нужна', choices=User.Assistance.choices, max_length=10)
    phone = models.CharField('Телефон для связи', max_length=30)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)

    class Meta:
        db_table = 'help_requests'
        db_table_comment = 'Помощь с конкретными вещами'
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['item'], condition=Q(status__in=['open', 'taken']),
                                    name='one_active_help_per_item'),
            models.CheckConstraint(condition=~Q(requester=models.F('volunteer')), name='cannot_take_own_request'),
            models.CheckConstraint(condition=(
                Q(status='open', volunteer__isnull=True) |
                Q(status__in=['taken', 'done'], volunteer__isnull=False) |
                Q(status='cancelled')
            ), name='valid_help_state'),
        ]


class AuditLog(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    entity = models.CharField(max_length=30)
    object_id = models.PositiveBigIntegerField()
    action = models.CharField(max_length=120)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    note = models.TextField(max_length=2000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'activity_log'
        db_table_comment = 'История действий участников'
        ordering = ['-created_at']
        verbose_name = 'событие'
        verbose_name_plural = 'журнал событий'


class LoginAttempt(models.Model):
    key = models.CharField(max_length=64, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'access_attempts'
        db_table_comment = 'Ограничение частых запросов входа'
