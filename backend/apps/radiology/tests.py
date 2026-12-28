from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from apps.radiology import services
from apps.radiology.models import ImagingReportStatus


def test_radiology_numbers_use_shared_financial_year_allocator():
    with patch.object(
        services,
        "allocate_sequence_number",
        return_value=("RAD-27-000042", object(), 42),
    ) as allocate:
        assert services._number("RAD_ORDER", "RAD") == "RAD-27-000042"
    allocate.assert_called_once_with(
        "RAD_ORDER", default_prefix="RAD", default_padding=6
    )


def test_released_radiology_amendment_reopens_approval_lifecycle():
    old_version = SimpleNamespace(status=ImagingReportStatus.RELEASED, save=Mock())
    report = SimpleNamespace(
        pk="report-id",
        status=ImagingReportStatus.RELEASED,
        current_version=1,
        approved_by=object(),
        approved_at=object(),
        released_by=object(),
        released_at=object(),
        order=object(),
        versions=SimpleNamespace(get=Mock(return_value=old_version)),
        save=Mock(),
    )
    manager = SimpleNamespace(get=Mock(return_value=report))
    actor = object()
    draft = {"findings": "Updated", "impression": "Updated"}

    with (
        patch.object(
            services.ImagingReport.objects,
            "select_for_update",
            return_value=manager,
        ) as lock_report,
        patch.object(services.ImagingReportVersion.objects, "create") as create_version,
        patch.object(services, "transition") as transition,
    ):
        services.amend_report.__wrapped__(report, actor, draft)

    lock_report.assert_called_once_with()
    manager.get.assert_called_once_with(pk=report.pk)
    assert report.status == ImagingReportStatus.DRAFT
    assert report.current_version == 2
    assert report.approved_by is None and report.approved_at is None
    assert report.released_by is None and report.released_at is None
    report.save.assert_called_once_with()
    assert old_version.status == ImagingReportStatus.SUPERSEDED
    old_version.save.assert_called_once_with(update_fields=["status"])
    create_version.assert_called_once_with(
        report=report, version=2, authored_by=actor, **draft
    )
    transition.assert_called_once_with(
        report.order, to_status="reported", actor=actor, reason="report_amended"
    )


def test_radiology_completion_and_release_follow_report_approval_lifecycle():
    order = SimpleNamespace(pk="order-id", status="in_progress", save=Mock())
    manager = SimpleNamespace(get=Mock(return_value=order))
    actor = object()
    with (
        patch.object(services.ImagingOrder.objects, "select_for_update", return_value=manager),
        patch.object(services.ImagingOrderEvent.objects, "create") as create_event,
        patch.object(services, "timezone") as clock,
    ):
        clock.now.return_value = object()
        services.transition.__wrapped__(order, to_status="completed", actor=actor)
        assert order.status == "completed"
        services.transition.__wrapped__(order, to_status="reported", actor=actor)
        services.transition.__wrapped__(order, to_status="approved", actor=actor)
        services.transition.__wrapped__(order, to_status="released", actor=actor)
    assert manager.get.call_count == 4
    assert all(call.kwargs == {"pk": order.pk} for call in manager.get.call_args_list)
    assert create_event.call_count == 4


def _grant_rad_permissions(role, pairs):
    from apps.iam.models import Permission, RolePermission, ScopeType

    for resource, action in pairs:
        perm, _ = Permission.objects.get_or_create(
            module_code="FR-RAD", resource_code=resource, action=action
        )
        RolePermission.objects.get_or_create(
            role=role, permission=perm, scope_type=ScopeType.DEPARTMENT
        )


@pytest.mark.django_db
def test_end_to_end_radiology_api_lifecycle_attachments_scheduling_billing_and_emr(tmp_path, settings):
    from datetime import timedelta
    from io import BytesIO

    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.utils import timezone
    from rest_framework.test import APIClient

    from apps.administration.models import (
        Department,
        HospitalProfile,
        ServiceCatalog,
        Specialization,
        Tariff,
    )
    from apps.appointments.models import DoctorProfile
    from apps.billing.models import BillingChargeRequest
    from apps.emr.services import released_radiology_versions
    from apps.iam.models import (
        AccountState,
        IdentityType,
        PermissionAction,
        Role,
        User,
        UserRole,
        Workspace,
        WorkspaceGrant,
    )
    from apps.integration.models import IntegrationOutbox
    from apps.opd.models import Encounter, EncounterStatus
    from apps.patients.models import Patient
    from apps.patients.tests import _attach_session, _seed_iam_patient_fixtures
    from apps.radiology.adapters.pacs import get_pacs_adapter
    from apps.radiology.models import (
        AttachmentStatus,
        ImagingAttachment,
        ImagingReportStatus,
    )

    settings.MEDIA_ROOT = tmp_path
    now = timezone.now()
    fx = _seed_iam_patient_fixtures()
    hospital = fx["hospital"]
    opd_dept = fx["doc_grant"].user_role.department
    rad_dept, _ = Department.objects.get_or_create(
        hospital=hospital, code="RAD", defaults={"name": "Radiology", "is_clinical": True}
    )
    spec, _ = Specialization.objects.get_or_create(code="GEN", defaults={"name": "General"})
    DoctorProfile.objects.get_or_create(
        user=fx["doc_user"],
        defaults={"department": opd_dept, "specialization": spec, "registration_number": "DOC-RAD-01"},
    )

    r03 = Role.objects.get(code="R-03")
    _grant_rad_permissions(
        r03,
        [
            ("procedure", PermissionAction.VIEW),
            ("order", PermissionAction.VIEW),
            ("order", PermissionAction.CREATE),
            ("order", PermissionAction.CANCEL),
            ("report", PermissionAction.VIEW),
        ],
    )
    r09 = Role.objects.get(code="R-09")
    _grant_rad_permissions(
        r09,
        [
            ("procedure", PermissionAction.VIEW),
            ("procedure", PermissionAction.CONFIGURE),
            ("order", PermissionAction.VIEW),
            ("order", PermissionAction.UPDATE),
            ("order", PermissionAction.CANCEL),
            ("report", PermissionAction.VIEW),
            ("report", PermissionAction.CREATE),
            ("report", PermissionAction.UPDATE),
            ("report", PermissionAction.APPROVE),
            ("report", PermissionAction.RELEASE),
        ],
    )

    rad_ws = Workspace.objects.get(slug="radiology")
    rad_user = User.objects.create_user(
        username="rad.specialist",
        password="SyntheticTest!Pass99",
        first_name="Priya",
        last_name="Radiologist",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    rad_ur = UserRole.objects.create(
        user=rad_user,
        role=r09,
        department=rad_dept,
        assigned_by=fx["rec_user"],
        valid_from=now - timedelta(days=1),
        is_active=True,
    )
    rad_grant = WorkspaceGrant.objects.create(
        user_role=rad_ur,
        workspace=rad_ws,
        approved_by=fx["rec_user"],
        valid_from=now - timedelta(days=1),
    )

    doc_client = APIClient()
    _attach_session(doc_client, fx["doc_user"], fx["doc_grant"])
    rad_client = APIClient()
    _attach_session(rad_client, rad_user, rad_grant)

    # PACS remains strictly gated when unconfigured
    assert get_pacs_adapter().register_study(order_id="o1", modality_code="CT").status == "not_configured"

    # 1. Service master: modality, billing-backed procedure, duplicate guard, tariff, PATCH toggle
    svc = ServiceCatalog.objects.create(
        service_code="RAD-CT-BRAIN",
        name="CT Brain Plain",
        service_category="RADIOLOGY",
        department=rad_dept,
    )
    Tariff.objects.create(
        service=svc, payer_category="SELF_PAY", unit_price="2400.00", effective_from=now - timedelta(days=1)
    )
    mod_res = rad_client.post("/api/v1/radiology/modalities/", {"code": "CT", "name": "Computed Tomography"}, format="json")
    assert mod_res.status_code == 201
    mod_id = mod_res.json()["data"]["id"]
    # Duplicate modality rejected cleanly (400, not 500)
    assert rad_client.post("/api/v1/radiology/modalities/", {"code": "ct", "name": "Dup CT"}, format="json").status_code == 400

    proc_res = rad_client.post(
        "/api/v1/radiology/procedures/",
        {
            "modality": mod_id,
            "service": str(svc.id),
            "code": "CT-BRAIN",
            "name": "CT Brain Plain",
            "preparation_instructions": "Remove metallic head accessories.",
            "duration_minutes": 30,
        },
        format="json",
    )
    assert proc_res.status_code == 201
    proc_id = proc_res.json()["data"]["id"]
    assert proc_res.json()["data"]["tariff_options"][0]["unit_price"] == "2400.00"
    assert rad_client.post(
        "/api/v1/radiology/procedures/",
        {"modality": mod_id, "service": str(svc.id), "code": "ct-brain", "name": "Dup"},
        format="json",
    ).status_code == 400
    assert rad_client.patch(f"/api/v1/radiology/procedures/{proc_id}/", {"duration_minutes": 45}, format="json").status_code == 200

    # 2. Clinician orders (OPD) + completed encounter rejection + cross-hospital isolation + idempotency
    patient = Patient.objects.create(
        hospital=hospital, uhid="NC-RAD-0001", first_name="Kiran", last_name="Verma", age_years_estimate=42
    )
    patient2 = Patient.objects.create(
        hospital=hospital, uhid="NC-RAD-0002", first_name="Meera", last_name="Nair", age_years_estimate=29
    )
    enc = Encounter.objects.create(
        encounter_number="ENC-RAD-1", patient=patient, department=opd_dept, status=EncounterStatus.IN_PROGRESS, created_by=fx["doc_user"]
    )
    enc2 = Encounter.objects.create(
        encounter_number="ENC-RAD-2", patient=patient2, department=opd_dept, status=EncounterStatus.IN_PROGRESS, created_by=fx["doc_user"]
    )
    enc_done = Encounter.objects.create(
        encounter_number="ENC-RAD-DONE", patient=patient, department=opd_dept, status=EncounterStatus.COMPLETED, created_by=fx["doc_user"]
    )

    # Unauthorized R-09 cannot place clinician order
    assert rad_client.post(
        "/api/v1/radiology/orders/",
        {"patient_id": str(patient.id), "encounter_id": str(enc.id), "procedure_id": proc_id, "clinical_indication": "Headache", "idempotency_key": "r09-deny"},
        format="json",
    ).status_code == 403

    # Completed encounter blocked
    assert doc_client.post(
        "/api/v1/radiology/orders/",
        {"patient_id": str(patient.id), "encounter_id": str(enc_done.id), "procedure_id": proc_id, "clinical_indication": "Headache", "idempotency_key": "enc-done-deny"},
        format="json",
    ).status_code == 409

    # Cross-hospital isolation check
    other_hosp = HospitalProfile.objects.create(hospital_code="RAD-HOSP-B", hospital_name="Branch B")
    foreign_patient = Patient.objects.create(hospital=other_hosp, uhid="FOR-RAD-1", first_name="Other", age_years_estimate=20)
    assert doc_client.post(
        "/api/v1/radiology/orders/",
        {"patient_id": str(foreign_patient.id), "encounter_id": str(enc.id), "procedure_id": proc_id, "clinical_indication": "Headache", "idempotency_key": "foreign-deny"},
        format="json",
    ).status_code == 404

    order_payload = {
        "patient_id": str(patient.id),
        "encounter_id": str(enc.id),
        "procedure_id": proc_id,
        "priority": "stat",
        "clinical_indication": "Acute severe headache",
        "instructions": "Contrast if needed",
        "idempotency_key": "rad-order-e2e-1",
    }
    ord_res = doc_client.post("/api/v1/radiology/orders/", order_payload, format="json")
    assert ord_res.status_code == 201
    order_id = ord_res.json()["data"]["id"]
    # Replay succeeds & different payload rejects 409
    assert doc_client.post("/api/v1/radiology/orders/", order_payload, format="json").json()["data"]["id"] == order_id
    assert doc_client.post("/api/v1/radiology/orders/", {**order_payload, "clinical_indication": "Different"}, format="json").status_code == 409

    ord2_id = doc_client.post(
        "/api/v1/radiology/orders/",
        {"patient_id": str(patient2.id), "encounter_id": str(enc2.id), "procedure_id": proc_id, "clinical_indication": "Trauma", "idempotency_key": "rad-order-e2e-2"},
        format="json",
    ).json()["data"]["id"]

    # 3. Scheduling, conflict detection, rescheduling, cancellation
    slot1 = (now + timedelta(hours=2)).isoformat()
    slot1_overlap = (now + timedelta(hours=2, minutes=15)).isoformat()
    slot2 = (now + timedelta(hours=4)).isoformat()

    assert rad_client.post(f"/api/v1/radiology/orders/{order_id}/schedule/", {"scheduled_for": slot1}, format="json").status_code == 200
    # Overlapping modality booking for another patient blocked (409)
    assert rad_client.post(f"/api/v1/radiology/orders/{ord2_id}/schedule/", {"scheduled_for": slot1_overlap}, format="json").status_code == 409
    # Rescheduling order 1 to slot2 succeeds, and now ord2 can cancel cleanly
    assert rad_client.post(f"/api/v1/radiology/orders/{order_id}/schedule/", {"scheduled_for": slot2, "reason": "Patient requested afternoon"}, format="json").status_code == 200
    assert doc_client.post(f"/api/v1/radiology/orders/{ord2_id}/cancel/", {"reason": ""}, format="json").status_code == 400
    assert doc_client.post(f"/api/v1/radiology/orders/{ord2_id}/cancel/", {"reason": "Deferred clinically"}, format="json").status_code == 200

    # 4. Preparation & Procedure Lifecycle (skipping in_progress -> complete blocked 409)
    assert rad_client.post(f"/api/v1/radiology/orders/{order_id}/complete/", {}, format="json").status_code == 409
    assert rad_client.post(f"/api/v1/radiology/orders/{order_id}/prepare/", {"status": "complete", "notes": "Metallic items removed"}, format="json").status_code == 200
    assert rad_client.post(f"/api/v1/radiology/orders/{order_id}/start/", {}, format="json").status_code == 200
    assert rad_client.post(f"/api/v1/radiology/orders/{order_id}/complete/", {}, format="json").status_code == 200

    # 5. Attachments: validation, quarantine fail-closed, download once SAFE
    bad_file = SimpleUploadedFile("malware.exe", b"MZ", content_type="application/x-msdownload")
    assert rad_client.post(f"/api/v1/radiology/orders/{order_id}/attachments/", {"file": bad_file}, format="multipart").status_code == 415

    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    good_file = SimpleUploadedFile("ct-slice.png", BytesIO(png_bytes).read(), content_type="image/png")
    att_res = rad_client.post(f"/api/v1/radiology/orders/{order_id}/attachments/", {"file": good_file}, format="multipart")
    assert att_res.status_code == 201
    att_id = att_res.json()["data"]["id"]
    assert att_res.json()["data"]["status"] == AttachmentStatus.QUARANTINED
    # Quarantined download fails closed (409)
    assert rad_client.get(f"/api/v1/radiology/attachments/{att_id}/download/").status_code == 409
    # Mark SAFE via scanner outcome & verify authorized download works
    ImagingAttachment.objects.filter(pk=att_id).update(status=AttachmentStatus.SAFE, scanned_at=timezone.now())
    dl_att = doc_client.get(f"/api/v1/radiology/attachments/{att_id}/download/")
    assert dl_att.status_code == 200 and dl_att.content == png_bytes

    # 6. Reporting, draft edit, approval/release gates, billing, EMR, amendment & PDFs
    rep_res = rad_client.post(
        "/api/v1/radiology/reports/",
        {"order_id": order_id, "technique": "Non-contrast axial CT", "findings": "No acute haemorrhage.", "impression": "Normal brain CT."},
        format="json",
    )
    assert rep_res.status_code == 201
    report_id = rep_res.json()["data"]["id"]

    # Draft edit before approval succeeds; unapproved release fails; R-03 blocked from approve/view/PDF
    assert rad_client.patch(f"/api/v1/radiology/reports/{report_id}/", {"findings": "No acute intracranial haemorrhage or mass effect."}, format="json").status_code == 200
    assert rad_client.post(f"/api/v1/radiology/reports/{report_id}/release/", {}, format="json").status_code == 409
    assert doc_client.post(f"/api/v1/radiology/reports/{report_id}/approve/", {}, format="json").status_code == 403
    assert doc_client.get(f"/api/v1/radiology/reports/{report_id}/").status_code == 404
    assert doc_client.get(f"/api/v1/radiology/reports/{report_id}/pdf/").status_code == 404

    assert rad_client.post(f"/api/v1/radiology/reports/{report_id}/approve/", {}, format="json").status_code == 200
    assert rad_client.post(f"/api/v1/radiology/reports/{report_id}/release/", {}, format="json").status_code == 200

    # Billing outbox emitted once
    assert IntegrationOutbox.objects.filter(aggregate_type="ImagingReport", aggregate_id=report_id).count() == 1
    assert BillingChargeRequest.objects.filter(source_record_id=report_id).count() <= 1

    # R-03 sees released report & PDF, EMR integration returns v1
    assert doc_client.get(f"/api/v1/radiology/reports/?encounter_id={enc.id}").json()["data"][0]["id"] == report_id
    pdf_v1 = doc_client.get(f"/api/v1/radiology/reports/{report_id}/pdf/")
    assert pdf_v1.status_code == 200 and pdf_v1["Content-Type"] == "application/pdf"

    # Amend report -> v1 stays visible as SUPERSEDED in EMR, v2 hidden until re-released, billing not duplicated
    amend_res = rad_client.post(
        f"/api/v1/radiology/reports/{report_id}/amend/",
        {"findings": "Small chronic lacunar infarct.", "impression": "Chronic lacunar infarct.", "amendment_reason": "Secondary neuroradiology review"},
        format="json",
    )
    assert amend_res.status_code == 200
    assert amend_res.json()["data"]["current_version"] == 2
    assert doc_client.get(f"/api/v1/radiology/reports/{report_id}/").json()["data"]["current_version_detail"]["version"] == 1
    assert [v.status for v in released_radiology_versions(patient=patient, encounter_ids=[enc.id])] == [ImagingReportStatus.SUPERSEDED]

    assert rad_client.post(f"/api/v1/radiology/reports/{report_id}/approve/", {}, format="json").status_code == 200
    assert rad_client.post(f"/api/v1/radiology/reports/{report_id}/release/", {}, format="json").status_code == 200
    # Re-release does NOT create a duplicate billing outbox entry
    assert IntegrationOutbox.objects.filter(aggregate_type="ImagingReport", aggregate_id=report_id).count() == 1
    # Both v1 and v2 PDFs accessible to authorized clinician; bad ?version rejected 400
    assert doc_client.get(f"/api/v1/radiology/reports/{report_id}/pdf/?version=1").status_code == 200
    assert doc_client.get(f"/api/v1/radiology/reports/{report_id}/pdf/?version=2").status_code == 200
    assert doc_client.get(f"/api/v1/radiology/reports/{report_id}/pdf/?version=abc").status_code == 400

    # History preserves all transitions
    hist = doc_client.get(f"/api/v1/radiology/orders/{order_id}/history/")
    assert hist.status_code == 200 and len(hist.json()["data"]) >= 7

    with pytest.raises(RuntimeError):
        settings.RADIOLOGY_PACS_ADAPTER = "orthanc"
        get_pacs_adapter()


@pytest.mark.django_db
def test_radiologist_department_scoped_orders_isolation_and_restricted_actions():
    from datetime import timedelta

    from django.utils import timezone
    from rest_framework.test import APIClient

    from apps.administration.models import Department, HospitalProfile, ServiceCatalog
    from apps.appointments.tests import _attach_session, seed_appointment_fixtures
    from apps.iam.models import (
        AccountState,
        IdentityType,
        PermissionAction,
        Role,
        User,
        UserRole,
        Workspace,
        WorkspaceGrant,
    )
    from apps.opd.models import Encounter, EncounterStatus
    from apps.patients.models import Patient
    from apps.radiology.models import ImagingModality, ImagingOrder, ImagingProcedure

    fixtures = seed_appointment_fixtures()
    now = timezone.now()
    hospital = fixtures["hospital"]

    rad_dept, _ = Department.objects.get_or_create(
        hospital=hospital,
        code="RAD",
        defaults={"name": "Radiology", "is_clinical": True},
    )
    other_rad_dept, _ = Department.objects.get_or_create(
        hospital=hospital,
        code="RAD-2",
        defaults={"name": "Nuclear Medicine", "is_clinical": True},
    )
    other_hospital = HospitalProfile.objects.create(
        hospital_code="OTH",
        hospital_name="Other Synthetic Hospital",
        currency_code="INR",
        is_active=True,
    )
    other_hosp_dept = Department.objects.create(
        hospital=other_hospital,
        code="RAD-OTH",
        name="Other Hospital Radiology",
        is_clinical=True,
    )

    rad_ws, _ = Workspace.objects.get_or_create(
        slug="radiology",
        defaults={"portal_index": 11, "name": "Radiology", "requires_grant": True},
    )
    r09, _ = Role.objects.get_or_create(code="R-09", defaults={"name": "Radiologist"})
    r03 = Role.objects.get(code="R-03")
    _grant_rad_permissions(
        r09,
        [
            ("procedure", PermissionAction.VIEW),
            ("order", PermissionAction.VIEW),
            ("order", PermissionAction.UPDATE),
            ("report", PermissionAction.VIEW),
            ("report", PermissionAction.CREATE),
            ("report", PermissionAction.APPROVE),
        ],
    )
    _grant_rad_permissions(
        r03,
        [("order", PermissionAction.VIEW), ("procedure", PermissionAction.VIEW)],
    )

    rad_user = User.objects.create_user(
        username="rad.tester.unit",
        password="SyntheticTest!Pass99",
        first_name="Rad",
        last_name="Tester",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    rad_user_role = UserRole.objects.create(
        user=rad_user,
        role=r09,
        department=rad_dept,
        assigned_by=fixtures["rec_user"],
        valid_from=now - timedelta(days=1),
        is_active=True,
    )
    rad_grant = WorkspaceGrant.objects.create(
        user_role=rad_user_role,
        workspace=rad_ws,
        approved_by=fixtures["rec_user"],
        valid_from=now - timedelta(days=1),
    )

    encounter = Encounter.objects.create(
        encounter_number="ENC-RAD-001",
        patient=fixtures["patient_1"],
        doctor=fixtures["doc_profile_1"],
        department=fixtures["opd_dept"],
        created_by=fixtures["doc_user_1"],
        status=EncounterStatus.IN_PROGRESS,
    )
    rad_service = ServiceCatalog.objects.create(
        service_code="RAD-XR-01",
        name="Chest X-Ray",
        service_category="RADIOLOGY",
        department=rad_dept,
    )
    modality = ImagingModality.objects.create(
        hospital=hospital,
        code="XR",
        name="X-Ray",
        created_by=rad_user,
    )
    procedure = ImagingProcedure.objects.create(
        hospital=hospital,
        modality=modality,
        service=rad_service,
        code="XR-CHEST",
        name="Chest PA",
        created_by=rad_user,
    )
    own_order = ImagingOrder.objects.create(
        hospital=hospital,
        order_number="RAD-27-000001",
        patient=fixtures["patient_1"],
        encounter=encounter,
        procedure=procedure,
        ordered_by=fixtures["doc_user_1"],
        ordering_department=fixtures["opd_dept"],
        radiology_department=rad_dept,
        clinical_indication="Cough",
        idempotency_key="rad-own-1",
        created_by=fixtures["doc_user_1"],
    )
    other_dept_order = ImagingOrder.objects.create(
        hospital=hospital,
        order_number="RAD-27-000002",
        patient=fixtures["patient_1"],
        encounter=encounter,
        procedure=procedure,
        ordered_by=fixtures["doc_user_1"],
        ordering_department=fixtures["opd_dept"],
        radiology_department=other_rad_dept,
        clinical_indication="Follow-up",
        idempotency_key="rad-other-dept-1",
        created_by=fixtures["doc_user_1"],
    )

    other_patient = Patient.objects.create(
        hospital=other_hospital,
        uhid="OTH-RAD-0001",
        first_name="Other",
        last_name="Patient",
        age_years_estimate=40,
    )
    other_hosp_service = ServiceCatalog.objects.create(
        service_code="RAD-XR-OTH",
        name="Other Chest X-Ray",
        service_category="RADIOLOGY",
        department=other_hosp_dept,
    )
    other_hosp_modality = ImagingModality.objects.create(
        hospital=other_hospital,
        code="XR",
        name="X-Ray",
        created_by=rad_user,
    )
    other_hosp_proc = ImagingProcedure.objects.create(
        hospital=other_hospital,
        modality=other_hosp_modality,
        service=other_hosp_service,
        code="XR-CHEST",
        name="Chest PA",
        created_by=rad_user,
    )
    other_hosp_order = ImagingOrder.objects.create(
        hospital=other_hospital,
        order_number="RAD-27-000003",
        patient=other_patient,
        encounter=encounter,
        procedure=other_hosp_proc,
        ordered_by=fixtures["doc_user_1"],
        ordering_department=fixtures["opd_dept"],
        radiology_department=other_hosp_dept,
        clinical_indication="Foreign hospital",
        idempotency_key="rad-other-hosp-1",
        created_by=fixtures["doc_user_1"],
    )

    rad_client = APIClient()
    _attach_session(rad_client, rad_user, rad_grant)

    for allowed_get in (
        "/api/v1/radiology/orders/",
        f"/api/v1/radiology/orders/{own_order.id}/",
        f"/api/v1/radiology/orders/{own_order.id}/history/",
        "/api/v1/radiology/modalities/",
        "/api/v1/radiology/procedures/",
        "/api/v1/radiology/reports/",
    ):
        resp = rad_client.get(allowed_get)
        assert resp.status_code == 200, f"Expected 200 on {allowed_get}, got {resp.status_code}: {resp.data}"

    listed_ids = {row["id"] for row in rad_client.get("/api/v1/radiology/orders/").data["data"]}
    assert str(own_order.id) in listed_ids
    assert str(other_dept_order.id) not in listed_ids
    assert str(other_hosp_order.id) not in listed_ids

    assert rad_client.get(f"/api/v1/radiology/orders/{other_dept_order.id}/").status_code == 404
    assert rad_client.get(f"/api/v1/radiology/orders/{other_hosp_order.id}/").status_code == 404

    # Doctor-only POST on /orders/ stays forbidden for R-09 in radiology workspace
    assert rad_client.post("/api/v1/radiology/orders/", {}, format="json").status_code == 403

    # Department-less R-09 role fails closed under ScopeType.DEPARTMENT
    deptless_ur = UserRole.objects.create(
        user=rad_user,
        role=r09,
        department=None,
        assigned_by=fixtures["rec_user"],
        valid_from=now - timedelta(days=1),
        is_active=True,
    )
    deptless_grant = WorkspaceGrant.objects.create(
        user_role=deptless_ur,
        workspace=rad_ws,
        approved_by=fixtures["rec_user"],
        valid_from=now - timedelta(days=1),
    )
    deptless_client = APIClient()
    _attach_session(deptless_client, rad_user, deptless_grant)
    assert deptless_client.get("/api/v1/radiology/orders/").status_code == 403

    # Doctor cannot perform radiology-only actions, and billing role cannot read radiology orders
    doc_client = APIClient()
    _attach_session(doc_client, fixtures["doc_user_1"], fixtures["doc1_grant"])
    assert doc_client.get("/api/v1/radiology/orders/").status_code == 200
    assert doc_client.post(f"/api/v1/radiology/orders/{own_order.id}/schedule/", {}, format="json").status_code == 403
    assert doc_client.post("/api/v1/radiology/reports/", {}, format="json").status_code == 403

    bil_client = APIClient()
    _attach_session(bil_client, fixtures["bil_user"], fixtures["bil_grant"])
    assert bil_client.get("/api/v1/radiology/orders/").status_code == 403
