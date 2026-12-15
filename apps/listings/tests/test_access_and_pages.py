from django.urls import reverse
from apps.listings.models import Notification
from .base import AidCase


class AccessAndPageTests(AidCase):
    def test_public_pages_render(self):
        for name in ['home','catalog','about','privacy','volunteers','login','register']:
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code,200)

    def test_private_pages_require_login(self):
        for name in ['dashboard','my_items','notifications','profile','workspace']:
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code,302)

    def test_member_cannot_view_log_or_workspace(self):
        self.client.force_login(self.recipient)
        for name in ['workspace','audit_log']:
            self.assertEqual(self.client.get(reverse(name)).status_code,403)

    def test_coordinator_pages_render(self):
        self.client.force_login(self.coordinator)
        for name in ['dashboard','workspace','audit_log','item_create','profile']:
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code,200)

    def test_member_pages_render(self):
        self.client.force_login(self.recipient)
        for name in ['dashboard','my_items','favorites','notifications','profile','item_create']:
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code,200)

    def test_public_item_does_not_expose_contacts(self):
        item=self.make_item()
        response=self.client.get(item.get_absolute_url())
        self.assertContains(response,item.title)
        self.assertNotContains(response,item.pickup_address)
        self.assertNotContains(response,item.contact_phone)

    def test_pending_item_is_not_public(self):
        item=self.make_item(status='review')
        self.assertEqual(self.client.get(item.get_absolute_url()).status_code,404)
        self.client.force_login(self.donor)
        self.assertEqual(self.client.get(item.get_absolute_url()).status_code,200)

    def test_logout_requires_post(self):
        self.client.force_login(self.recipient)
        self.assertEqual(self.client.get(reverse('logout')).status_code,405)

    def test_filters_search_title_and_size(self):
        self.make_item(title='Куртка особенная',size='Размер XXL')
        self.make_item(title='Другая вещь')
        response=self.client.get(reverse('catalog'),{'q':'XXL'})
        self.assertContains(response,'Куртка особенная')
        self.assertNotContains(response,'Другая вещь')

    def test_read_notifications_only_changes_own_records(self):
        mine=Notification.objects.create(recipient=self.recipient,title='Для меня',message='Тест')
        other=Notification.objects.create(recipient=self.other,title='Для другого',message='Тест')
        self.client.force_login(self.recipient)
        self.client.post(reverse('notifications_read'))
        mine.refresh_from_db();other.refresh_from_db()
        self.assertIsNotNone(mine.read_at);self.assertIsNone(other.read_at)

    def test_favorite_does_not_create_reservation(self):
        from apps.listings.models import ItemAction
        item=self.make_item();self.client.force_login(self.recipient)
        self.client.post(reverse('favorite_toggle',args=[item.pk]))
        self.assertTrue(ItemAction.objects.filter(kind=ItemAction.Kind.FAVORITE, user=self.recipient,item=item).exists())
        item.refresh_from_db()
        self.assertIsNone(item.reserved_by_id)

    def test_get_review_does_not_change_item(self):
        item=self.make_item(status='review');self.client.force_login(self.coordinator)
        response=self.client.get(reverse('item_review',args=[item.pk]))
        self.assertRedirects(response, item.get_absolute_url())
        item.refresh_from_db();self.assertEqual(item.status,'review')
