from functools import lru_cache
from hashlib import sha256

from django.conf import settings
from .districts import DISTRICT_AREAS


# Версия меняется вместе с содержимым, даже при повторном запуске на том же порту.
@lru_cache(maxsize=32)
def _fingerprint(path, modified, size):
    return sha256(path.read_bytes()).hexdigest()[:16]


def asset_version(name):
    path = settings.STATICFILES_DIRS[0] / name
    info = path.stat()
    return _fingerprint(path, info.st_mtime_ns, info.st_size)


def interface(request):
    return {
        'unread_count': request.user.notifications.filter(read_at__isnull=True).count() if request.user.is_authenticated else 0,
        'map_script_version': asset_version('js/maps.js'),
        'map_style_version': asset_version('css/map.css'),
        'map_book_version': asset_version('maps/norilsk.json'),
        'map_tile_url': settings.MAP_TILE_URL,
        'map_district_areas': DISTRICT_AREAS,
    }
