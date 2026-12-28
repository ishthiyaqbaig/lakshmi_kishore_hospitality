import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connections, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import Department, DocumentNumberSequence
from apps.appointments.test_queue_checkin import (
    _grant_que_permissions,
    _seed_approved_counters,
    _seed_confirmed_appointment,
)
from apps.appointments.tests import IST_ZONE, _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent
from apps.iam.models import (
    Permission,
    PermissionAction,
    Role,
    RolePermission,
    ScopeType,
)
from apps.integration.models import IntegrationOutbox
from apps.notifications.models import Notification
from apps.opd.models import (
    Encounter,
    FollowUpPlanStatus,
    OpdAdmissionRecommendation,
    OpdFollowUpPlan,
    OpdMedicalCertificate,
    OpdReferral,
    ReferralType,
)
from apps.opd.tests import _create_same_department_peer_doctor, _grant_opd_permissions


def _seed_opd_sequences():
    for doc_type, prefix in (
        ("ENCOUNTER", "ENC"),
        ("OPD_REFERRAL", "REF"),
        ("OPD_ADMISSION_REC", "ADMREC"),
        ("OPD_CERTIFICATE", "CERT"),
    ):
        DocumentNumberSequence.objects.get_or_create(
            document_type=doc_type,
            financial_year="2026-27",
            defaults={
                "prefix": prefix,
                "current_value": 1000,
                "padding_length": 6,
            },
        )


def _setup_in_progress_consultation():
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _grant_opd_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])
    _seed_opd_sequences()
    appt = _seed_confirmed_appointment(fx, hour=9, minute=30)

    rec_client = APIClient()
    _attach_session(rec_client, fx["rec_user"], fx["rec_grant"])
    doc_client = APIClient()
    _attach_session(doc_client, fx["doc_user_1"], fx["doc1_grant"])
    doc2_client = APIClient()
    _attach_session(doc2_client, fx["doc_user_2"], fx["doc2_grant"])

    ci_res = rec_client.post(
        f"/api/v1/appointments/{appt.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"opd-cons-ci-{uuid.uuid4().hex[:8]}",
    )
    assert ci_res.status_code == 200
    enc_id = ci_res.json()["data"]["encounter_id"]
    tok_id = ci_res.json()["data"]["token_id"]

    start_res = doc_client.post(
        f"/api/v1/opd/encounters/{enc_id}/start/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"opd-cons-start-{uuid.uuid4().hex[:8]}",
    )
    assert start_res.status_code == 200
    enc = Encounter.objects.get(id=enc_id)
    return fx, enc, tok_id, rec_client, doc_client, doc2_client


@pytest.mark.django_db
def test_fr_opd_non_deletable_and_db_constraints():
    fx, enc, _, _, _, _ = _setup_in_progress_consultation()
    today = timezone.now().astimezone(IST_ZONE).date()

    referral = OpdReferral.objects.create(
        referral_number="REF-TEST-0001",
        encounter=enc,
        patient=fx["patient_1"],
        referring_doctor=fx["doc_profile_1"],
        referring_department=fx["opd_dept"],
        referral_type=ReferralType.INTERNAL_DEPARTMENT,
        target_department=fx["cardio_dept"],
        reason="Cardiac evaluation",
        created_by=fx["doc_user_1"],
    )
    adm = OpdAdmissionRecommendation.objects.create(
        recommendation_number="ADMREC-TEST-0001",
        encounter=enc,
        patient=fx["patient_1"],
        recommended_by_doctor=fx["doc_profile_1"],
        originating_department=fx["opd_dept"],
        recommended_department=fx["opd_dept"],
        provisional_diagnosis="Acute bronchitis",
        clinical_indication="Persistent hypoxia",
        created_by=fx["doc_user_1"],
    )
    cert = OpdMedicalCertificate.objects.create(
        certificate_number="CERT-TEST-0001",
        encounter=enc,
        patient=fx["patient_1"],
        doctor=fx["doc_profile_1"],
        department=fx["opd_dept"],
        valid_from=today,
        valid_to=today + timedelta(days=2),
        rest_days=3,
        clinical_remarks="Rest advised",
        doctor_name_snapshot=fx["doc_profile_1"].display_name,
        doctor_registration_snapshot=fx["doc_profile_1"].registration_number,
        department_name_snapshot=fx["opd_dept"].name,
        created_by=fx["doc_user_1"],
    )
    fup = OpdFollowUpPlan.objects.create(
        encounter=enc,
        patient=fx["patient_1"],
        doctor=fx["doc_profile_1"],
        department=fx["opd_dept"],
        follow_up_date=today + timedelta(days=5),
        follow_up_department=fx["opd_dept"],
        instructions="Review with reports",
        status=FollowUpPlanStatus.SCHEDULED,
        created_by=fx["doc_user_1"],
    )

    for obj, qs in (
        (referral, OpdReferral.objects.all()),
        (adm, OpdAdmissionRecommendation.objects.all()),
        (cert, OpdMedicalCertificate.objects.all()),
        (fup, OpdFollowUpPlan.objects.all()),
    ):
        with pytest.raises(PermissionError):
            obj.delete()
        with pytest.raises(PermissionError):
            qs.delete()

    with pytest.raises(IntegrityError), transaction.atomic():
        OpdMedicalCertificate.objects.create(
            certificate_number="CERT-BAD-RANGE",
            encounter=enc,
            patient=fx["patient_1"],
            doctor=fx["doc_profile_1"],
            department=fx["opd_dept"],
            valid_from=today + timedelta(days=3),
            valid_to=today,
            clinical_remarks="Invalid range",
            doctor_name_snapshot=fx["doc_profile_1"].display_name,
            doctor_registration_snapshot=fx["doc_profile_1"].registration_number,
            department_name_snapshot=fx["opd_dept"].name,
            created_by=fx["doc_user_1"],
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        OpdAdmissionRecommendation.objects.create(
            recommendation_number="ADMREC-DUP-0002",
            encounter=enc,
            patient=fx["patient_1"],
            recommended_by_doctor=fx["doc_profile_1"],
            originating_department=fx["opd_dept"],
            recommended_department=fx["opd_dept"],
            provisional_diagnosis="Duplicate active check",
            clinical_indication="Should fail unique active index",
            created_by=fx["doc_user_1"],
        )


@pytest.mark.django_db
def test_fr_opd_referral_workflow_validation_idempotency_rbac_and_acknowledge():
    fx, enc, _, rec_client, doc_client, doc2_client = _setup_in_progress_consultation()
    peer_user, _, peer_grant, _ = _create_same_department_peer_doctor(fx)
    peer_client = APIClient()
    _attach_session(peer_client, peer_user, peer_grant)

    from apps.administration.models import Department, HospitalProfile

    other_hospital = HospitalProfile.objects.create(
        hospital_code=f"OTHER-{uuid.uuid4().hex[:8]}",
        hospital_name="Other Test Hospital",
        is_active=True,
    )
    foreign_department = Department.objects.create(
        hospital=other_hospital,
        code=f"OTHER-OPD-{uuid.uuid4().hex[:6]}",
        name="External Hospital Medicine",
        is_clinical=True,
        allows_appointments=True,
        is_active=True,
    )

    # Validation: self-referral rejected
    self_res = doc_client.post(
        f"/api/v1/opd/encounters/{enc.id}/referrals/",
        data={
            "referral_type": "internal_doctor",
            "target_doctor_id": str(fx["doc_profile_1"].id),
            "target_department_id": str(fx["opd_dept"].id),
            "urgency": "routine",
            "reason": "Self referral attempt",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="ref-self-1",
    )
    assert self_res.status_code == 400

    # External without specialist or facility rejected
    ext_bad = doc_client.post(
        f"/api/v1/opd/encounters/{enc.id}/referrals/",
        data={
            "referral_type": "external",
            "urgency": "routine",
            "reason": "Missing external target",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="ref-ext-bad-1",
    )
    assert ext_bad.status_code == 400

    # Create internal doctor referral to doc_profile_2 with Idempotency-Key
    payload = {
        "referral_type": "internal_doctor",
        "target_department_id": str(fx["cardio_dept"].id),
        "target_doctor_id": str(fx["doc_profile_2"].id),
        "urgency": "urgent",
        "reason": "Evaluate persistent chest pain",
        "clinical_summary": "ECG mildly abnormal",
    }
    res1 = doc_client.post(
        f"/api/v1/opd/encounters/{enc.id}/referrals/",
        data=payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="ref-create-key-1",
    )
    assert res1.status_code == 201
    ref_data = res1.json()["data"]
    ref_id = ref_data["id"]
    assert ref_data["referral_number"].startswith("REF-")
    assert ref_data["status"] == "active"

    # Idempotent replay + payload mismatch
    res_replay = doc_client.post(
        f"/api/v1/opd/encounters/{enc.id}/referrals/",
        data=payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="ref-create-key-1",
    )
    assert res_replay.status_code == 200
    assert res_replay.json()["data"]["id"] == ref_id

    res_mismatch = doc_client.post(
        f"/api/v1/opd/encounters/{enc.id}/referrals/",
        data={**payload, "reason": "Tampered reason"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="ref-create-key-1",
    )
    assert res_mismatch.status_code == 409

    # Outbox + Notification + Audit created
    assert IntegrationOutbox.objects.filter(
        event_type="opd.referral.created.v1", aggregate_id=ref_id
    ).exists()
    assert Notification.objects.filter(
        recipient_user=fx["doc_user_2"], event_type="opd.referral", resource_id=ref_id
    ).exists()
    assert AuditEvent.objects.filter(
        module_code="FR-OPD", resource_type="OpdReferral", resource_id=ref_id
    ).exists()

    # RBAC: same-dept peer or reception cannot acknowledge; target doctor can
    assert (
        peer_client.post(
            f"/api/v1/opd/referrals/{ref_id}/acknowledge/",
            data={"status": "accepted", "note": "Unauthorized"},
            format="json",
        ).status_code
        == 403
    )
    assert (
        rec_client.post(
            f"/api/v1/opd/referrals/{ref_id}/acknowledge/",
            data={"status": "accepted"},
            format="json",
        ).status_code
        == 403
    )

    ack_res = doc2_client.post(
        f"/api/v1/opd/referrals/{ref_id}/acknowledge/",
        data={"status": "accepted", "note": "Will see patient today"},
        format="json",
    )
    assert ack_res.status_code == 200
    assert ack_res.json()["data"]["status"] == "accepted"

    # Cannot cancel after acknowledgement
    assert (
        doc_client.post(
            f"/api/v1/opd/referrals/{ref_id}/cancel/",
            data={"reason": "Too late"},
            format="json",
        ).status_code
        == 409
    )

    # Create internal department referral and cancel it cleanly
    res2 = doc_client.post(
        f"/api/v1/opd/encounters/{enc.id}/referrals/",
        data={
            "referral_type": "internal_department",
            "target_department_id": str(fx["cardio_dept"].id),
            "urgency": "routine",
            "reason": "Routine clearance",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="ref-create-key-2",
    )
    assert res2.status_code == 201
    ref2_id = res2.json()["data"]["id"]

    cancel_res = doc_client.post(
        f"/api/v1/opd/referrals/{ref2_id}/cancel/",
        data={"reason": "Entered wrong specialty"},
        format="json",
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["data"]["status"] == "cancelled"
    assert cancel_res.json()["data"]["cancel_reason"] == "Entered wrong specialty"

    # List incoming/outgoing targets
    targets_res = doc_client.get("/api/v1/opd/referral-targets/")
    assert targets_res.status_code == 200
    assert foreign_department.id not in {
        uuid.UUID(item["id"]) for item in targets_res.json()["data"]["departments"]
    }

    cross_hospital_referral = doc_client.post(
        f"/api/v1/opd/encounters/{enc.id}/referrals/",
        data={
            "referral_type": "internal_department",
            "target_department_id": str(foreign_department.id),
            "reason": "Cross-hospital referral must be denied",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="ref-cross-hospital-1",
    )
    assert cross_hospital_referral.status_code == 403
    assert AuditEvent.objects.filter(
        action="auth.permission_denied",
        resource_id=foreign_department.id,
        reason="cross_hospital_clinical_target",
    ).exists()
    inc_res = doc2_client.get("/api/v1/opd/referrals/?direction=incoming")
    assert inc_res.status_code == 200
    assert any(r["id"] == ref_id for r in inc_res.json()["data"])


@pytest.mark.django_db(transaction=True)
def test_fr_opd_admission_recommendation_concurrency_and_handoff():
    fx, enc, _, rec_client, doc_client, doc2_client = _setup_in_progress_consultation()

    from apps.administration.models import Department, HospitalProfile

    other_hospital = HospitalProfile.objects.create(
        hospital_code=f"OTHER-{uuid.uuid4().hex[:8]}",
        hospital_name="Other Test Hospital",
        is_active=True,
    )
    foreign_department = Department.objects.create(
        hospital=other_hospital,
        code=f"OTHER-OPD-{uuid.uuid4().hex[:6]}",
        name="External Hospital Medicine",
        is_clinical=True,
        allows_appointments=True,
        is_active=True,
    )

    # Cross-doctor / reception denied creating admission advice
    assert (
        doc2_client.post(
            f"/api/v1/opd/encounters/{enc.id}/admission-recommendation/",
            data={
                "recommended_department_id": str(fx["opd_dept"].id),
                "provisional_diagnosis": "Unauth",
                "clinical_indication": "Unauth",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="adm-unauth-1",
        ).status_code
        == 403
    )
    assert rec_client.get(f"/api/v1/opd/encounters/{enc.id}/admission-recommendation/").status_code == 403
    cross_hospital_admission = doc_client.post(
        f"/api/v1/opd/encounters/{enc.id}/admission-recommendation/",
        data={
            "recommended_department_id": str(foreign_department.id),
            "provisional_diagnosis": "Cross-hospital test",
            "clinical_indication": "Must not create an external hospital admission",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="adm-cross-hospital-1",
    )
    assert cross_hospital_admission.status_code == 403
    assert AuditEvent.objects.filter(
        action="auth.permission_denied",
        resource_id=foreign_department.id,
        reason="cross_hospital_clinical_target",
    ).exists()

    # Concurrency test: 3 simultaneous requests -> strictly 1 created, 2 rejected with 409
    def _worker(idx: int) -> int:
        client = APIClient()
        _attach_session(client, fx["doc_user_1"], fx["doc1_grant"])
        try:
            resp = client.post(
                f"/api/v1/opd/encounters/{enc.id}/admission-recommendation/",
                data={
                    "recommended_department_id": str(fx["opd_dept"].id),
                    "admission_type": "urgent",
                    "preferred_ward_type": "general",
                    "provisional_diagnosis": f"Severe dengue #{idx}",
                    "clinical_indication": "Thrombocytopenia and persistent vomiting",
                    "estimated_length_of_stay_days": 3,
                    "isolation_required": False,
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"adm-conc-{idx}-{uuid.uuid4().hex[:6]}",
            )
            return resp.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=3) as pool:
        statuses = list(pool.map(_worker, [1, 2, 3]))

    assert sorted(statuses) == [201, 409, 409]
    active_recs = OpdAdmissionRecommendation.objects.filter(
        encounter=enc, status="recommended"
    )
    assert active_recs.count() == 1
    adm_obj = active_recs.first()

    # IPD handoff outbox event & Reception notification emitted
    assert IntegrationOutbox.objects.filter(
        event_type="opd.admission_recommended.v1", aggregate_id=str(adm_obj.id)
    ).exists()
    assert Notification.objects.filter(
        recipient_user=fx["rec_user"],
        event_type="opd.admission_recommended",
        resource_id=adm_obj.id,
    ).exists()

    # Cancel recommendation then re-issue cleanly
    cancel_res = doc_client.post(
        f"/api/v1/opd/admission-recommendations/{adm_obj.id}/cancel/",
        data={"reason": "Patient stabilized on IV fluids"},
        format="json",
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["data"]["status"] == "cancelled"

    reissue_res = doc_client.post(
        f"/api/v1/opd/encounters/{enc.id}/admission-recommendation/",
        data={
            "recommended_department_id": str(fx["cardio_dept"].id),
            "admission_type": "elective",
            "preferred_ward_type": "semi_private",
            "provisional_diagnosis": "Re-evaluated cardiac monitoring",
            "clinical_indication": "Telemetry observation",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="adm-reissue-key-1",
    )
    assert reissue_res.status_code == 201
    reissue_id = reissue_res.json()["data"]["id"]

    # Idempotency replay on re-issued recommendation
    replay_res = doc_client.post(
        f"/api/v1/opd/encounters/{enc.id}/admission-recommendation/",
        data={
            "recommended_department_id": str(fx["cardio_dept"].id),
            "admission_type": "elective",
            "preferred_ward_type": "semi_private",
            "provisional_diagnosis": "Re-evaluated cardiac monitoring",
            "clinical_indication": "Telemetry observation",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="adm-reissue-key-1",
    )
    assert replay_res.status_code == 200
    assert replay_res.json()["data"]["id"] == reissue_id


@pytest.mark.django_db
def test_admission_recommendation_persists_department_and_outbox_contract():
    fx, enc, _, _, doc_client, _ = _setup_in_progress_consultation()
    cardio = fx["cardio_dept"]
    inactive_department = Department.objects.create(
        hospital=fx["hospital"],
        code=f"INACTIVE-{uuid.uuid4().hex[:6]}",
        name="Inactive clinical department",
        is_clinical=True,
        allows_appointments=True,
        is_active=False,
    )
    endpoint = f"/api/v1/opd/encounters/{enc.id}/admission-recommendation/"

    inactive_response = doc_client.post(
        endpoint,
        data={
            "recommended_department_id": str(inactive_department.id),
            "provisional_diagnosis": "Synthetic inactive department check",
            "clinical_indication": "Must not persist",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="opd-adm-inactive-dept",
    )
    assert inactive_response.status_code == 404
    assert not OpdAdmissionRecommendation.objects.filter(encounter=enc).exists()

    request_data = {
        "recommended_department_id": str(cardio.id),
        "admission_type": "elective",
        "preferred_ward_type": "general",
        "provisional_diagnosis": "Synthetic admission recommendation",
        "clinical_indication": "Synthetic monitored inpatient assessment",
    }
    created = doc_client.post(
        endpoint,
        data=request_data,
        format="json",
        HTTP_IDEMPOTENCY_KEY="opd-adm-dept-persist-1",
    )
    assert created.status_code == 201
    payload = created.json()["data"]
    recommendation = OpdAdmissionRecommendation.objects.get(id=payload["id"])
    outbox = IntegrationOutbox.objects.get(
        event_type="opd.admission_recommended.v1",
        aggregate_id=recommendation.id,
    )

    assert recommendation.recommended_department_id == cardio.id
    assert payload["recommended_department_id"] == str(cardio.id)
    assert payload["recommended_department_name"] == cardio.name
    assert payload["recommendation_number"] == recommendation.recommendation_number
    assert payload["status"] == recommendation.status == "recommended"
    assert outbox.payload["recommendation_id"] == str(recommendation.id)
    assert outbox.payload["recommendation_number"] == recommendation.recommendation_number
    assert outbox.payload["recommended_department_id"] == str(cardio.id)

    replay = doc_client.post(
        endpoint,
        data=request_data,
        format="json",
        HTTP_IDEMPOTENCY_KEY="opd-adm-dept-persist-1",
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["id"] == payload["id"]
    assert OpdAdmissionRecommendation.objects.filter(encounter=enc).count() == 1

    duplicate = doc_client.post(
        endpoint,
        data=request_data,
        format="json",
        HTTP_IDEMPOTENCY_KEY="opd-adm-dept-duplicate-1",
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "DUPLICATE_ACTIVE_ADMISSION_RECOMMENDATION"
    assert OpdAdmissionRecommendation.objects.filter(encounter=enc).count() == 1

    listed = doc_client.get(endpoint)
    assert listed.status_code == 200
    listed_rows = listed.json()["data"]
    assert len(listed_rows) == 1
    assert listed_rows[0]["id"] == payload["id"]
    assert listed_rows[0]["recommendation_number"] == recommendation.recommendation_number
    assert listed_rows[0]["recommended_department_id"] == str(cardio.id)
    assert listed_rows[0]["status"] == "recommended"


@pytest.mark.django_db
def test_ipd_acknowledgment_updates_same_opd_recommendation_status():
    from apps.ipd.tests import _setup_ipd_env

    env = _setup_ipd_env()
    _grant_opd_permissions()
    fx = env
    doctor = APIClient()
    _attach_session(doctor, fx["doc_user_1"], fx["doc1_grant"])
    encounter = fx["opd_enc"]
    recommendation = fx["adm_rec"]

    cancelled = doctor.post(
        f"/api/v1/opd/admission-recommendations/{recommendation.id}/cancel/",
        data={"reason": "Replace fixture with API-created recommendation"},
        format="json",
    )
    assert cancelled.status_code == 200

    created = doctor.post(
        f"/api/v1/opd/encounters/{encounter.id}/admission-recommendation/",
        data={
            "recommended_department_id": str(fx["opd_dept"].id),
            "admission_type": "urgent",
            "preferred_ward_type": "general",
            "provisional_diagnosis": "Synthetic API-created recommendation",
            "clinical_indication": "Verify IPD acknowledgment status handoff",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="opd-ipd-ack-same-record-1",
    )
    assert created.status_code == 201
    recommendation_id = created.json()["data"]["id"]

    # Use the existing authorized IPD reception contract and fixture grant.
    acknowledged = fx["rec_client"].post(
        f"/api/v1/ipd/recommendations/{recommendation_id}/acknowledge/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY="ipd-ack-opd-created-recommendation-1",
    )
    assert acknowledged.status_code == 200
    assert acknowledged.json()["data"]["id"] == recommendation_id
    assert acknowledged.json()["data"]["status"] == "ipd_acknowledged"

    refreshed = doctor.get(
        f"/api/v1/opd/encounters/{encounter.id}/admission-recommendation/"
    )
    assert refreshed.status_code == 200
    rows = refreshed.json()["data"]
    assert len(rows) == 2  # cancelled original fixture plus new recommendation
    updated = next(row for row in rows if row["id"] == recommendation_id)
    assert updated["status"] == "ipd_acknowledged"
    assert OpdAdmissionRecommendation.objects.get(id=recommendation_id).status == "ipd_acknowledged"


@pytest.mark.django_db
def test_fr_opd_medical_certificate_pdf_watermark_and_rbac():
    fx, enc, _, rec_client, doc_client, doc2_client = _setup_in_progress_consultation()
    today = timezone.now().astimezone(IST_ZONE).date()

    # Invalid date range rejected
    bad_res = doc_client.post(
        f"/api/v1/opd/encounters/{enc.id}/certificates/",
        data={
            "certificate_type": "sick_leave",
            "valid_from": str(today + timedelta(days=4)),
            "valid_to": str(today),
            "clinical_remarks": "Invalid dates",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="cert-bad-1",
    )
    assert bad_res.status_code == 400

    # Valid certificate creation
    res = doc_client.post(
        f"/api/v1/opd/encounters/{enc.id}/certificates/",
        data={
            "certificate_type": "sick_leave",
            "valid_from": str(today),
            "valid_to": str(today + timedelta(days=2)),
            "rest_days": 3,
            "clinical_remarks": "Viral fever; advised 3 days rest.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="cert-ok-1",
    )
    assert res.status_code == 201
    cert_data = res.json()["data"]
    cert_id = cert_data["id"]
    assert cert_data["certificate_number"].startswith("CERT-")
    assert cert_data["doctor_registration_snapshot"] == fx["doc_profile_1"].registration_number
    assert cert_data["department_name_snapshot"] == fx["opd_dept"].name

    # Idempotency replay
    replay = doc_client.post(
        f"/api/v1/opd/encounters/{enc.id}/certificates/",
        data={
            "certificate_type": "sick_leave",
            "valid_from": str(today),
            "valid_to": str(today + timedelta(days=2)),
            "rest_days": 3,
            "clinical_remarks": "Viral fever; advised 3 days rest.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="cert-ok-1",
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["id"] == cert_id

    # PDF generation + headers + AuditEvent + RBAC
    assert doc2_client.get(f"/api/v1/opd/certificates/{cert_id}/pdf/").status_code == 403
    assert rec_client.get(f"/api/v1/opd/certificates/{cert_id}/pdf/").status_code == 403

    pdf_res = doc_client.get(f"/api/v1/opd/certificates/{cert_id}/pdf/")
    assert pdf_res.status_code == 200
    assert pdf_res["Content-Type"].startswith("application/pdf")
    assert pdf_res["Cache-Control"] == "private, no-store"
    assert pdf_res.content.startswith(b"%PDF-")
    assert AuditEvent.objects.filter(
        module_code="FR-OPD",
        resource_type="OpdMedicalCertificate",
        resource_id=cert_id,
    ).count() >= 2

    # Cancel certificate -> PDF still renders cleanly (with CANCELLED watermark)
    cancel_res = doc_client.post(
        f"/api/v1/opd/certificates/{cert_id}/cancel/",
        data={"reason": "Typographical date error"},
        format="json",
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["data"]["status"] == "cancelled"

    cancelled_pdf = doc_client.get(f"/api/v1/opd/certificates/{cert_id}/pdf/")
    assert cancelled_pdf.status_code == 200
    assert cancelled_pdf.content.startswith(b"%PDF-")


@pytest.mark.django_db
def test_fr_opd_structured_follow_up_and_summary_pdf_integration():
    fx, enc, _, rec_client, doc_client, doc2_client = _setup_in_progress_consultation()
    today = timezone.now().astimezone(IST_ZONE).date()
    enc.follow_up = "Carry forward this free-text clinical instruction."
    enc.save(update_fields=["follow_up"])

    from apps.administration.models import Department, HospitalProfile

    other_hospital = HospitalProfile.objects.create(
        hospital_code=f"OTHER-{uuid.uuid4().hex[:8]}",
        hospital_name="Other Test Hospital",
        is_active=True,
    )
    foreign_department = Department.objects.create(
        hospital=other_hospital,
        code=f"OTHER-OPD-{uuid.uuid4().hex[:6]}",
        name="External Hospital Medicine",
        is_clinical=True,
        allows_appointments=True,
        is_active=True,
    )

    # Reject past follow-up date
    past_res = doc_client.put(
        f"/api/v1/opd/encounters/{enc.id}/follow-up-plan/",
        data={
            "follow_up_date": str(today - timedelta(days=1)),
            "instructions": "Invalid past date",
        },
        format="json",
    )
    assert past_res.status_code == 400

    # Save valid structured follow-up plan and verify Encounter.follow_up sync
    fup_date = today + timedelta(days=7)
    ok_res = doc_client.put(
        f"/api/v1/opd/encounters/{enc.id}/follow-up-plan/",
        data={
            "follow_up_date": str(fup_date),
            "follow_up_department_id": str(fx["opd_dept"].id),
            "instructions": "Repeat CBC and review after 7 days",
            "warning_signs": "High fever > 102 F or dizziness",
        },
        format="json",
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["data"]["follow_up_date"] == str(fup_date)
    enc.refresh_from_db()
    assert str(fup_date) in enc.follow_up
    assert "Repeat CBC" in enc.follow_up
    assert "Carry forward this free-text clinical instruction." in enc.follow_up

    cross_hospital_follow_up = doc_client.put(
        f"/api/v1/opd/encounters/{enc.id}/follow-up-plan/",
        data={
            "follow_up_date": str(today + timedelta(days=8)),
            "follow_up_department_id": str(foreign_department.id),
            "instructions": "Cross-hospital follow-up must be denied",
        },
        format="json",
    )
    assert cross_hospital_follow_up.status_code == 403
    assert AuditEvent.objects.filter(
        action="auth.permission_denied",
        resource_id=foreign_department.id,
        reason="cross_hospital_clinical_target",
    ).exists()

    update_res = doc_client.put(
        f"/api/v1/opd/encounters/{enc.id}/follow-up-plan/",
        data={
            "follow_up_date": str(today + timedelta(days=8)),
            "follow_up_department_id": str(fx["opd_dept"].id),
            "instructions": "Review after eight days",
            "warning_signs": "Return if symptoms worsen",
        },
        format="json",
    )
    assert update_res.status_code == 200
    enc.refresh_from_db()
    assert enc.follow_up.count("Carry forward this free-text clinical instruction.") == 1
    assert "Review after eight days" in enc.follow_up

    # Cross-doctor & reception blocked from Summary PDF
    assert doc2_client.get(f"/api/v1/opd/encounters/{enc.id}/summary-pdf/").status_code == 403
    assert rec_client.get(f"/api/v1/opd/encounters/{enc.id}/summary-pdf/").status_code == 403

    # Download Summary PDF during in_progress & verify binary + AuditEvent
    from apps.opd.pdf import render_consultation_summary_pdf

    direct_pdf = render_consultation_summary_pdf(Encounter.objects.get(id=enc.id))
    assert direct_pdf.startswith(b"%PDF-")

    pdf_res = doc_client.get(f"/api/v1/opd/encounters/{enc.id}/summary-pdf/")
    assert pdf_res.status_code == 200, pdf_res.content
    assert pdf_res["Content-Type"].startswith("application/pdf")
    assert pdf_res["Cache-Control"] == "private, no-store"
    assert pdf_res.content.startswith(b"%PDF-")
    assert AuditEvent.objects.filter(
        module_code="FR-OPD",
        resource_type="Encounter",
        resource_id=str(enc.id),
    ).exists()

    # Complete encounter -> mutation endpoints blocked with 409, read/PDF endpoints succeed
    complete_res = doc_client.post(
        f"/api/v1/opd/encounters/{enc.id}/complete/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY="opd-cons-complete-1",
    )
    assert complete_res.status_code == 200

    assert (
        doc_client.put(
            f"/api/v1/opd/encounters/{enc.id}/follow-up-plan/",
            data={
                "follow_up_date": str(today + timedelta(days=10)),
                "instructions": "Should be blocked post-completion",
            },
            format="json",
        ).status_code
        == 409
    )
    assert (
        doc_client.post(
            f"/api/v1/opd/encounters/{enc.id}/certificates/",
            data={
                "certificate_type": "attendance",
                "valid_from": str(today),
                "clinical_remarks": "Post-complete blocked",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="cert-post-comp",
        ).status_code
        == 409
    )
    assert doc_client.get(f"/api/v1/opd/encounters/{enc.id}/summary-pdf/").status_code == 200


@pytest.mark.django_db
@override_settings(DEBUG=True)
def test_fr_opd_seed_demo_provisions_sequences_and_doctor_lab_permissions(monkeypatch):
    monkeypatch.setenv("NEXTCARE_DEMO_USER_PASSWORD", "NextCare-Test-Seed#2026")
    call_command("seed_demo")
    r03 = Role.objects.get(code="R-03")
    for doc_type in ("OPD_REFERRAL", "OPD_ADMISSION_REC", "OPD_CERTIFICATE"):
        assert DocumentNumberSequence.objects.filter(document_type=doc_type).exists()

    expected_lab_perms = [
        ("lab_test", PermissionAction.VIEW),
        ("lab_order", PermissionAction.VIEW),
        ("lab_order", PermissionAction.CREATE),
        ("lab_order", PermissionAction.CANCEL),
        ("lab_report", PermissionAction.VIEW),
        ("lab_critical", PermissionAction.VIEW),
        ("lab_critical", PermissionAction.UPDATE),
    ]
    for resource_code, action in expected_lab_perms:
        perm = Permission.objects.get(
            module_code="FR-LAB", resource_code=resource_code, action=action
        )
        assert RolePermission.objects.filter(
            role=r03, permission=perm, scope_type=ScopeType.DEPARTMENT
        ).exists()
