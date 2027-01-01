"""Exercise installed clinical producers and their downstream readers."""

import json
import uuid
from datetime import timedelta

import pytest
from django.conf import settings
from django.utils import timezone
from jsonschema import validate

from apps.administration.models import Department, DocumentNumberSequence
from apps.beds.models import BedAllocation, BedAllocationStatus
from apps.beds.tests import _grant_bed_permissions
from apps.billing.models import BillingChargeRequest
from apps.billing.services import configure_outpatient_payer_selection
from apps.billing.tasks import consume_pending_charge_outbox
from apps.emr.services import released_radiology_versions
from apps.emr.tests import (
    _create_encounter,
    _grant_emr_permissions,
    _grant_r03_nur_view_permission,
    _grant_r03_rx_view_permission,
)
from apps.integration.models import IntegrationOutbox
from apps.ipd.models import AdmissionSource, DischargeType
from apps.ipd.tests import _setup_ipd_env
from apps.laboratory.models import (
    LabOrder,
    LabReport,
    LabReportStatus,
    LabReportVersion,
)
from apps.laboratory.services import release_report
from apps.nursing.test_inpatient_nursing import _grant_inpatient_nursing_permissions
from apps.opd.test_opd_consultation import _setup_in_progress_consultation
from apps.opd.tests import _create_same_department_peer_doctor
from apps.patients.test_portal import _ensure_patient_account, _login_client
from apps.radiology import services as rad
from apps.radiology.models import ImagingModality, ImagingProcedure, ImagingReport

pytestmark = pytest.mark.django_db


@pytest.fixture
def admitted_patient():
    env = _setup_ipd_env()
    _grant_inpatient_nursing_permissions()
    admission = env["doc_client"].post(
        "/api/v1/ipd/admissions/",
        {
            "admission_source": AdmissionSource.DIRECT_INPATIENT,
            "patient_id": str(env["patient_2"].id),
            "department_id": str(env["opd_dept"].id),
            "attending_doctor_id": str(env["doc_profile_1"].id),
            "bed_id": str(env["bed_3"].id),
            "provisional_diagnosis": "Synthetic admission",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="ward-admission-01",
    )
    assert admission.status_code == 201, admission.content
    return env, admission.json()["data"]


def test_bed_release_cannot_orphan_active_admission(admitted_patient):
    env, admission = admitted_patient
    _grant_bed_permissions()
    response = env["nurse_client"].post(
        f"/api/v1/beds/{admission['current_bed_id']}/release/",
        {"reason": "Ward cleaning request"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="direct-bed-release",
    )
    assert response.status_code == 409, response.content
    allocation = BedAllocation.objects.get(pk=admission["active_bed_allocation_id"])
    assert allocation.allocation_status == BedAllocationStatus.ACTIVE


def test_ipd_discharge_emits_valid_bed_cleaning_request(admitted_patient):
    env, admission = admitted_patient
    response = env["doc_client"].post(
        f"/api/v1/ipd/admissions/{admission['id']}/discharge/",
        {
            "discharge_type": DischargeType.ROUTINE,
            "final_diagnosis": "Synthetic diagnosis",
            "hospital_course": "Synthetic course",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="ward-discharge",
    )
    assert response.status_code == 200, response.content
    event = IntegrationOutbox.objects.get(
        aggregate_id=admission["current_bed_id"], event_type="bed.cleaning_requested.v1"
    )
    schema = (
        settings.REPO_ROOT / "contracts" / "events" / f"{event.event_type}.schema.json"
    )
    validate(event.payload, json.loads(schema.read_text(encoding="utf-8")))
    assert event.payload["bed_id"] == admission["current_bed_id"]


ASSESSMENTS = "/api/v1/nursing/inpatient/assessments/"


@pytest.mark.parametrize("resource", ["admissions", "assessments"])
def test_ward_lists_follow_admission(admitted_patient, resource):
    env, admission = admitted_patient
    nurse = env["nurse_client"]
    if resource == "assessments":
        saved = nurse.post(
            ASSESSMENTS,
            {"admission_id": admission["id"], "pulse_bpm": 80},
            format="json",
            HTTP_IDEMPOTENCY_KEY="ward-vitals-01",
        )
        assert saved.status_code == 201, saved.content
        response = nurse.get(ASSESSMENTS, {"admission_id": admission["id"]})
    else:
        response = nurse.get(
            "/api/v1/ipd/admissions/", {"patient_id": admission["patient_id"]}
        )
    assert response.status_code == 200, response.content
    assert response.json()["meta"]["pagination"]["count"] == 1
    (row,) = response.json()["data"]
    assert row["patient_id"] == admission["patient_id"]
    assert row["encounter_id"] == admission["encounter_id"]
    assert row["admission_id" if resource == "assessments" else "id"] == admission["id"]


def test_ward_assessment_replay_rejects_changed_vitals(admitted_patient):
    env, admission = admitted_patient
    nurse = env["nurse_client"]

    def record(pulse):
        return nurse.post(
            ASSESSMENTS,
            {"admission_id": admission["id"], "pulse_bpm": pulse},
            format="json",
            HTTP_IDEMPOTENCY_KEY="ward-vitals-conflict",
        )

    assert record(80).status_code == 201
    assert record(105).status_code == 409


def test_emr_excludes_peer_encounter_lab_results():
    fx, encounter, _, _, doctor, _ = _setup_in_progress_consultation()
    _grant_emr_permissions()
    _grant_r03_nur_view_permission()
    _grant_r03_rx_view_permission()
    peer, _, _, profile = _create_same_department_peer_doctor(fx)
    other = _create_encounter(
        patient=encounter.patient,
        doctor=profile,
        department=encounter.department,
        created_by=peer,
    )
    lab = Department.objects.create(hospital=fx["hospital"], code="LAB", name="Lab")
    for visit, user in [(encounter, fx["doc_user_1"]), (other, peer)]:
        order = LabOrder.objects.create(
            hospital=fx["hospital"],
            patient=visit.patient,
            encounter=visit,
            ordering_department=visit.department,
            lab_department=lab,
            ordered_by=user,
            created_by=user,
            order_number=str(visit.id),
            idempotency_key=str(visit.id),
        )
        report = LabReport.objects.create(
            hospital=fx["hospital"],
            order=order,
            report_number=str(order.id),
            status=LabReportStatus.APPROVED,
            created_by=user,
        )
        LabReportVersion.objects.create(
            report=report,
            version=1,
            status=LabReportStatus.APPROVED,
            created_by=user,
            approved_by=user,
            approved_at=timezone.now(),
            snapshot={"results": [{"value": "synthetic"}]},
        )
        release_report(report, actor=user)

    response = doctor.get(f"/api/v1/emr/patients/{encounter.patient_id}/timeline/")
    assert response.status_code == 200, response.content
    data = response.json()["data"]
    assert [row["id"] for row in data["encounters"]] == [str(encounter.id)]
    assert [row["encounter_id"] for row in data["laboratory_integration"]["items"]] == [
        str(encounter.id)
    ]


@pytest.fixture
def released_study():
    env = _setup_ipd_env()
    encounter, actor = env["opd_enc"], env["doc_user_1"]
    hospital = env["hospital"]
    for kind, prefix in [("RAD_ORDER", "RAD"), ("RAD_REPORT", "RADR")]:
        DocumentNumberSequence.objects.get_or_create(
            document_type=kind,
            financial_year="2026-27",
            defaults={"prefix": prefix, "padding_length": 6, "current_value": 1000},
        )
    modality = ImagingModality.objects.create(
        hospital=hospital,
        name="Imaging",
        code="XR",
        created_by=actor,
    )
    procedure = ImagingProcedure.objects.create(
        hospital=hospital,
        modality=modality,
        service=env["proc_svc"],
        code="XR01",
        name="Synthetic study",
        created_by=actor,
    )
    order = rad.create_order(
        hospital_id=hospital.id,
        patient=encounter.patient,
        encounter=encounter,
        procedure=procedure,
        ordering_department=encounter.department,
        radiology_department=Department.objects.create(
            hospital=hospital, code="RAD", name="Radiology"
        ),
        actor=actor,
        data={
            "priority": "routine",
            "clinical_indication": "Synthetic",
            "instructions": "",
            "idempotency_key": "study-order-01",
        },
    )
    for state in ("scheduled", "in_progress", "completed"):
        order = rad.transition(order, to_status=state, actor=actor)
    draft = rad.create_report(
        order, actor, {"findings": "Synthetic", "impression": "Test"}
    )
    return rad.release_report(rad.approve_report(draft, actor), actor)


def test_released_study_reaches_emr_and_billing_once(released_study, settings):
    from apps.billing.synthetic_contracts import release_tariffs

    order = released_study.order
    settings.BILLING_POLICY = {}
    settings.BILLING_TAX_BINDINGS = {}
    release_tariffs(order.procedure.service)
    configure_outpatient_payer_selection(
        hospital_id=order.hospital_id, encounter_id=order.encounter_id,
        actor_user=order.ordered_by, self_pay=True,
    )
    versions = released_radiology_versions(
        patient=order.patient, encounter_ids=[order.encounter_id]
    )
    assert versions.get().report_id == released_study.id
    event = IntegrationOutbox.objects.get(
        aggregate_id=released_study.id,
        event_type="billing.charge_requested.v1",
    )
    assert event.event_id == uuid.UUID(event.payload["event_id"])
    assert event.payload["source_record_id"] == str(released_study.id)
    assert event.payload["service_code"] == order.procedure.service.service_code
    assert "unit_price" not in event.payload
    result = consume_pending_charge_outbox(outbox_id=str(event.id))
    assert result["processed"] == 1, result
    assert consume_pending_charge_outbox(outbox_id=str(event.id))["processed"] == 0
    charge = BillingChargeRequest.objects.get(source_module="FR-RAD")
    assert charge.patient_id == order.patient_id
    assert charge.encounter_id == order.encounter_id
    assert charge.service_id == order.procedure.service_id
    assert charge.source_record_id == released_study.id
    assert charge.tariff_id is not None
    assert charge.tariff.service_id == order.procedure.service_id
    assert BillingChargeRequest.objects.filter(source_module="FR-RAD").count() == 1


def test_portal_listing_does_not_renew_old_study_access(released_study):
    patient = released_study.order.patient
    ImagingReport.objects.filter(pk=released_study.pk).update(
        released_at=timezone.now() - timedelta(days=16)
    )
    password = "PortalFixture!2026"
    account = _ensure_patient_account(
        username="study.owner",
        password=password,
        link_patient=patient,
        verify_identity=True,
    )
    client = _login_client(account.username, password, "patient")
    for _ in range(2):
        response = client.get("/api/v1/patient/radiology-reports/")
        assert response.status_code == 200, response.content
        assert response.json()["data"] == []
