from django.apps import AppConfig


class ListingsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.listings'
    label = 'aid'  # Сохраняем историю миграций и права в существующей базе.
    verbose_name = 'Объявления'
