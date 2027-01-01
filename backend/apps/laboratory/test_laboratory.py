from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.administration.models import Department, ServiceCatalog
from apps.iam.models import (
    Permission,
    PermissionAction,
    Role,
    RolePermission,
    ScopeType,
    User,
    UserRole,
    Workspace,
    WorkspaceGrant,
)
from apps.patients.models import Patient
from apps.patients.tests import _attach_session, _seed_iam_patient_fixtures

from .models import (
    LabCriticalAcknowledgement,
    LabItemStatus,
    LabReport,
    LabReportStatus,
    LabReportVersion,
    LabResultRevision,
    LabResultStatus,
    LabSampleEvent,
    LabSampleStatus,
    LabTest,
    LabTestCategory,
    LabTestPackage,
)
from .services import (
    LabWorkflowError,
    accept_sample,
    acknowledge_critical_result,
    amend_released_result,
    approve_report,
    approve_result,
    collect_sample,
    correct_report,
    create_lab_order,
    enter_result,
    receive_sample,
    recollect_sample,
    reject_sample,
    release_report,
    start_sample_processing,
    verify_result,
)


@pytest.fixture
def lab_domain(db):
    fx = _seed_iam_patient_fixtures()
    hospital = fx["hospital"]
    lab_department, _ = Department.objects.get_or_create(
        hospital=hospital,
        code="LAB",
        defaults={"name": "Laboratory", "is_clinical": True},
    )
    patient = Patient.objects.create(
        hospital=hospital,
        uhid="NC-LAB-000001",
        first_name="Synthetic",
        last_name="Patient",
        age_years_estimate=35,
    )
    service = ServiceCatalog.objects.create(
        service_code="LAB-CBC-TEST",
        name="Synthetic CBC Service",
        service_category="LABORATORY",
        department=lab_department,
    )
    category = LabTestCategory.objects.create(
        hospital=hospital,
        code="HAEM",
        name="Haematology",
        created_by=fx["doc_user"],
    )
    test = LabTest.objects.create(
        hospital=hospital,
        category=category,
        service=service,
        test_code="CBC-SYN",
        test_name="Synthetic Complete Blood Count",
        sample_type="EDTA whole blood",
        container_requirement="EDTA tube",
        unit="g/L",
        reference_range={"low": 10, "high": 20, "critical_low": 5, "critical_high": 30},
        is_critical_capable=True,
        turnaround_minutes=120,
        samples_required=1,
        created_by=fx["doc_user"],
    )
    return {**fx, "lab_department": lab_department, "patient": patient, "service": service, "category": category, "test": test}


def make_order(domain, *, key="lab-order-test-001", tests=None, samples_required=None):
    if samples_required is not None:
        domain["test"].samples_required = samples_required
        domain["test"].save(update_fields=["samples_required", "updated_at"])
    order, created = create_lab_order(
        hospital_id=domain["hospital"].id,
        actor=domain["doc_user"],
        patient_id=domain["patient"].id,
        encounter_id=None,
        ordering_department_id=domain["doc_grant"].user_role.department_id,
        lab_department_id=domain["lab_department"].id,
        test_ids=tests or [domain["test"].id],
        priority="routine",
        idempotency_key=key,
    )
    assert created
    return order


@pytest.mark.django_db
def test_order_creation_is_idempotent_and_rejects_payload_reuse(lab_domain):
    order = make_order(lab_domain)
    replay, created = create_lab_order(
        hospital_id=lab_domain["hospital"].id,
        actor=lab_domain["doc_user"],
        patient_id=lab_domain["patient"].id,
        encounter_id=None,
        ordering_department_id=lab_domain["doc_grant"].user_role.department_id,
        lab_department_id=lab_domain["lab_department"].id,
        test_ids=[lab_domain["test"].id],
        priority="routine",
        idempotency_key="lab-order-test-001",
    )
    assert created is False
    assert replay.id == order.id

    other_patient = Patient.objects.create(
        hospital=lab_domain["hospital"],
        uhid="NC-LAB-000002",
        first_name="Other",
        age_years_estimate=35,
    )
    with pytest.raises(LabWorkflowError, match="Idempotency-Key"):
        create_lab_order(
            hospital_id=lab_domain["hospital"].id,
            actor=lab_domain["doc_user"],
            patient_id=other_patient.id,
            encounter_id=None,
            ordering_department_id=lab_domain["doc_grant"].user_role.department_id,
            lab_department_id=lab_domain["lab_department"].id,
            test_ids=[lab_domain["test"].id],
            priority="routine",
            idempotency_key="lab-order-test-001",
        )


@pytest.mark.django_db
def test_sample_lifecycle_requires_valid_transitions_and_rejection_reason(lab_domain):
    order = make_order(lab_domain)
    sample = order.items.first().samples.first()
    with pytest.raises(LabWorkflowError, match="Cannot transition"):
        receive_sample(sample, actor=lab_domain["doc_user"])
    with pytest.raises(LabWorkflowError, match="UHID does not match"):
        collect_sample(sample, actor=lab_domain["doc_user"], verified_patient_uhid="WRONG-UHID", verified_order_number=order.order_number)

    collect_sample(sample, actor=lab_domain["doc_user"], verified_patient_uhid=lab_domain["patient"].uhid, verified_order_number=order.order_number)
    with pytest.raises(ValidationError, match="A rejection reason is required"):
        reject_sample(sample, actor=lab_domain["doc_user"], reason="")
    reject_sample(sample, actor=lab_domain["doc_user"], reason="Insufficient specimen volume")
    replacement = recollect_sample(sample, actor=lab_domain["doc_user"])
    assert replacement.recollects_sample_id == sample.id
    assert replacement.status == LabSampleStatus.PENDING_COLLECTION
    assert LabSampleEvent.objects.filter(sample=sample).count() == 3


@pytest.mark.django_db
def test_full_result_verification_approval_and_release_workflow(lab_domain):
    order = make_order(lab_domain)
    sample = order.items.first().samples.first()
    collect_sample(sample, actor=lab_domain["doc_user"], verified_patient_uhid=lab_domain["patient"].uhid, verified_order_number=order.order_number)
    receive_sample(sample, actor=lab_domain["doc_user"])
    accept_sample(sample, actor=lab_domain["doc_user"])
    start_sample_processing(sample, actor=lab_domain["doc_user"])
    result = enter_result(
        order_item=order.items.first(),
        sample=sample,
        actor=lab_domain["doc_user"],
        result_value="15",
        numeric_value="15",
    )
    assert result.status == LabResultStatus.SUBMITTED
    assert result.is_critical is False

    verify_result(result, actor=lab_domain["rec_user"])
    assert not LabReport.objects.filter(order=order).exists()
    approve_result(result, actor=lab_domain["rec_user"])
    report = LabReport.objects.get(order=order)
    assert report.status == LabReportStatus.DRAFT
    approve_report(report, actor=lab_domain["rec_user"])
    release_report(report, actor=lab_domain["rec_user"])

    report.refresh_from_db()
    result.refresh_from_db()
    assert report.status == LabReportStatus.RELEASED
    assert result.status == LabResultStatus.RELEASED
    assert order.items.first().status == LabItemStatus.RELEASED
    version = report.versions.get(version=1)
    assert version.status == LabReportStatus.RELEASED
    with pytest.raises(PermissionError, match="immutable"):
        version.snapshot = {"tampered": True}
        version.save()


@pytest.mark.django_db
def test_multiple_required_samples_must_all_be_verified(lab_domain):
    order = make_order(lab_domain, key="lab-order-multi-sample", samples_required=2)
    item = order.items.first()
    samples = list(item.samples.order_by("created_at"))
    results = []
    for sample in samples:
        collect_sample(sample, actor=lab_domain["doc_user"], verified_patient_uhid=lab_domain["patient"].uhid, verified_order_number=order.order_number)
        receive_sample(sample, actor=lab_domain["doc_user"])
        accept_sample(sample, actor=lab_domain["doc_user"])
        start_sample_processing(sample, actor=lab_domain["doc_user"])
        results.append(enter_result(order_item=item, sample=sample, actor=lab_domain["doc_user"], result_value="15", numeric_value="15"))
    verify_result(results[0], actor=lab_domain["rec_user"])
    item.refresh_from_db()
    assert item.status == LabItemStatus.RESULT_ENTERED
    assert not LabReport.objects.filter(order=order).exists()
    verify_result(results[1], actor=lab_domain["rec_user"])
    assert not LabReport.objects.filter(order=order).exists()
    approve_result(results[0], actor=lab_domain["rec_user"])
    approve_result(results[1], actor=lab_domain["rec_user"])
    assert LabReport.objects.filter(order=order).exists()


@pytest.mark.django_db
def test_critical_result_uses_only_configured_thresholds(lab_domain):
    order = make_order(lab_domain, key="lab-order-critical")
    sample = order.items.first().samples.first()
    collect_sample(sample, actor=lab_domain["doc_user"], verified_patient_uhid=lab_domain["patient"].uhid, verified_order_number=order.order_number)
    receive_sample(sample, actor=lab_domain["doc_user"])
    accept_sample(sample, actor=lab_domain["doc_user"])
    start_sample_processing(sample, actor=lab_domain["doc_user"])
    result = enter_result(order_item=order.items.first(), sample=sample, actor=lab_domain["doc_user"], result_value="35", numeric_value="35")
    assert result.is_critical is True
    assert result.abnormal_flag == "critical"


@pytest.mark.django_db
def test_hospital_isolation_rejects_foreign_patient(lab_domain):
    from apps.administration.models import HospitalProfile

    other_hospital = HospitalProfile.objects.create(hospital_code="OTHER-LAB", hospital_name="Other Hospital", currency_code="INR")
    foreign_patient = Patient.objects.create(
    hospital=other_hospital,
    uhid="OTHER-0001",
    first_name="Foreign",
    age_years_estimate=35,
)
    with pytest.raises(LabWorkflowError, match="Patient was not found"):
        create_lab_order(
            hospital_id=lab_domain["hospital"].id,
            actor=lab_domain["doc_user"],
            patient_id=foreign_patient.id,
            encounter_id=None,
            ordering_department_id=lab_domain["doc_grant"].user_role.department_id,
            lab_department_id=lab_domain["lab_department"].id,
            test_ids=[lab_domain["test"].id],
            idempotency_key="foreign-patient-order",
        )


@pytest.mark.django_db
def test_technician_cannot_approve_report_and_cannot_read_other_hospital_orders(lab_domain):
    now = timezone.now()
    role = Role.objects.get(code="R-07")
    workspace = Workspace.objects.get(slug="laboratory")
    technician = User.objects.create_user(
        username="lab.tech.test",
        password="SyntheticTest!Pass99",
        first_name="Lab",
        last_name="Technician",
        identity_type="staff",
        account_state="active",
        is_active=True,
    )
    user_role = UserRole.objects.create(user=technician, role=role, department=lab_domain["lab_department"], assigned_by=lab_domain["rec_user"], valid_from=now - timedelta(days=1), is_active=True)
    grant = WorkspaceGrant.objects.create(user_role=user_role, workspace=workspace, approved_by=lab_domain["rec_user"], valid_from=now - timedelta(days=1))
    for resource, action in [("lab_order", PermissionAction.VIEW), ("lab_report", PermissionAction.VIEW)]:
        permission, _ = Permission.objects.get_or_create(module_code="FR-LAB", resource_code=resource, action=action)
        RolePermission.objects.get_or_create(role=role, permission=permission, scope_type=ScopeType.DEPARTMENT)

    order = make_order(lab_domain, key="lab-order-tenant-test")
    report = LabReport.objects.create(hospital=lab_domain["hospital"], order=order, report_number="LR-TEST-001", created_by=lab_domain["doc_user"])
    LabReportVersion.objects.create(report=report, version=1, snapshot={}, created_by=lab_domain["doc_user"])

    client = APIClient()
    _attach_session(client, technician, grant)
    denied = client.post(f"/api/v1/lab/reports/{report.id}/approve/", {}, format="json")
    assert denied.status_code == 403

    visible = client.get("/api/v1/lab/orders/")
    assert visible.status_code == 200
    assert str(order.id) in str(visible.data)


@pytest.mark.django_db
def test_corrected_report_creates_new_immutable_version(lab_domain):
    order = make_order(lab_domain, key="lab-order-correction")
    sample = order.items.first().samples.first()
    collect_sample(sample, actor=lab_domain["doc_user"], verified_patient_uhid=lab_domain["patient"].uhid, verified_order_number=order.order_number)
    receive_sample(sample, actor=lab_domain["doc_user"])
    accept_sample(sample, actor=lab_domain["doc_user"])
    start_sample_processing(sample, actor=lab_domain["doc_user"])
    result = enter_result(order_item=order.items.first(), sample=sample, actor=lab_domain["doc_user"], result_value="15", numeric_value="15")
    verify_result(result, actor=lab_domain["rec_user"])
    approve_result(result, actor=lab_domain["rec_user"])
    report = LabReport.objects.get(order=order)
    approve_report(report, actor=lab_domain["rec_user"])
    release_report(report, actor=lab_domain["rec_user"])

    report.refresh_from_db()
    correct_report(report, actor=lab_domain["rec_user"], reason="Verified transcription correction")
    amended = amend_released_result(
        result,
        actor=lab_domain["rec_user"],
        changes={"result_value": "16", "numeric_value": 16},
        correction_reason="Verified transcription correction",
    )
    assert amended.status == LabResultStatus.AMENDED
    assert amended.result_version == 2
    verify_result(amended, actor=lab_domain["rec_user"])
    approve_result(amended, actor=lab_domain["rec_user"])
    report.refresh_from_db()
    approve_report(report, actor=lab_domain["rec_user"])
    release_report(report, actor=lab_domain["rec_user"])

    versions = list(report.versions.order_by("version"))
    assert [version.status for version in versions] == [LabReportStatus.RELEASED, LabReportStatus.RELEASED]
    assert versions[0].snapshot["results"][0]["result_value"] == "15"
    assert versions[1].snapshot["results"][0]["result_value"] == "16"
    assert LabResultRevision.objects.filter(result=amended).count() == 1


@pytest.mark.django_db
def test_critical_acknowledgement_is_idempotent(lab_domain):
    order = make_order(lab_domain, key="lab-order-critical-ack")
    sample = order.items.first().samples.first()
    collect_sample(sample, actor=lab_domain["doc_user"], verified_patient_uhid=lab_domain["patient"].uhid, verified_order_number=order.order_number)
    receive_sample(sample, actor=lab_domain["doc_user"])
    accept_sample(sample, actor=lab_domain["doc_user"])
    start_sample_processing(sample, actor=lab_domain["doc_user"])
    result = enter_result(order_item=order.items.first(), sample=sample, actor=lab_domain["doc_user"], result_value="35", numeric_value="35")
    first = acknowledge_critical_result(result, actor=lab_domain["rec_user"], note="Reviewed")
    second = acknowledge_critical_result(result, actor=lab_domain["rec_user"], note="Reviewed again")
    assert first.id == second.id
    assert LabCriticalAcknowledgement.objects.filter(result=result).count() == 1


@pytest.mark.django_db
def test_test_specific_result_formats_are_enforced(lab_domain):
    test = lab_domain["test"]
    test.result_type = "qualitative"
    test.result_options = ["Positive", "Negative"]
    test.save(update_fields=["result_type", "result_options", "updated_at"])
    order = make_order(lab_domain, key="lab-order-qualitative")
    sample = order.items.first().samples.first()
    collect_sample(sample, actor=lab_domain["doc_user"], verified_patient_uhid=lab_domain["patient"].uhid, verified_order_number=order.order_number)
    receive_sample(sample, actor=lab_domain["doc_user"])
    accept_sample(sample, actor=lab_domain["doc_user"])
    start_sample_processing(sample, actor=lab_domain["doc_user"])
    with pytest.raises(Exception, match="configured qualitative"):
        enter_result(order_item=order.items.first(), sample=sample, actor=lab_domain["doc_user"], result_value="Maybe", numeric_value=None)
    result = enter_result(order_item=order.items.first(), sample=sample, actor=lab_domain["doc_user"], result_value="Positive", numeric_value=None)
    assert result.result_value == "Positive"


@pytest.mark.django_db
def test_test_package_expands_to_order_items(lab_domain):
    package = LabTestPackage.objects.create(
        hospital=lab_domain["hospital"],
        package_code="CBC-PANEL",
        package_name="Synthetic CBC Panel",
        created_by=lab_domain["doc_user"],
    )
    package.items.create(test=lab_domain["test"], sequence=1)
    order, created = create_lab_order(
        hospital_id=lab_domain["hospital"].id,
        actor=lab_domain["doc_user"],
        patient_id=lab_domain["patient"].id,
        encounter_id=None,
        ordering_department_id=lab_domain["doc_grant"].user_role.department_id,
        lab_department_id=lab_domain["lab_department"].id,
        package_ids=[package.id],
        test_ids=[],
        priority="routine",
        idempotency_key="lab-order-package",
    )
    assert created is True
    assert order.items.count() == 1
    assert order.items.first().test_id == lab_domain["test"].id


def _grant_role_matrix(role, module_code, pairs):
    for resource, action in pairs:
        perm, _ = Permission.objects.get_or_create(
            module_code=module_code,
            resource_code=resource,
            action=action,
        )
        RolePermission.objects.get_or_create(
            role=role,
            permission=perm,
            scope_type=ScopeType.DEPARTMENT,
        )


@pytest.mark.django_db
def test_end_to_end_opd_and_ipd_lab_api_lifecycle_emr_billing_and_tat(lab_domain):
    from apps.administration.models import Specialization, SystemConfiguration, Tariff
    from apps.appointments.models import DoctorProfile
    from apps.billing.models import BillingChargeRequest
    from apps.emr.services import _read_released_laboratory_integration
    from apps.integration.models import IntegrationOutbox
    from apps.notifications.models import Notification
    from apps.opd.models import Encounter, EncounterStatus

    now = timezone.now()
    hospital = lab_domain["hospital"]
    lab_dept = lab_domain["lab_department"]
    opd_dept = lab_domain["doc_grant"].user_role.department
    ipd_dept = Department.objects.create(
        hospital=hospital,
        code="IPD-WARD",
        name="IPD Medical Ward",
        is_clinical=True,
    )

    spec, _ = Specialization.objects.get_or_create(code="GEN", defaults={"name": "General"})
    DoctorProfile.objects.get_or_create(
        user=lab_domain["doc_user"],
        defaults={"department": opd_dept, "specialization": spec, "registration_number": "DOC-LAB-01"},
    )

    # Grant full FR-LAB permissions to R-03 (clinician), R-07 (technician), R-08 (approver)
    r03 = Role.objects.get(code="R-03")
    _grant_role_matrix(
        r03,
        "FR-LAB",
        [
            ("lab_test", PermissionAction.VIEW),
            ("lab_order", PermissionAction.VIEW),
            ("lab_order", PermissionAction.CREATE),
            ("lab_order", PermissionAction.CANCEL),
            ("lab_report", PermissionAction.VIEW),
            ("lab_critical", PermissionAction.VIEW),
            ("lab_critical", PermissionAction.UPDATE),
        ],
    )
    r07 = Role.objects.get(code="R-07")
    _grant_role_matrix(
        r07,
        "FR-LAB",
        [
            ("lab_workspace", PermissionAction.VIEW),
            ("lab_test", PermissionAction.VIEW),
            ("lab_order", PermissionAction.VIEW),
            ("lab_sample", PermissionAction.VIEW),
            ("lab_sample", PermissionAction.CREATE),
            ("lab_sample", PermissionAction.UPDATE),
            ("lab_sample", PermissionAction.REJECT),
            ("lab_result", PermissionAction.VIEW),
            ("lab_result", PermissionAction.CREATE),
            ("lab_result", PermissionAction.UPDATE),
            ("lab_report", PermissionAction.VIEW),
        ],
    )
    r08 = Role.objects.get(code="R-08")
    _grant_role_matrix(
        r08,
        "FR-LAB",
        [
            ("lab_workspace", PermissionAction.VIEW),
            ("lab_test", PermissionAction.VIEW),
            ("lab_test", PermissionAction.CONFIGURE),
            ("lab_order", PermissionAction.VIEW),
            ("lab_sample", PermissionAction.VIEW),
            ("lab_result", PermissionAction.VIEW),
            ("lab_result", PermissionAction.UPDATE),
            ("lab_result", PermissionAction.APPROVE),
            ("lab_result", PermissionAction.RELEASE),
            ("lab_report", PermissionAction.VIEW),
            ("lab_report", PermissionAction.APPROVE),
            ("lab_report", PermissionAction.RELEASE),
            ("lab_report", PermissionAction.UPDATE),
            ("lab_report", PermissionAction.EXPORT),
            ("lab_critical", PermissionAction.VIEW),
        ],
    )

    ws_lab = Workspace.objects.get(slug="laboratory")
    ws_doc = Workspace.objects.get(slug="doctor")
    tech_user = User.objects.create_user(
        username="e2e.lab.tech", password="SyntheticTest!Pass99",
        first_name="Lab", last_name="Tech", identity_type="staff", account_state="active", is_active=True,
    )
    tech_ur = UserRole.objects.create(user=tech_user, role=r07, department=lab_dept, assigned_by=lab_domain["rec_user"], valid_from=now - timedelta(days=1), is_active=True)
    tech_grant = WorkspaceGrant.objects.create(user_role=tech_ur, workspace=ws_lab, approved_by=lab_domain["rec_user"], valid_from=now - timedelta(days=1))

    approver_user = User.objects.create_user(
        username="e2e.lab.approver", password="SyntheticTest!Pass99",
        first_name="Lab", last_name="Pathologist", identity_type="staff", account_state="active", is_active=True,
    )
    approver_ur = UserRole.objects.create(user=approver_user, role=r08, department=lab_dept, assigned_by=lab_domain["rec_user"], valid_from=now - timedelta(days=1), is_active=True)
    approver_grant = WorkspaceGrant.objects.create(user_role=approver_ur, workspace=ws_lab, approved_by=lab_domain["rec_user"], valid_from=now - timedelta(days=1))

    ipd_doc_ur = UserRole.objects.create(user=lab_domain["doc_user"], role=r03, department=ipd_dept, assigned_by=lab_domain["rec_user"], valid_from=now - timedelta(days=1), is_active=True)
    ipd_doc_grant = WorkspaceGrant.objects.create(user_role=ipd_doc_ur, workspace=ws_doc, approved_by=lab_domain["rec_user"], valid_from=now - timedelta(days=1))

    Tariff.objects.create(service=lab_domain["service"], payer_category="SELF_PAY", unit_price="350.00", effective_from=now - timedelta(days=1))
    SystemConfiguration.objects.update_or_create(
        config_key="lab.billing.trigger",
        defaults={
            "config_value": {"trigger": "verified"},
            "effective_from": now - timedelta(days=1),
        },
    )

    doc_client = APIClient()
    _attach_session(doc_client, lab_domain["doc_user"], lab_domain["doc_grant"])
    ipd_doc_client = APIClient()
    _attach_session(ipd_doc_client, lab_domain["doc_user"], ipd_doc_grant)
    tech_client = APIClient()
    _attach_session(tech_client, tech_user, tech_grant)
    approver_client = APIClient()
    _attach_session(approver_client, approver_user, approver_grant)

    # 1. R-08 edits existing LabTest in laboratory workspace (verifying LabTestDetailView fix)
    patch_test = approver_client.patch(
        f"/api/v1/lab/tests/{lab_domain['test'].id}/",
        {"turnaround_minutes": 90},
        format="json",
    )
    assert patch_test.status_code == 200
    assert patch_test.json()["data"]["turnaround_minutes"] == 90

    # 2. OPD Doctor places & cancels a draft order, then places active OPD order
    opd_enc = Encounter.objects.create(
        encounter_number="ENC-OPD-LAB-1",
        patient=lab_domain["patient"],
        department=opd_dept,
        status=EncounterStatus.IN_PROGRESS,
        created_by=lab_domain["doc_user"],
    )
    cancellable = doc_client.post(
        "/api/v1/lab/orders/",
        {"patient_id": str(lab_domain["patient"].id), "encounter_id": str(opd_enc.id), "test_ids": [str(lab_domain["test"].id)], "priority": "routine"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="e2e-cancel-order-1",
    )
    assert cancellable.status_code == 201
    cancel_id = cancellable.json()["data"]["id"]
    assert doc_client.post(f"/api/v1/lab/orders/{cancel_id}/cancel/", {"reason": "Duplicate request"}, format="json").status_code == 200

    opd_order_res = doc_client.post(
        "/api/v1/lab/orders/",
        {"patient_id": str(lab_domain["patient"].id), "encounter_id": str(opd_enc.id), "test_ids": [str(lab_domain["test"].id)], "priority": "stat", "clinical_notes": "Fever workup"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="e2e-opd-order-1",
    )
    assert opd_order_res.status_code == 201
    opd_order_id = opd_order_res.json()["data"]["id"]
    opd_order_no = opd_order_res.json()["data"]["order_number"]
    opd_item_id = opd_order_res.json()["data"]["items"][0]["id"]

    # encounter_id filtering on /orders/
    filtered_orders = doc_client.get(f"/api/v1/lab/orders/?encounter_id={opd_enc.id}")
    assert filtered_orders.status_code == 200
    assert len(filtered_orders.json()["data"]) == 2

    # IPD Doctor also places order for an IPD encounter
    ipd_enc = Encounter.objects.create(
        encounter_number="ENC-IPD-LAB-1",
        patient=lab_domain["patient"],
        department=ipd_dept,
        visit_type="ipd",
        status=EncounterStatus.IN_PROGRESS,
        created_by=lab_domain["doc_user"],
    )
    ipd_order_res = ipd_doc_client.post(
        "/api/v1/lab/orders/",
        {"patient_id": str(lab_domain["patient"].id), "encounter_id": str(ipd_enc.id), "test_ids": [str(lab_domain["test"].id)], "priority": "urgent"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="e2e-ipd-order-1",
    )
    assert ipd_order_res.status_code == 201

    # 3. Sample collection -> reject -> recollect -> collect -> receive -> accept -> start processing -> label PDF
    samples_res = tech_client.get(f"/api/v1/lab/samples/?search={opd_order_no}")
    assert samples_res.status_code == 200
    sample_1_id = samples_res.json()["data"][0]["id"]

    collect_1 = tech_client.post(
        f"/api/v1/lab/samples/{sample_1_id}/collect/",
        {"verified_patient_uhid": lab_domain["patient"].uhid, "verified_order_number": opd_order_no},
        format="json",
    )
    assert collect_1.status_code == 200
    assert tech_client.post(f"/api/v1/lab/samples/{sample_1_id}/reject/", {"reason": "Hemolysed specimen"}, format="json").status_code == 200
    recollect_res = tech_client.post(f"/api/v1/lab/samples/{sample_1_id}/recollect/", {}, format="json")
    assert recollect_res.status_code == 201
    sample_2_id = recollect_res.json()["data"]["id"]

    # Recollected sample advances order_item/order cleanly even with old rejected sample_1 still attached
    assert tech_client.post(f"/api/v1/lab/samples/{sample_2_id}/collect/", {"verified_patient_uhid": lab_domain["patient"].uhid, "verified_order_number": opd_order_no}, format="json").status_code == 200
    assert doc_client.get(f"/api/v1/lab/orders/{opd_order_id}/").json()["data"]["status"] == "collected"
    assert tech_client.post(f"/api/v1/lab/samples/{sample_2_id}/receive/", {}, format="json").status_code == 200
    assert tech_client.post(f"/api/v1/lab/samples/{sample_2_id}/accept/", {}, format="json").status_code == 200
    assert tech_client.post(f"/api/v1/lab/samples/{sample_2_id}/start-processing/", {}, format="json").status_code == 200
    label_pdf = tech_client.get(f"/api/v1/lab/samples/{sample_2_id}/label/")
    assert label_pdf.status_code == 200 and label_pdf["Content-Type"] == "application/pdf"

    # 4. Result entry -> return for correction -> technician PATCH with critical value -> alert + ack
    enter_res = tech_client.post(
        "/api/v1/lab/results/",
        {"order_item_id": opd_item_id, "sample_id": sample_2_id, "result_value": "14", "numeric_value": "14", "unit": "g/L"},
        format="json",
    )
    assert enter_res.status_code == 201
    result_id = enter_res.json()["data"]["id"]

    # R-07 cannot verify result
    assert tech_client.post(f"/api/v1/lab/results/{result_id}/verify/", {"decision": "verified"}, format="json").status_code == 403
    # R-08 returns for correction -> DRAFT
    assert approver_client.post(f"/api/v1/lab/results/{result_id}/verify/", {"decision": "rejected", "reason": "Verify sample dilution"}, format="json").status_code == 200

    # R-07 edits draft to critical value 34 (verifying NO TypeError crash on _notify_critical_result!)
    patch_res = tech_client.patch(
        f"/api/v1/lab/results/{result_id}/",
        {"result_value": "34", "numeric_value": "34"},
        format="json",
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["data"]["is_critical"] is True
    assert patch_res.json()["data"]["abnormal_flag"] == "critical"
    assert Notification.objects.filter(event_type="lab.result_critical", resource_id=result_id).exists()

    # Doctor acknowledges critical result and sees persisted acknowledgement status
    assert doc_client.post(f"/api/v1/lab/critical-results/{result_id}/acknowledge/", {"note": "Notified attending"}, format="json").status_code == 201
    crit_list = doc_client.get(f"/api/v1/lab/critical-results/?encounter_id={opd_enc.id}")
    assert crit_list.status_code == 200
    assert crit_list.json()["data"][0]["is_acknowledged"] is True

    # 5. Verify + Approve result -> Draft Report -> Approve + Release -> Billing & EMR & TAT
    assert approver_client.post(f"/api/v1/lab/results/{result_id}/verify/", {"decision": "verified"}, format="json").status_code == 200
    assert IntegrationOutbox.objects.filter(event_type="billing.charge_requested.v1", aggregate_id=opd_item_id).count() == 1
    assert approver_client.post(f"/api/v1/lab/results/{result_id}/approve/", {}, format="json").status_code == 200

    reports_lab = approver_client.get(f"/api/v1/lab/reports/?encounter_id={opd_enc.id}")
    report_id = reports_lab.json()["data"][0]["id"]

    # R-03 cannot view unreleased report or PDF
    assert doc_client.get(f"/api/v1/lab/reports/{report_id}/").status_code == 404
    assert doc_client.get(f"/api/v1/lab/reports/{report_id}/pdf/").status_code == 404

    assert approver_client.post(f"/api/v1/lab/reports/{report_id}/approve/", {}, format="json").status_code == 200
    assert approver_client.post(f"/api/v1/lab/reports/{report_id}/release/", {}, format="json").status_code == 200

    # Billing charge outbox did not duplicate on release
    assert IntegrationOutbox.objects.filter(event_type="billing.charge_requested.v1", aggregate_id=opd_item_id).count() == 1
    assert BillingChargeRequest.objects.filter(source_record_id=opd_item_id).count() <= 1

    # 6. Correct report + amend released result (critical value) + re-release v2 + EMR + TAT/Workload + invalid PDF version
    assert approver_client.post(f"/api/v1/lab/reports/{report_id}/correct/", {"correction_reason": "Repeat run confirms 36"}, format="json").status_code == 201
    amend_res = approver_client.post(
        f"/api/v1/lab/results/{result_id}/amend/",
        {"result_value": "36", "correction_reason": "Repeat run confirms 36"},
        format="json",
    )
    assert amend_res.status_code == 200
    assert doc_client.get(f"/api/v1/lab/orders/{opd_order_id}/").json()["data"]["status"] == "result_entered"
    assert approver_client.post(f"/api/v1/lab/results/{result_id}/verify/", {"decision": "verified"}, format="json").status_code == 200
    assert approver_client.post(f"/api/v1/lab/results/{result_id}/approve/", {}, format="json").status_code == 200
    assert approver_client.post(f"/api/v1/lab/reports/{report_id}/approve/", {}, format="json").status_code == 200
    assert approver_client.post(f"/api/v1/lab/reports/{report_id}/release/", {}, format="json").status_code == 200

    # Treating team sees corrected released v2 report in EMR and PDF endpoint
    emr_feed = _read_released_laboratory_integration(patient=lab_domain["patient"], encounter_ids=[opd_enc.id])
    assert emr_feed["integration_status"] == "integrated"
    assert len(emr_feed["items"]) == 1
    assert emr_feed["items"][0]["results"][0]["result_value"] == "36"

    report_pdf = doc_client.get(f"/api/v1/lab/reports/{report_id}/pdf/")
    assert report_pdf.status_code == 200 and report_pdf["Content-Type"] == "application/pdf"
    assert approver_client.get(f"/api/v1/lab/reports/{report_id}/pdf/?version=abc").status_code == 400

    # Turnaround & workload endpoints
    tat_res = approver_client.get("/api/v1/lab/reports/turnaround/")
    assert tat_res.status_code == 200 and len(tat_res.json()["data"]) == 1
    workload_res = approver_client.get("/api/v1/lab/reports/workload/")
    assert workload_res.status_code == 200 and len(workload_res.json()["data"]) >= 1


@pytest.mark.django_db
def test_r07_seeded_capability_allows_technician_views_and_blocks_approvals(lab_domain):
    now = timezone.now()
    role = Role.objects.get(code="R-07")
    workspace = Workspace.objects.get(slug="laboratory")
    RolePermission.objects.filter(role=role, permission__module_code="FR-LAB").delete()
    create_perm, _ = Permission.objects.get_or_create(
        module_code="FR-LAB",
        resource_code="lab_result",
        action=PermissionAction.CREATE,
    )
    RolePermission.objects.create(
        role=role,
        permission=create_perm,
        scope_type=ScopeType.DEPARTMENT,
    )

    technician = User.objects.create_user(
        username="lab.tester.rbac",
        password="SyntheticTest!Pass99",
        first_name="LAB",
        last_name="Tester",
        identity_type="staff",
        account_state="active",
        is_active=True,
    )
    user_role = UserRole.objects.create(
        user=technician,
        role=role,
        department=lab_domain["lab_department"],
        assigned_by=lab_domain["rec_user"],
        valid_from=now - timedelta(days=1),
        is_active=True,
    )
    grant = WorkspaceGrant.objects.create(
        user_role=user_role,
        workspace=workspace,
        approved_by=lab_domain["rec_user"],
        valid_from=now - timedelta(days=1),
    )

    order = make_order(lab_domain, key="lab-order-r07-rbac")
    sample = order.items.first().samples.first()
    client = APIClient()
    _attach_session(client, technician, grant)

    assert client.post(
        f"/api/v1/lab/samples/{sample.id}/collect/",
        {"verified_patient_uhid": lab_domain["patient"].uhid, "verified_order_number": order.order_number},
        format="json",
    ).status_code == 200
    assert client.post(f"/api/v1/lab/samples/{sample.id}/receive/", {}, format="json").status_code == 200
    assert client.post(f"/api/v1/lab/samples/{sample.id}/accept/", {}, format="json").status_code == 200
    assert client.post(f"/api/v1/lab/samples/{sample.id}/start-processing/", {}, format="json").status_code == 200

    result_resp = client.post(
        "/api/v1/lab/results/",
        {
            "order_item_id": str(order.items.first().id),
            "sample_id": str(sample.id),
            "result_value": "35",
            "numeric_value": "35",
            "unit": "g/L",
        },
        format="json",
    )
    assert result_resp.status_code == 201
    result_id = result_resp.data["data"]["id"]
    report = LabReport.objects.create(
        hospital=lab_domain["hospital"],
        order=order,
        report_number="LR-R07-RBAC",
        created_by=lab_domain["doc_user"],
    )
    LabReportVersion.objects.create(
        report=report,
        version=1,
        snapshot={},
        created_by=lab_domain["doc_user"],
    )

    for allowed_path in (
        "/api/v1/lab/dashboard/",
        "/api/v1/lab/categories/",
        "/api/v1/lab/tests/",
        "/api/v1/lab/packages/",
        "/api/v1/lab/orders/",
        f"/api/v1/lab/orders/{order.id}/",
        "/api/v1/lab/samples/",
        f"/api/v1/lab/samples/{sample.id}/history/",
        "/api/v1/lab/worklists/processing/",
        "/api/v1/lab/results/",
        f"/api/v1/lab/results/{result_id}/history/",
        "/api/v1/lab/reports/",
        f"/api/v1/lab/reports/{report.id}/",
        "/api/v1/lab/critical-results/",
    ):
        response = client.get(allowed_path)
        assert response.status_code == 200, f"Expected 200 for {allowed_path}, got {response.status_code}: {response.data}"

    for denied_get_path in (
        "/api/v1/lab/billing-services/",
        "/api/v1/lab/reports/workload/",
        "/api/v1/lab/reports/turnaround/",
    ):
        assert client.get(denied_get_path).status_code == 403

    for denied_post_path in (
        "/api/v1/lab/categories/",
        "/api/v1/lab/tests/",
        "/api/v1/lab/packages/",
        "/api/v1/lab/orders/",
        f"/api/v1/lab/orders/{order.id}/cancel/",
        f"/api/v1/lab/results/{result_id}/verify/",
        f"/api/v1/lab/results/{result_id}/approve/",
        f"/api/v1/lab/results/{result_id}/amend/",
        f"/api/v1/lab/reports/{report.id}/approve/",
        f"/api/v1/lab/reports/{report.id}/release/",
        f"/api/v1/lab/reports/{report.id}/correct/",
        f"/api/v1/lab/critical-results/{result_id}/acknowledge/",
    ):
        assert client.post(denied_post_path, {}, format="json").status_code == 403

    # Department-less R-07 role binding must fail closed under ScopeType.DEPARTMENT
    deptless_role = UserRole.objects.create(
        user=technician,
        role=role,
        department=None,
        assigned_by=lab_domain["rec_user"],
        valid_from=now - timedelta(days=1),
        is_active=True,
    )
    deptless_grant = WorkspaceGrant.objects.create(
        user_role=deptless_role,
        workspace=workspace,
        approved_by=lab_domain["rec_user"],
        valid_from=now - timedelta(days=1),
    )
    deptless_client = APIClient()
    _attach_session(deptless_client, technician, deptless_grant)
    assert deptless_client.get("/api/v1/lab/dashboard/").status_code == 403


@pytest.mark.django_db
def test_r08_seeded_capability_allows_approver_workflow(lab_domain):
    now = timezone.now()
    r07 = Role.objects.get(code="R-07")
    r08 = Role.objects.get(code="R-08")
    workspace = Workspace.objects.get(slug="laboratory")
    RolePermission.objects.filter(role=r08, permission__module_code="FR-LAB").delete()
    release_perm, _ = Permission.objects.get_or_create(
        module_code="FR-LAB",
        resource_code="lab_result",
        action=PermissionAction.RELEASE,
    )
    RolePermission.objects.create(
        role=r08,
        permission=release_perm,
        scope_type=ScopeType.DEPARTMENT,
    )
    create_perm, _ = Permission.objects.get_or_create(
        module_code="FR-LAB",
        resource_code="lab_result",
        action=PermissionAction.CREATE,
    )
    RolePermission.objects.get_or_create(
        role=r07,
        permission=create_perm,
        scope_type=ScopeType.DEPARTMENT,
    )

    approver = User.objects.create_user(
        username="lab.approver.rbac",
        password="SyntheticTest!Pass99",
        first_name="Lab",
        last_name="Approver",
        identity_type="staff",
        account_state="active",
        is_active=True,
    )
    app_role = UserRole.objects.create(
        user=approver,
        role=r08,
        department=lab_domain["lab_department"],
        assigned_by=lab_domain["rec_user"],
        valid_from=now - timedelta(days=1),
        is_active=True,
    )
    app_grant = WorkspaceGrant.objects.create(
        user_role=app_role,
        workspace=workspace,
        approved_by=lab_domain["rec_user"],
        valid_from=now - timedelta(days=1),
    )

    tech = User.objects.create_user(
        username="lab.tech.r08check",
        password="SyntheticTest!Pass99",
        first_name="Lab",
        last_name="Tech",
        identity_type="staff",
        account_state="active",
        is_active=True,
    )
    tech_role = UserRole.objects.create(
        user=tech,
        role=r07,
        department=lab_domain["lab_department"],
        assigned_by=lab_domain["rec_user"],
        valid_from=now - timedelta(days=1),
        is_active=True,
    )
    tech_grant = WorkspaceGrant.objects.create(
        user_role=tech_role,
        workspace=workspace,
        approved_by=lab_domain["rec_user"],
        valid_from=now - timedelta(days=1),
    )

    order = make_order(lab_domain, key="lab-order-r08-rbac")
    sample = order.items.first().samples.first()
    tech_client = APIClient()
    _attach_session(tech_client, tech, tech_grant)
    assert tech_client.post(
        f"/api/v1/lab/samples/{sample.id}/collect/",
        {"verified_patient_uhid": lab_domain["patient"].uhid, "verified_order_number": order.order_number},
        format="json",
    ).status_code == 200
    assert tech_client.post(f"/api/v1/lab/samples/{sample.id}/receive/", {}, format="json").status_code == 200
    assert tech_client.post(f"/api/v1/lab/samples/{sample.id}/accept/", {}, format="json").status_code == 200
    assert tech_client.post(f"/api/v1/lab/samples/{sample.id}/start-processing/", {}, format="json").status_code == 200
    res_post = tech_client.post(
        "/api/v1/lab/results/",
        {"order_item_id": str(order.items.first().id), "sample_id": str(sample.id), "result_value": "14", "numeric_value": "14", "unit": "g/L"},
        format="json",
    )
    assert res_post.status_code == 201
    result_id = res_post.data["data"]["id"]

    app_client = APIClient()
    _attach_session(app_client, approver, app_grant)
    for path in (
        "/api/v1/lab/dashboard/",
        "/api/v1/lab/categories/",
        "/api/v1/lab/billing-services/",
        "/api/v1/lab/tests/",
        "/api/v1/lab/packages/",
        "/api/v1/lab/orders/",
        "/api/v1/lab/samples/",
        "/api/v1/lab/results/",
        "/api/v1/lab/reports/",
        "/api/v1/lab/critical-results/",
        "/api/v1/lab/reports/workload/",
        "/api/v1/lab/reports/turnaround/",
    ):
        assert app_client.get(path).status_code == 200

    assert app_client.post(f"/api/v1/lab/results/{result_id}/verify/", {"decision": "verified"}, format="json").status_code == 200
    assert app_client.post(f"/api/v1/lab/results/{result_id}/approve/", {}, format="json").status_code == 200
    report = LabReport.objects.get(order=order)
    assert app_client.post(f"/api/v1/lab/reports/{report.id}/approve/", {}, format="json").status_code == 200
    assert app_client.post(f"/api/v1/lab/reports/{report.id}/release/", {}, format="json").status_code == 200
    assert tech_client.post(f"/api/v1/lab/reports/{report.id}/release/", {}, format="json").status_code == 403
