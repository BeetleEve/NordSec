"""Local container demo only. The regular production settings stay unchanged."""
from .settings import *  # noqa: F403

if DEBUG or NORDSEC_DEMO:  # noqa: F405
    raise ImproperlyConfigured("Container stand requires DEBUG=0 and NORDSEC_DEMO=0.")  # noqa: F405

# The host publishes HTTP on loopback. Do not use this module with public ingress.
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
CSRF_TRUSTED_ORIGINS = []
SECURE_SSL_REDIRECT = SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = False
SECURE_HSTS_SECONDS = 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
ROOT_URLCONF = "config.stand_urls"
DATABASES["default"]["OPTIONS"]["connect_timeout"] = 3  # noqa: F405
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True  # noqa: F405

# Keep local test messages (including password resets) out of container logs.
EMAIL_BACKEND = "django.core.mail.backends.filebased.EmailBackend"
EMAIL_FILE_PATH = str(BASE_DIR / ".runtime" / "mail")
