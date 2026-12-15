from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.listings import services
from apps.listings.models import HelpRequest, Item, ItemAction, Notification
from .base import AidCase


class VolunteerTests(AidCase):
    def setUp(self):
        self.item = self.make_item()
        self.cabinet = reverse('dashboard')
        self.url = reverse('request_help', args=[self.item.pk])
        self.phone = '+79005553281'
        self.payload = {'kind': 'drive', 'phone': self.phone, 'consent': 'on'}

    def send(self, user):
        self.client.force_login(user)
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 302)
        return HelpRequest.objects.get(item=self.item)

    def test_application_requires_human_review(self):
        self.client.force_login(self.other)
        apply = reverse('volunteer_apply')
        review = reverse('volunteer_review', args=[self.other.pk])
        self.assertContains(self.client.get(reverse('volunteers')), 'Стать волонтёром')
        self.client.post(apply, {'skills': 'drive', 'consent': 'on'})
        self.other.refresh_from_db()
        self.assertFalse(self.other.is_volunteer)
        self.assertIsNotNone(self.other.volunteer_applied_at)
        data = {'revision': self.other.volunteer_applied_at.isoformat(), 'action': 'approve'}
        self.assertEqual(self.client.post(review, data).status_code, 403)
        self.client.force_login(self.coordinator)
        self.assertContains(self.client.get(self.cabinet), data['revision'])
        self.client.post(review, {**data, 'action': 'reject'})
        self.other.refresh_from_db()
        self.assertIsNone(self.other.volunteer_applied_at)
        self.assertFalse(self.other.is_volunteer)
        self.client.force_login(self.other)
        self.client.post(apply, {'skills': 'lift', 'consent': 'on'})
        self.client.force_login(self.coordinator)
        self.client.post(review, data)
        self.other.refresh_from_db()
        self.assertFalse(self.other.is_volunteer)
        data['revision'] = self.other.volunteer_applied_at.isoformat()
        self.client.post(review, data)
        self.other.refresh_from_db()
        self.assertTrue(self.other.is_volunteer)
        self.assertIsNone(self.other.volunteer_applied_at)

    def test_request_claim_privacy_return_and_completion(self):
        job = self.send(self.donor)
        url = reverse('change_help', args=[job.pk])
        self.client.post(self.url, self.payload)
        self.assertEqual(HelpRequest.objects.count(), 1)
        self.assertTrue(Notification.objects.filter(recipient=self.volunteer, title='Нужна помощь').exists())
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url, {'action': 'take'}).status_code, 403)
        self.client.force_login(self.volunteer)
        response = self.client.get(self.cabinet)
        self.assertContains(response, 'Взять запрос')
        self.assertNotContains(response, self.phone)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url, {'action': 'take'})
        self.assertContains(self.client.get(self.cabinet), self.phone)
        self.client.force_login(self.donor)
        self.assertContains(self.client.get(self.cabinet), self.volunteer.username)
        self.client.force_login(self.volunteer)
        self.client.post(url, {'action': 'release'})
        self.assertNotContains(self.client.get(self.cabinet), self.phone)
        self.client.post(url, {'action': 'take'})
        self.client.post(url, {'action': 'finish'})
        job.refresh_from_db()
        self.assertEqual(job.status, 'done')
        self.assertNotContains(self.client.get(self.cabinet), self.phone)

    def test_request_requires_owner_or_booking_and_closes_with_it(self):
        self.client.force_login(self.recipient)
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 403)
        services.book_item(self.recipient, self.item.pk)
        job = self.send(self.recipient)
        self.client.force_login(self.volunteer)
        self.assertEqual(self.client.get(self.item.get_absolute_url()).status_code, 404)
        self.client.post(reverse('change_help', args=[job.pk]), {'action': 'take'})
        services.cancel_booking(self.recipient, self.item.pk)
        job.refresh_from_db()
        self.assertEqual(job.status, 'cancelled')
        self.assertNotContains(self.client.get(self.cabinet), self.phone)

    def test_volunteer_cannot_claim_own_request(self):
        services.book_item(self.volunteer, self.item.pk)
        job = self.send(self.volunteer)
        url = reverse('change_help', args=[job.pk])
        self.assertEqual(self.client.post(url, {'action': 'take'}).status_code, 403)
        self.client.post(url, {'action': 'cancel'})
        job.refresh_from_db()
        self.assertEqual(job.status, 'cancelled')

    def test_postgres_availability_expiry_and_trigger(self):
        services.book_item(self.recipient, self.item.pk)
        job = self.send(self.recipient)
        with connection.cursor() as cursor:
            cursor.execute('SELECT id FROM available_items WHERE id = %s', [self.item.pk])
            self.assertIsNone(cursor.fetchone())
            cursor.execute('SELECT id FROM open_help_requests WHERE id = %s', [job.pk])
            self.assertEqual(cursor.fetchone(), (job.pk,))
        Item.objects.filter(pk=self.item.pk).update(reserved_until=timezone.now()-timedelta(seconds=5))
        call_command('expire_reservations', stdout=StringIO())
        self.item.refresh_from_db()
        job.refresh_from_db()
        self.assertIsNone(self.item.reserved_by_id)
        self.assertEqual(job.status, 'cancelled')
        with connection.cursor() as cursor:
            cursor.execute('SELECT id FROM available_items WHERE id = %s', [self.item.pk])
            self.assertEqual(cursor.fetchone(), (self.item.pk,))

    def test_favorite_and_complaint_can_coexist(self):
        self.client.force_login(self.recipient)
        toggle = reverse('favorite_toggle', args=[self.item.pk])
        self.client.post(toggle)
        services.signal_item(self.recipient, self.item.pk, 'unsafe')
        self.assertEqual(ItemAction.objects.count(), 2)
        self.client.post(toggle)
        self.assertEqual(ItemAction.objects.get().kind, ItemAction.Kind.COMPLAINT)
        self.assertNotContains(self.client.get(reverse('favorites')), self.item.title)

    def test_numeric_password_and_short_login_error(self):
        password = '859134692571'
        response = self.client.post(reverse('register'), {
            'first_name': 'Елена', 'username': 'lena-test', 'district': 'central',
            'password1': password, 'password2': password, 'consent': 'on',
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.objects.get(username='lena-test').check_password(password))
        self.client.logout()
        response = self.client.post(reverse('login'), {'username': 'lena-test', 'password': 'wrong'})
        self.assertContains(response, 'Неверный логин или пароль.')
        self.assertNotContains(response, 'регистру')
        self.assertNotContains(self.client.get(reverse('register')), 'состоять только из цифр')
