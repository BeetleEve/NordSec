"""Exercise submitted browser forms, not only the underlying service methods."""
from io import BytesIO
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image
from apps.listings import services
from apps.listings.forms import ItemForm
from apps.listings.models import Item, AuditLog
from .base import AidCase


class BrowserFormWorkflowTests(AidCase):
    def test_owner_listing_to_direct_contact_through_post_forms(self):
        self.client.force_login(self.donor)
        response = self.client.post(reverse('item_create'), {
            'placement': 'home', 'title': 'Куртка из формы', 'category': self.category.pk,
            'description': 'Чистая зимняя куртка без повреждений.', 'condition': 'good',
            'size': 'M', 'district': 'central', 'pickup_address': 'Тестовый адрес А',
            'donor_name': 'Автор', 'contact_phone': '+79000000000',
        })
        self.assertEqual(response.status_code, 302)
        item = Item.objects.get(title='Куртка из формы')
        self.assertEqual(item.status, Item.Status.REVIEW)
        self.client.force_login(self.coordinator)
        self.client.post(reverse('item_review', args=[item.pk]), {'action':'approve','revision':item.updated_at.isoformat()})
        item.refresh_from_db()
        self.assertEqual(item.status, Item.Status.AVAILABLE)
        self.client.logout()
        response = self.client.get(item.get_absolute_url())
        self.assertNotContains(response, '+79000000000')
        self.assertNotContains(response, 'Тестовый адрес А')
        self.client.force_login(self.recipient)
        response = self.client.get(reverse('item_contact', args=[item.pk]))
        self.assertContains(response, '+79000000000')

    def test_photo_reencoded_and_metadata_removed(self):
        buffer = BytesIO()
        photo = Image.new('RGB', (20, 20), 'orange')
        exif = Image.Exif()
        exif[270] = 'Private image metadata'
        photo.save(buffer, 'JPEG', exif=exif)
        form = ItemForm(data={
            'title': 'Вещь', 'category': self.category.pk, 'description': 'Описание',
            'condition': 'good', 'district': 'central', 'pickup_address': 'Адрес',
            'donor_name': 'Имя', 'contact_phone': '+79000000000',
        }, files={'photo': SimpleUploadedFile('test.jpg', buffer.getvalue(), content_type='image/jpeg')})
        self.assertTrue(form.is_valid(), form.errors)
        cleaned = Image.open(form.cleaned_data['photo'])
        self.assertEqual(cleaned.format, 'JPEG')
        self.assertEqual(len(cleaned.getexif()), 0)

    def test_rejected_item_edit_records_changed_fields(self):
        item = self.make_item(status='rejected')
        form = ItemForm(data={
            'title': 'Уточнённая вещь', 'category': item.category_id, 'description': item.description,
            'condition': item.condition, 'district': item.district, 'pickup_address': item.pickup_address,
            'donor_name': item.donor_name, 'contact_phone': item.contact_phone,
        }, instance=item)
        self.assertTrue(form.is_valid(), form.errors)
        services.edit_item(self.donor, item.pk, form)
        entry = AuditLog.objects.get(entity='item', object_id=item.pk)
        self.assertNotEqual(entry.before['title'], entry.after['title'])
        self.assertEqual(entry.after['title'], 'Уточнённая вещь')

    def test_edit_hidden_until_an_administrator_approves_the_revision(self):
        item = self.make_item()
        services.book_item(self.recipient, item.pk)
        self.client.force_login(self.donor)
        response = self.client.post(reverse('item_edit', args=[item.pk]), {
            'title': 'Зимняя парка', 'category': item.category_id, 'placement': 'home',
            'condition': item.condition, 'district': item.district, 'pickup_address': item.pickup_address,
            'donor_name': item.donor_name, 'contact_phone': item.contact_phone,
        })
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.status, Item.Status.REVIEW)
        self.assertIsNone(item.reserved_by_id)
        self.assertIsNone(item.reviewed_by_id)
        self.client.force_login(self.recipient)
        self.assertEqual(self.client.get(item.get_absolute_url()).status_code, 404)
        self.other.is_superuser = True
        self.other.save()
        self.client.force_login(self.other)
        self.assertContains(self.client.get(reverse('dashboard')), item.title)
        self.client.post(reverse('item_review', args=[item.pk]), {
            'action': 'approve', 'revision': item.updated_at.isoformat(),
        })
        self.client.logout()
        self.assertContains(self.client.get(item.get_absolute_url()), 'Зимняя парка')
