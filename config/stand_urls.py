"""HTTP probes for the container profile only."""
from django.db import DatabaseError, connection
from django.http import HttpResponse
from django.urls import path
from .urls import urlpatterns as app_urls, handler403, handler404, handler500


def live(request):
    return HttpResponse("ok", content_type="text/plain")


def ready(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT reserved_until FROM items LIMIT 0")
            cursor.execute("SELECT 1 FROM pg_proc WHERE proname = 'expire_listings' AND prokind = 'p' AND pronamespace = 'public'::regnamespace")
            if not cursor.fetchone():
                return HttpResponse(status=503)
    except DatabaseError:
        connection.close()
        return HttpResponse(status=503)
    return live(request)


urlpatterns = [
    path("health/live/", live),
    path("health/ready/", ready),
    *app_urls,
]
