from types import SimpleNamespace

import pytest
from rest_framework.exceptions import ValidationError

from apps.administration.models import Department, DepartmentSpecialization, ServiceCatalog, Specialization
from apps.administration.services import update_department, update_specialization
from apps.iam.test_security_integration import iam_fixture


@pytest.mark.db
def test_active_catalog_prevents_department_deactivation(iam_fixture):
    dept = Department.objects.create(hospital=iam_fixture["dept_opd"].hospital, code="SYNTH-EMPTY", name="Synthetic department")
    request = SimpleNamespace(user=iam_fixture["admin_user"], active_grant=iam_fixture["grant_admin"], META={})
    service = ServiceCatalog.objects.create(service_code="SYNTH-MASTER", name="Synthetic service")
    service.departments.add(dept)
    with pytest.raises(ValidationError):
        update_department(request=request, dept=dept, validated_data={"is_active": False})
    dept.refresh_from_db()
    assert dept.is_active
    service.is_active = False
    service.save(update_fields=["is_active"])
    assert not update_department(request=request, dept=dept, validated_data={"is_active": False}).is_active


@pytest.mark.db
def test_linked_specialization_cannot_be_deactivated(iam_fixture):
    request = SimpleNamespace(user=iam_fixture["admin_user"], active_grant=iam_fixture["grant_admin"], META={})
    spec = Specialization.objects.create(code="SYNTH-MASTER", name="Synthetic specialization")
    link = DepartmentSpecialization.objects.create(department=iam_fixture["dept_opd"], specialization=spec)
    with pytest.raises(ValidationError):
        update_specialization(request=request, specialization_id=spec.id, validated_data={"is_active": False})
    link.delete()
    assert not update_specialization(request=request, specialization_id=spec.id, validated_data={"is_active": False}).is_active


@pytest.mark.db
def test_booking_rechecks_department_and_closures(iam_fixture):
    from django.utils import timezone
    from apps.administration.closure_models import OperationalClosure
    from apps.appointments.services import _assert_department_open_for_date
    from apps.common.exceptions import NextCareApiError

    dept = Department.objects.create(hospital=iam_fixture["dept_opd"].hospital, code="SYNTH-BOOK", name="Synthetic booking")
    stale = Department.objects.get(id=dept.id)
    day = timezone.localdate()
    _assert_department_open_for_date(department=stale, ist_date=day)
    OperationalClosure.objects.create(hospital=dept.hospital, department=dept, date=day,
        reason="Synthetic closure", updated_by=iam_fixture["admin_user"])
    with pytest.raises(NextCareApiError) as error:
        _assert_department_open_for_date(department=stale, ist_date=day)
    assert error.value.code == "DEPARTMENT_CLOSED"
    OperationalClosure.objects.filter(department=dept).update(active=False)
    Department.objects.filter(id=dept.id).update(is_active=False)
    with pytest.raises(NextCareApiError) as error:
        _assert_department_open_for_date(department=stale, ist_date=day)
    assert error.value.code == "VALIDATION_ERROR"
