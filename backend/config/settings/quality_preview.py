"""Fail-closed settings for the dedicated persistent synthetic Quality preview."""
import os
from pathlib import Path

if os.environ.get("NEXTCARE_QUALITY_PREVIEW") != "isolated":
    raise RuntimeError("Quality preview requires explicit isolated mode")
if os.environ.get("DATABASE_URL") or os.environ.get("TEST_DATABASE_URL"):
    raise RuntimeError("External/test database URLs are forbidden in Quality preview")
from .base import *  # noqa: F403,E402

DATABASES = {"default": {
    "ENGINE": "django.db.backends.postgresql", "NAME": "nextcare_quality_preview",
    "USER": "quality_preview", "HOST": "preview-db", "PORT": "5432",
    "PASSWORD": Path("/run/secrets/db_password").read_text().strip(),
}}
SECRET_KEY = Path("/run/secrets/django_secret").read_text().strip()
DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1", "api-web", "nginx"]
CSRF_TRUSTED_ORIGINS = ["http://127.0.0.1:8088"]
CORS_ALLOWED_ORIGINS = ["http://127.0.0.1:8088"]
SESSION_COOKIE_NAME = "nextcare_quality_preview_sessionid"
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
NEXTCARE_PASSWORD_RECOVERY_EMAIL_ENABLED = False
NEXTCARE_PASSWORD_RECOVERY_SMS_SENDER = ""
SMS_PROVIDER_ENABLED = False
NEXTCARE_ENABLE_DEMO_AUTH_FLOWS = False
NEXTCARE_ENABLE_BREAK_GLASS = False
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
CELERY_BROKER_URL = "memory://"
CELERY_RESULT_BACKEND = "cache+memory://"
CELERY_TASK_ALWAYS_EAGER = False
NEXTCARE_HOSPITAL_CODE = "QLT-PREVIEW"
