import asyncio
import contextlib

import pytest
from asgiref.sync import sync_to_async
from django.db import connections

from apps.iam.pytest_fixtures import iam_admin_client as iam_admin_client
from apps.iam.pytest_fixtures import iam_fixture as iam_fixture


@pytest.fixture(scope="session", autouse=True)
def _close_async_executor_db_connections(django_db_setup):
    """Close ORM connections on asgiref's thread-sensitive executor before DB teardown."""
    yield
    connections.close_all()
    with contextlib.suppress(RuntimeError):
        asyncio.run(sync_to_async(connections.close_all, thread_sensitive=True)())
