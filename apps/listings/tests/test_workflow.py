from django.core.exceptions import PermissionDenied, ValidationError
from apps.listings import services
from .base import AidCase


class ModerationTests(AidCase):
    def test_declined_proposal_can_be_corrected_but_not_published_by_donor(self):
        item=self.make_item(status='review')
        services.review_item(self.coordinator,item.pk,'reject','Нужно уточнить состояние')
        item.refresh_from_db()
        self.assertEqual(item.status,'rejected')
        self.assertIsNone(item.accepted_at)

    def test_review_requires_coordinator_and_reason_for_rejection(self):
        item=self.make_item(status='review')
        with self.assertRaises(PermissionDenied):
            services.review_item(self.donor,item.pk,'approve')
        with self.assertRaises(ValidationError):
            services.review_item(self.coordinator,item.pk,'reject')

    def test_accepted_at_records_approval_and_survives_withdrawal(self):
        item=self.make_item(status='review')
        services.review_item(self.coordinator,item.pk,'approve')
        services.withdraw_item(self.donor,item.pk,'Изменились условия')
        item.refresh_from_db()
        self.assertIsNotNone(item.accepted_at)
        self.assertEqual(item.status,'withdrawn')
