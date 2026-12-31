import os
from urllib.parse import urlparse

from .base import *  # noqa: F403

if os.environ.get("NEXTCARE_TEST_MODE") != "isolated":
    raise RuntimeError("Test settings require NEXTCARE_TEST_MODE=isolated")
test_database_url = os.environ.get("TEST_DATABASE_URL")
if not test_database_url:
    raise RuntimeError("TEST_DATABASE_URL is required; refusing shared or local database fallback")
parsed = urlparse(test_database_url)
if parsed.hostname in {"ep-aged-glitter-bimsnodm-pooler.c-5.ap-southeast-1.aws.neon.tech", "localhost", "127.0.0.1"} and parsed.hostname != "postgres-test":
    raise RuntimeError("TEST_DATABASE_URL must target the dedicated postgres-test service")
if parsed.hostname != "postgres-test" or (parsed.path or "").lstrip("/") != "nextcare_test":
    raise RuntimeError("TEST_DATABASE_URL target is not the approved isolated test database")
test_db_hostaddr = os.environ.get("NEXTCARE_TEST_DB_HOSTADDR", "").strip()
if test_db_hostaddr and test_db_hostaddr not in {"127.0.0.1", "::1"}:
    raise RuntimeError("NEXTCARE_TEST_DB_HOSTADDR may only select an explicit loopback address")
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "nextcare_test",
        "USER": "nextcare_test_runner",
        "PASSWORD": parsed.password or "",
        "HOST": "postgres-test",
        "PORT": parsed.port or "5432",
        "TEST": {"NAME": "nextcare_test_run"},
        "OPTIONS": {"hostaddr": test_db_hostaddr} if test_db_hostaddr else {},
    }
}

DEBUG = False
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
]
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels.layers.InMemoryChannelLayer",
    }
}
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_TASK_STORE_EAGER_RESULT = False
CELERY_RESULT_BACKEND = "cache+memory://"

# Never require every developer to contend for the same PostgreSQL test
# database.  CI/local runners can select a dedicated, disposable database via
# NEXTCARE_TEST_DB_NAME; production settings are not affected.
if os.getenv("NEXTCARE_TEST_DB_NAME"):
    DATABASES["default"]["TEST"] = {"NAME": os.environ["NEXTCARE_TEST_DB_NAME"]}  # noqa: F405

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

NEXTCARE_LOGIN_SOURCE_LIMIT = 10000
NEXTCARE_RECOVERY_SOURCE_LIMIT = 10000
NEXTCARE_RECOVERY_VERIFY_SOURCE_LIMIT = 10000
