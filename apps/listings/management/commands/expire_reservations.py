"""python manage.py expire_reservations [--loop]"""
import time
from datetime import timedelta
from django.core.management.base import BaseCommand
from django.db import close_old_connections, connection
from django.utils import timezone
from apps.listings.models import LoginAttempt


class Command(BaseCommand):
    help = 'Завершить истёкшие брони и убрать старые отметки с карты.'

    def add_arguments(self, parser):
        parser.add_argument('--loop', action='store_true')

    def handle(self, *args, **options):
        while True:
            if options['loop']:
                close_old_connections()
            with connection.cursor() as cursor:
                cursor.execute('CALL public.expire_listings(0)')
                released, = cursor.fetchone()
            LoginAttempt.objects.filter(created_at__lt=timezone.now()-timedelta(days=1)).delete()
            if released or not options['loop']:
                self.stdout.write(f'Освобождено резервов: {released}')
            if not options['loop']:
                return
            time.sleep(60)
