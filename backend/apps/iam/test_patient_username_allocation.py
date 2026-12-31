from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import close_old_connections

from .models import AccountState, IdentityType, User
from .services import (
    create_patient_user_with_name_based_username,
    normalize_patient_portal_username,
)


def _create_invited_patient(username: str) -> User:
    return User.objects.create_user(
        username=username,
        first_name="Ravi",
        last_name="Kumar",
        identity_type=IdentityType.PATIENT,
        account_state=AccountState.INVITED,
        is_active=False,
    )


def test_patient_username_normalization_uses_name_without_separators():
    assert normalize_patient_portal_username("Ravi", "Kumar") == "ravikumar"
    assert normalize_patient_portal_username("  RÁVI ", "Kumar") == "rávikumar"


@pytest.mark.django_db
def test_patient_username_allocator_adds_numeric_suffix_for_collision():
    User.objects.create_user(
        username="ravikumar",
        first_name="Existing",
        identity_type=IdentityType.PATIENT,
        account_state=AccountState.INVITED,
        is_active=False,
    )

    user = create_patient_user_with_name_based_username(
        first_name="Ravi",
        last_name="Kumar",
        create_user=_create_invited_patient,
    )

    assert user.username == "ravikumar2"
    assert user.account_state == AccountState.INVITED
    assert not user.is_active


@pytest.mark.django_db(transaction=True)
def test_concurrent_patient_username_allocation_retries_unique_constraint():
    first_candidate_barrier = Barrier(2)

    def create_candidate(username: str) -> User:
        if username == "ravikumar":
            first_candidate_barrier.wait(timeout=15)
        return _create_invited_patient(username)

    def allocate() -> str:
        close_old_connections()
        try:
            user = create_patient_user_with_name_based_username(
                first_name="Ravi",
                last_name="Kumar",
                create_user=create_candidate,
            )
            return user.username
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        usernames = list(executor.map(lambda _: allocate(), range(2)))

    assert sorted(usernames) == ["ravikumar", "ravikumar2"]
    assert User.objects.filter(username__in=usernames).count() == 2
