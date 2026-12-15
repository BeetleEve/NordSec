from io import StringIO
from django.core.management import call_command, CommandError
from django.urls import reverse
from apps.accounts.models import User
from apps.listings import services
from apps.listings.forms import ItemForm
from apps.listings.models import Item
from .base import AidCase


class NormalizedWorkflowTests(AidCase):
    def test_identical_contacts_are_shared_but_edit_does_not_change_other_records(self):
        first = self.make_item()
        second = self.make_item()
        self.assertEqual(first.contact_id, second.contact_id)
        first.contact_phone = '+79005555555'
        first.save()
        second.refresh_from_db()
        self.assertNotEqual(first.contact_id, second.contact_id)
        self.assertEqual(second.contact_phone, '+7 900 000-00-01')

    def test_manual_checks_apply_to_moderator_and_member(self):
        data = dict(title='Книга', category=self.category.pk, description='Книга в хорошем состоянии', condition='good', district='central', pickup_address='Адрес', donor_name='Автор', contact_phone='+79001234567')
        for actor, expected in [(self.coordinator, Item.Status.REVIEW), (self.donor, Item.Status.REVIEW)]:
            form = ItemForm(data)
            self.assertTrue(form.is_valid(), form.errors)
            obj = services.submit_item(actor, form)
            self.assertEqual(obj.status, expected)
            self.assertIsNone(obj.reviewed_by_id)

    def test_workspace_search_uses_normalized_contact(self):
        self.make_item(status='review')
        self.client.force_login(self.coordinator)
        response = self.client.get(reverse('workspace'), {'q': 'Жертвователь'})
        self.assertEqual(response.context['page_obj'].paginator.count, 1)

    def test_console_account_hashes_password_and_refuses_overwriting(self):
        output = StringIO()
        call_command('create_account', 'new-moderator', 'Strong-password-2026!', 'moderator', stdout=output)
        user = User.objects.get(username='new-moderator')
        self.assertTrue(user.is_moderator)
        self.assertTrue(user.check_password('Strong-password-2026!'))
        self.assertNotEqual(user.password, 'Strong-password-2026!')
        self.assertNotIn('Strong-password-2026!', output.getvalue())
        with self.assertRaises(CommandError):
            call_command('create_account', 'new-moderator', 'Other-password-2026!', 'member', stdout=output)
        user.refresh_from_db()
        self.assertTrue(user.is_moderator)
