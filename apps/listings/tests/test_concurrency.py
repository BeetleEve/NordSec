from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.core.exceptions import ValidationError
from django.db import connection, close_old_connections
from django.test import Client, TransactionTestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.listings.models import Category, HelpRequest, Item
from apps.listings import services


class ConcurrentBookingTests(TransactionTestCase):
    def setUp(self):
        self.donor = User.objects.create_user('donor-concurrent')
        self.reader = User.objects.create_user('reader')
        self.category, _ = Category.objects.get_or_create(slug='clothes', defaults={'name': 'Одежда'})

    def new_item(self, title):
        return Item.objects.create(
            donor=self.donor, registered_by=self.donor, donor_name='Тест', contact_phone='+79000000000',
            title=title, category=self.category, district='central', pickup_address='Тест', status='available',
        )

    def race(self, pairs):
        barrier = Barrier(2)

        def worker(pair):
            user, item = pair
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                services.book_item(user, item.pk)
                return 'reserved'
            except ValidationError:
                return 'unavailable'
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(worker, pairs))
        self.assertCountEqual(outcomes, ['reserved', 'unavailable'])

    def test_two_members_racing_for_one_item(self):
        item = self.new_item('Куртка')
        other = User.objects.create_user('other')
        self.race([(self.reader, item), (other, item)])
        item.refresh_from_db()
        self.assertIn(item.reserved_by, [self.reader, other])

    def test_one_member_racing_for_two_items(self):
        self.race([(self.reader, self.new_item('Куртка')), (self.reader, self.new_item('Пальто'))])
        self.assertEqual(Item.objects.filter(reserved_by=self.reader).count(), 1)

    def test_only_one_volunteer_can_take_a_request(self):
        item = self.new_item('Шкаф')
        job = HelpRequest.objects.create(item=item, requester=self.donor, phone='+79001113355', kind='lift')
        barrier = Barrier(2)
        volunteers = [User.objects.create_user(f'helper-{i}', role='volunteer') for i in range(2)]

        def claim(user):
            close_old_connections()
            try:
                client = Client()
                client.force_login(user)
                barrier.wait(timeout=10)
                client.post(reverse('change_help', args=[job.pk]), {'action': 'take'})
                return job.phone in client.get(reverse('dashboard')).content.decode()
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(claim, volunteers))
        self.assertCountEqual(outcomes, [True, False])
        job.refresh_from_db()
        self.assertEqual(job.volunteer, volunteers[outcomes.index(True)])
