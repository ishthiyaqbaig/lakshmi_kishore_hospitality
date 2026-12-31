import pytest
from types import SimpleNamespace
from rest_framework.exceptions import ValidationError

from apps.administration.models import Department, HospitalProfile, ServiceCatalog
from apps.administration.services import update_service
from apps.iam.test_security_integration import iam_fixture


@pytest.mark.db
def test_service_update_rejects_foreign_department_and_preserves_links(iam_fixture):
    grant = iam_fixture["grant_admin"]
    grant.user_role.department = iam_fixture["dept_rec"]
    grant.user_role.save(update_fields=["department"])
    other = HospitalProfile.objects.create(hospital_code="SVC-FOREIGN", hospital_name="Synthetic")
    foreign = Department.objects.create(hospital=other, code="SVC-FOREIGN", name="Synthetic")
    local = iam_fixture["dept_rec"]
    service = ServiceCatalog.objects.create(service_code="SVC-LOCAL", name="Synthetic", department=local)
    service.departments.add(local)
    request = SimpleNamespace(user=iam_fixture["admin_user"], active_grant=grant, META={})
    for fields in ({"department_id": foreign.id}, {"department_ids": [foreign.id]}):
        with pytest.raises(ValidationError):
            update_service(request=request, svc=service, validated_data=fields)
        service.refresh_from_db()
        assert service.department_id == local.id
        assert list(service.departments.values_list("id", flat=True)) == [local.id]
