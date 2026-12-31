from datetime import timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image
from rest_framework.exceptions import ValidationError

from apps.administration.models import HospitalProfile
from apps.administration.presentation import resolve_presentation, save_version, validate_text
from apps.administration.presentation_models import DocumentPresentationVersion
from apps.administration.closure_models import OperationalClosure
from apps.appointments.services import _resolve_schedule_and_slot_window
from apps.common.pdf import build_hospital_pdf_document
from apps.iam.models import Permission, RolePermission, PermissionAction, ScopeType
from apps.iam.test_security_integration import iam_fixture, iam_admin_client


def grant_permission(fixture, module, resource, action):
    permission, _ = Permission.objects.get_or_create(module_code=module, resource_code=resource, action=action)
    RolePermission.objects.get_or_create(role=fixture["role_iam_admin"], permission=permission, scope_type=ScopeType.HOSPITAL)


def values(**overrides):
    return {"kind": "branding", "language": "en", "enabled": True, "display_name": "Synthetic Hospital",
            "primary_color": "#102D43", "accent_color": "#087F80", "contact_line": "Synthetic contact",
            "header": "", "footer": "", "reason": "Synthetic test", "remove_logo": False, **overrides}


@pytest.mark.db
def test_presentation_versions_safe_render_and_hospital_isolation(iam_fixture):
    hospital = iam_fixture["dept_rec"].hospital
    req = SimpleNamespace(user=iam_fixture["admin_user"], active_grant=iam_fixture["grant_admin"], META={})
    buffer = BytesIO()
    Image.new("RGB", (4, 4), "white").save(buffer, format="PNG")
    logo = SimpleUploadedFile("logo.png", buffer.getvalue(), content_type="image/png")
    brand = save_version(req, hospital, values(logo=logo))
    template = save_version(req, hospital, values(kind="prescription", header="{hospital_name} / {document_number}", footer="{document_title}"))
    at = timezone.now()
    save_version(req, hospital, values(kind="prescription", enabled=False))
    old = resolve_presentation(hospital, "prescription", at=at, title="Prescription", number="TEST-1")
    assert old["header"] == "Synthetic Hospital / TEST-1"
    assert old["footer"] == "Prescription" and old["logo_png"]
    assert "document_title" not in resolve_presentation(hospital, "prescription")
    assert resolve_presentation(hospital, "prescription")["header"] == ""
    other = HospitalProfile.objects.create(hospital_code="SYNTH-OTHER", hospital_name="Synthetic other")
    assert resolve_presentation(other, "prescription") == {}
    assert brand.version == template.version == 1
    with pytest.raises(ValidationError):
        save_version(req, hospital, values(kind="invoice", header="{hospital_name.__class__}"))
    with pytest.raises(ValidationError):
        save_version(req, hospital, values(primary_color="red"))
    with pytest.raises(ValidationError):
        save_version(req, hospital, values(logo=SimpleUploadedFile("bad.png", b"not an image")))
    pdf = build_hospital_pdf_document(hospital_name="Synthetic", hospital_lines=[], document_title="Test",
        document_number="T1", metadata_rows=[], table_headers=["Example"], table_rows=[["Test"]],
        col_widths_mm=[160], summary_rows=[], presentation=old)
    assert pdf.startswith(b"%PDF")


@pytest.mark.db
def test_presentation_api_requires_configuration_permission_and_preview_validates(iam_fixture, iam_admin_client):
    path = "/api/v1/admin/presentation/"
    assert iam_admin_client.post(path, values(), format="json").status_code == 403
    for action in (PermissionAction.VIEW, PermissionAction.CONFIGURE):
        grant_permission(iam_fixture, "FR-ADM", "master_data", action)
    assert iam_admin_client.post(path, values(), format="json").status_code == 201
    assert iam_admin_client.get(path).status_code == 200
    assert iam_admin_client.post(path + "preview/", values(primary_color="invalid"), format="json").status_code == 400
    response = iam_admin_client.post(path + "preview/", values(), format="json")
    assert response.status_code == 200 and response.content.startswith(b"%PDF")


@pytest.mark.db
def test_operational_closure_blocks_booking_and_is_scoped(iam_fixture, iam_admin_client):
    for action in (PermissionAction.VIEW, PermissionAction.CONFIGURE):
        grant_permission(iam_fixture, "FR-ADM", "master_data", action)
    dept = iam_fixture["dept_rec"]
    day = timezone.now().date() + timedelta(days=30)
    payload = {"department": str(dept.id), "date": day.isoformat(), "reason": "Synthetic closure", "active": True}
    response = iam_admin_client.post("/api/v1/admin/closures/", payload, format="json")
    assert response.status_code == 201
    from apps.common.exceptions import NextCareApiError
    from datetime import datetime, time
    from zoneinfo import ZoneInfo
    start = datetime.combine(day, time(10), tzinfo=ZoneInfo("Asia/Kolkata"))
    with pytest.raises(NextCareApiError) as exc:
        _resolve_schedule_and_slot_window(doctor=None, department=dept, start_at=start, end_at=None, booking_source="counter")
    assert exc.value.code == "DEPARTMENT_CLOSED"
    assert iam_admin_client.post("/api/v1/admin/closures/", payload, format="json").status_code == 400
    grant = iam_fixture["grant_admin"]
    grant.user_role.department = dept
    grant.user_role.save(update_fields=["department"])
    other = HospitalProfile.objects.create(hospital_code="SYNTH-OTHER", hospital_name="Synthetic other")
    OperationalClosure.objects.create(hospital=other, date=day, reason="Other", updated_by=iam_fixture["admin_user"])
    assert len(iam_admin_client.get("/api/v1/admin/closures/").json()["data"]) == 1
