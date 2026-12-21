from .base import *  # noqa: F403

import os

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
