from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from rest_framework.exceptions import PermissionDenied

from .services import (
    assert_store_operator_access,
    resolve_inventory_hospital,
    scope_store_queryset_for_actor,
)


def actor(role="R-01", hospital_id="hospital-a"):
    return SimpleNamespace(role_code=role, hospital=SimpleNamespace(id=hospital_id), user=SimpleNamespace(id="user"))


def test_no_hospital_fallback():
    assert resolve_inventory_hospital(grant=SimpleNamespace(user_role=SimpleNamespace(department=None))) is None
    with pytest.raises(PermissionDenied):
        resolve_inventory_hospital(grant=SimpleNamespace(user_role=SimpleNamespace(department=None)), required=True)


@pytest.mark.parametrize("hospital_id", [None, "hospital-b"])
def test_store_access_rejects_null_and_other_hospital(hospital_id):
    with pytest.raises(PermissionDenied):
        assert_store_operator_access(actor=actor(), store=SimpleNamespace(hospital_id=hospital_id))


def test_scoping_rejects_missing_hospital():
    context = actor()
    context.hospital = None
    with pytest.raises(PermissionDenied):
        scope_store_queryset_for_actor(Mock(), actor=context)


def test_hospital_read_does_not_bypass_operator_assignment(monkeypatch):
    from . import services
    assignments = Mock()
    assignments.filter.return_value.values_list.return_value = []
    monkeypatch.setattr(services.StoreUserAssignment, "objects", assignments)
    monkeypatch.setattr(services, "record_audit_event", Mock())
    with pytest.raises(PermissionDenied, match="no active inventory store assignments"):
        scope_store_queryset_for_actor(Mock(), actor=actor("R-13"), allow_hospital_read=True)


def test_hospital_wide_oversight_cannot_transact():
    with pytest.raises(PermissionDenied):
        assert_store_operator_access(actor=actor("R-15"), store=SimpleNamespace(hospital_id="hospital-a"), require_transact=True)
