from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from django.test import SimpleTestCase

from .permissions import record_permission_department


class RecordPermissionDepartmentTests(SimpleTestCase):
    def test_invalid_or_unauthenticated_target_has_no_scope(self):
        model = Mock()
        request = SimpleNamespace(user=SimpleNamespace(is_authenticated=True), auth=SimpleNamespace(active_grant_id=uuid4()))
        with patch("apps.iam.permissions.active_grants_for_user") as grants:
            self.assertIsNone(record_permission_department(request, model, "invalid"))
            request.auth = None
            self.assertIsNone(record_permission_department(request, model, uuid4()))
            grants.assert_not_called()
        model.objects.filter.assert_not_called()

    def test_target_lookup_is_limited_to_active_grants_hospital(self):
        hospital_id, department_id, target_id, grant_id = (uuid4() for _ in range(4))
        request = SimpleNamespace(user=SimpleNamespace(is_authenticated=True), auth=SimpleNamespace(active_grant_id=grant_id))
        grant = SimpleNamespace(user_role=SimpleNamespace(department=SimpleNamespace(hospital_id=hospital_id)))
        model = Mock()
        model.objects.filter.return_value.values_list.return_value.first.return_value = department_id
        with patch("apps.iam.permissions.active_grants_for_user") as grants:
            grants.return_value.filter.return_value.select_related.return_value.first.return_value = grant
            self.assertEqual(record_permission_department(request, model, target_id), department_id)
            grants.return_value.filter.assert_called_once_with(id=grant_id)
        model.objects.filter.assert_called_once_with(id=target_id, department__hospital_id=hospital_id)

    def test_revoked_or_missing_grant_cannot_resolve_target(self):
        request = SimpleNamespace(user=SimpleNamespace(is_authenticated=True), auth=SimpleNamespace(active_grant_id=uuid4()))
        model = Mock()
        with patch("apps.iam.permissions.active_grants_for_user") as grants:
            grants.return_value.filter.return_value.select_related.return_value.first.return_value = None
            self.assertIsNone(record_permission_department(request, model, uuid4()))
        model.objects.filter.assert_not_called()
