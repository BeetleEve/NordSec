from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.listings import services
from apps.listings.models import ItemAction, Item
from .base import AidCase


class BookingTests(AidCase):
    def setUp(self):
        self.item = self.make_item(latitude='69.345', longitude='88.201')
        self.url = self.item.get_absolute_url()
        self.book = reverse('book_item', args=[self.item.pk])
        self.cancel = reverse('cancel_booking', args=[self.item.pk])

    def test_booking_hides_all_public_surfaces_and_can_be_released(self):
        ItemAction.objects.create(kind=ItemAction.Kind.FAVORITE, user=self.other, item=self.item)
        self.client.force_login(self.recipient)
        self.assertEqual(self.client.get(self.book).status_code, 405)
        self.assertRedirects(self.client.post(self.book), self.url)
        self.assertContains(self.client.get(reverse('dashboard')), self.item.title)
        self.assertContains(self.client.get(self.url), 'Отменить бронь')
        self.client.force_login(self.other)
        for page in ['catalog', 'home', 'favorites']:
            self.assertNotContains(self.client.get(reverse(page)), self.item.title)
        self.assertEqual(self.client.get(reverse('map_markers')).json()['items'], [])
        for url in [self.url, reverse('item_contact', args=[self.item.pk])]:
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(self.cancel).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.force_login(self.donor)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.client.force_login(self.recipient)
        self.assertRedirects(self.client.post(self.cancel), reverse('dashboard'))
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_limits_and_expiry_without_background_job(self):
        with self.assertRaises(ValidationError):
            services.book_item(self.donor, self.item.pk)
        services.book_item(self.recipient, self.item.pk)
        with self.assertRaises(ValidationError):
            services.book_item(self.recipient, self.make_item().pk)
        Item.objects.filter(pk=self.item.pk).update(reserved_until=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.client.get(self.url).status_code, 200)
        with self.assertRaises(ValidationError):
            services.book_item(self.recipient, self.item.pk)
        services.book_item(self.other, self.item.pk)

    def test_street_booking_is_capped_and_closed_listing_is_not_reopened(self):
        expiry = timezone.now()+timedelta(minutes=5)
        street = self.make_item(placement='street', expires_at=expiry)
        held = services.book_item(self.recipient, street.pk)
        self.assertEqual(held.reserved_until, expiry)
        services.withdraw_item(self.donor, street.pk, 'Забрали')
        street.refresh_from_db()
        self.assertIsNone(street.reserved_by_id)
        self.assertEqual(self.client.get(street.get_absolute_url()).status_code, 404)

    def test_database_rejects_partial_booking(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Item.objects.filter(pk=self.item.pk).update(reserved_by=self.recipient)

    def test_only_moderators_can_publish_current_revision(self):
        item = self.make_item(status='review')
        url = reverse('item_review', args=[item.pk])
        data = {'revision': item.updated_at.isoformat(), 'action': 'approve'}
        self.client.force_login(self.recipient)
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.client.force_login(self.coordinator)
        self.assertContains(self.client.get(reverse('dashboard')), item.title)
        item.title = 'Другая редакция'
        item.save()
        self.client.post(url, data)
        item.refresh_from_db()
        self.assertEqual(item.status, 'review')
        data['revision'] = item.updated_at.isoformat()
        self.assertRedirects(self.client.post(url, data), reverse('workspace'))
        item.refresh_from_db()
        self.assertEqual(item.reviewed_by, self.coordinator)
        self.assertEqual(item.status, 'available')
