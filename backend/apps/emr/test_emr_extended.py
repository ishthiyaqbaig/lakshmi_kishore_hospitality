from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.appointments.tests import IST_ZONE, _attach_session
from apps.audit.models import AuditEvent
from apps.emr.tests import _grant_emr_permissions
from apps.notifications.test_b_producers import _create_nurse_in_department
from apps.opd.test_opd_consultation import _setup_in_progress_consultation
from apps.opd.tests import _create_same_department_peer_doctor
from apps.patients.test_portal import _ensure_patient_account, _login_client


@pytest.mark.django_db
def test_emr_finalize_draft_note_idempotency_conflict_and_rbac():
    fx, enc, _, _, doc_client, doc2_client = _setup_in_progress_consultation()
    _grant_emr_permissions()
    nurse_user, nurse_grant = _create_nurse_in_department(fx, fx["opd_dept"])
    nurse_client = APIClient()
    _attach_session(nurse_client, nurse_user, nurse_grant)

    peer_user, _, peer_grant, _ = _create_same_department_peer_doctor(fx)
    peer_client = APIClient()
    _attach_session(peer_client, peer_user, peer_grant)

    create_res = doc_client.post(
        f"/api/v1/emr/encounters/{enc.id}/notes/",
        data={
            "note_type": "discharge",
            "note_status": "draft",
            "content": {
                "subjective": "Recovering well after antipyretics",
                "plan": "Discharge with oral hydration",
            },
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="emr-draft-disc-1",
    )
    assert create_res.status_code == 201
    note_id = create_res.json()["data"]["id"]
    assert create_res.json()["data"]["note_status"] == "draft"

    # Nurse (R-04) and peer/other-dept doctors (R-03) denied finalizing draft clinical note
    assert (
        nurse_client.post(
            f"/api/v1/emr/notes/{note_id}/finalize/",
            data={},
            format="json",
            HTTP_IDEMPOTENCY_KEY="emr-fin-nurse-1",
        ).status_code
        == 403
    )
    assert (
        peer_client.post(
            f"/api/v1/emr/notes/{note_id}/finalize/",
            data={},
            format="json",
            HTTP_IDEMPOTENCY_KEY="emr-fin-peer-1",
        ).status_code
        == 403
    )
    assert (
        doc2_client.post(
            f"/api/v1/emr/notes/{note_id}/finalize/",
            data={},
            format="json",
            HTTP_IDEMPOTENCY_KEY="emr-fin-doc2-1",
        ).status_code
        == 403
    )

    # Stale expected_version returns 409 VERSION_CONFLICT
    conflict_res = doc_client.post(
        f"/api/v1/emr/notes/{note_id}/finalize/",
        data={"expected_version": 99},
        format="json",
        HTTP_IDEMPOTENCY_KEY="emr-fin-stale-1",
    )
    assert conflict_res.status_code == 409

    # Valid finalize succeeds, locks versions as final, supports idempotent replay
    fin_res = doc_client.post(
        f"/api/v1/emr/notes/{note_id}/finalize/",
        data={"expected_version": 1},
        format="json",
        HTTP_IDEMPOTENCY_KEY="emr-fin-ok-1",
    )
    assert fin_res.status_code == 200
    fin_data = fin_res.json()["data"]
    assert fin_data["note_status"] == "final"
    assert fin_data["versions"][0]["approval_status"] == "final"
    assert fin_data["finalized_by_id"] == str(fx["doc_user_1"].id)

    replay_res = doc_client.post(
        f"/api/v1/emr/notes/{note_id}/finalize/",
        data={"expected_version": 1},
        format="json",
        HTTP_IDEMPOTENCY_KEY="emr-fin-ok-1",
    )
    assert replay_res.status_code == 200
    assert replay_res.json()["data"]["version"] == fin_data["version"]

    # Re-finalizing with new idempotency key rejects with 409 INVALID_NOTE_TRANSITION
    twice_res = doc_client.post(
        f"/api/v1/emr/notes/{note_id}/finalize/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY="emr-fin-twice-1",
    )
    assert twice_res.status_code == 409

    assert AuditEvent.objects.filter(
        module_code="FR-EMR",
        action="emr.clinical_note.finalized",
        resource_id=note_id,
    ).exists()


@pytest.mark.django_db
def test_emr_discharge_summary_clinical_record_pdfs_and_opd_timeline_integration():
    fx, enc, _, rec_client, doc_client, doc2_client = _setup_in_progress_consultation()
    _grant_emr_permissions()

    opd_nurse, opd_nurse_grant = _create_nurse_in_department(fx, fx["opd_dept"])
    opd_nurse_client = APIClient()
    _attach_session(opd_nurse_client, opd_nurse, opd_nurse_grant)

    cardio_nurse, cardio_nurse_grant = _create_nurse_in_department(fx, fx["cardio_dept"])
    cardio_nurse_client = APIClient()
    _attach_session(cardio_nurse_client, cardio_nurse, cardio_nurse_grant)

    today = timezone.now().astimezone(IST_ZONE).date()

    # Seed allergies, diagnosis, discharge note, follow-up plan, referral, admission advice, certificate
    assert (
        doc_client.post(
            f"/api/v1/emr/patients/{fx['patient_1'].id}/allergies/",
            data={"encounter_id": str(enc.id), "substance": "Penicillin", "severity": "high"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="emr-alg-1",
        ).status_code
        == 201
    )
    assert (
        doc_client.post(
            f"/api/v1/emr/encounters/{enc.id}/diagnoses/",
            data={
                "code_system": "ICD-10",
                "diagnosis_code": "A90",
                "diagnosis_text": "Dengue fever without warning signs",
                "diagnosis_type": "final",
                "is_primary": True,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="emr-diag-1",
        ).status_code
        == 201
    )
    assert (
        doc_client.post(
            f"/api/v1/emr/encounters/{enc.id}/notes/",
            data={
                "note_type": "discharge",
                "note_status": "final",
                "content": {
                    "subjective": "Fever resolved after 48h",
                    "assessment": "Stable platelet recovery",
                    "plan": "Hydration and CBC recheck",
                },
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="emr-disc-final-1",
        ).status_code
        == 201
    )
    assert (
        doc_client.put(
            f"/api/v1/opd/encounters/{enc.id}/follow-up-plan/",
            data={
                "follow_up_date": str(today + timedelta(days=5)),
                "follow_up_department_id": str(fx["opd_dept"].id),
                "instructions": "Repeat CBC and review platelets",
                "warning_signs": "Bleeding gums or persistent vomiting",
            },
            format="json",
        ).status_code
        == 200
    )
    assert (
        doc_client.post(
            f"/api/v1/opd/encounters/{enc.id}/referrals/",
            data={
                "referral_type": "internal_department",
                "target_department_id": str(fx["cardio_dept"].id),
                "urgency": "routine",
                "reason": "Baseline cardiac clearance",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="emr-ref-1",
        ).status_code
        == 201
    )
    assert (
        doc_client.post(
            f"/api/v1/opd/encounters/{enc.id}/admission-recommendation/",
            data={
                "recommended_department_id": str(fx["opd_dept"].id),
                "admission_type": "elective",
                "preferred_ward_type": "general",
                "provisional_diagnosis": "Observation for dengue",
                "clinical_indication": "Serial platelet monitoring",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="emr-adm-1",
        ).status_code
        == 201
    )
    assert (
        doc_client.post(
            f"/api/v1/opd/encounters/{enc.id}/certificates/",
            data={
                "certificate_type": "sick_leave",
                "valid_from": str(today),
                "valid_to": str(today + timedelta(days=2)),
                "rest_days": 3,
                "clinical_remarks": "Advised 3 days rest",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="emr-cert-1",
        ).status_code
        == 201
    )

    # Timeline includes integrated OPD clinical documents
    tl_res = doc_client.get(f"/api/v1/emr/patients/{fx['patient_1'].id}/timeline/")
    assert tl_res.status_code == 200
    tl = tl_res.json()["data"]
    assert tl["opd_documents_integration"]["integration_status"] == "integrated"
    assert len(tl["follow_up_history"]) == 1
    assert tl["follow_up_history"][0]["warning_signs"] == "Bleeding gums or persistent vomiting"
    assert len(tl["referrals"]) == 1
    assert len(tl["admission_recommendations"]) == 1
    assert len(tl["medical_certificates"]) == 1

    # Discharge Summary PDF & Clinical Record PDF allowed for assigned R-03 and in-dept R-04
    for client in (doc_client, opd_nurse_client):
        disc_pdf = client.get(f"/api/v1/emr/encounters/{enc.id}/discharge-summary-pdf/")
        assert disc_pdf.status_code == 200
        assert disc_pdf["Content-Type"].startswith("application/pdf")
        assert disc_pdf["Cache-Control"] == "private, no-store"
        assert disc_pdf.content.startswith(b"%PDF-")

        rec_pdf = client.get(f"/api/v1/emr/patients/{fx['patient_1'].id}/clinical-record-pdf/")
        assert rec_pdf.status_code == 200
        assert rec_pdf["Content-Type"].startswith("application/pdf")
        assert rec_pdf["Cache-Control"] == "private, no-store"
        assert rec_pdf.content.startswith(b"%PDF-")

    # Cross-department R-03, cross-department R-04, and Receptionist R-05 blocked (403)
    for denied in (doc2_client, cardio_nurse_client, rec_client):
        assert denied.get(f"/api/v1/emr/encounters/{enc.id}/discharge-summary-pdf/").status_code == 403
        assert denied.get(f"/api/v1/emr/patients/{fx['patient_1'].id}/clinical-record-pdf/").status_code == 403

    assert AuditEvent.objects.filter(
        module_code="FR-EMR", action="emr.discharge_summary_pdf.downloaded"
    ).exists()
    assert AuditEvent.objects.filter(
        module_code="FR-EMR", action="emr.clinical_record_pdf.downloaded"
    ).exists()


@pytest.mark.django_db
def test_emr_patient_workspace_finalized_only_isolation_and_pdfs():
    fx, enc, _, _, doc_client, _ = _setup_in_progress_consultation()
    _grant_emr_permissions()
    today = timezone.now().astimezone(IST_ZONE).date()

    patient_pw = "PatPortal#Emr2026"
    _ensure_patient_account(
        username="emr.pat.one",
        password=patient_pw,
        link_patient=fx["patient_1"],
        verify_identity=True,
    )
    _ensure_patient_account(
        username="emr.pat.two",
        password=patient_pw,
        link_patient=fx["patient_2"],
        verify_identity=True,
    )
    pat1_client = _login_client("emr.pat.one", patient_pw, "patient")
    pat2_client = _login_client("emr.pat.two", patient_pw, "patient")

    # Add allergy, diagnosis, one draft note, one final discharge note, follow-up plan, certificate
    assert (
        doc_client.post(
            f"/api/v1/emr/patients/{fx['patient_1'].id}/allergies/",
            data={"encounter_id": str(enc.id), "substance": "Aspirin", "severity": "moderate"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="pat-alg-1",
        ).status_code
        == 201
    )
    assert (
        doc_client.post(
            f"/api/v1/emr/encounters/{enc.id}/diagnoses/",
            data={"diagnosis_text": "Acute viral fever", "diagnosis_type": "final", "is_primary": True},
            format="json",
            HTTP_IDEMPOTENCY_KEY="pat-diag-1",
        ).status_code
        == 201
    )
    draft_note_res = doc_client.post(
        f"/api/v1/emr/encounters/{enc.id}/notes/",
        data={
            "note_type": "progress",
            "note_status": "draft",
            "content": {"subjective": "Unfinalized working draft"},
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="pat-draft-note-1",
    )
    assert draft_note_res.status_code == 201

    assert (
        doc_client.post(
            f"/api/v1/emr/encounters/{enc.id}/notes/",
            data={
                "note_type": "discharge",
                "note_status": "final",
                "content": {"assessment": "Afebrile and stable", "plan": "Continue hydration"},
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="pat-final-note-1",
        ).status_code
        == 201
    )
    assert (
        doc_client.put(
            f"/api/v1/opd/encounters/{enc.id}/follow-up-plan/",
            data={
                "follow_up_date": str(today + timedelta(days=3)),
                "instructions": "Review after 3 days",
                "warning_signs": "Fever > 103F",
            },
            format="json",
        ).status_code
        == 200
    )
    cert_res = doc_client.post(
        f"/api/v1/opd/encounters/{enc.id}/certificates/",
        data={
            "certificate_type": "fitness",
            "valid_from": str(today),
            "fitness_status": "Fit to resume work",
            "clinical_remarks": "Recovered completely",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="pat-cert-1",
    )
    assert cert_res.status_code == 201
    cert_id = cert_res.json()["data"]["id"]

    # While encounter is incomplete (in_progress), patient cannot access unfinished encounter summary
    pre_res = pat1_client.get("/api/v1/patient/clinical-records/")
    assert pre_res.status_code == 200
    assert pre_res.json()["data"]["completed_encounters"] == []
    assert (
        pat1_client.get(f"/api/v1/patient/encounters/{enc.id}/discharge-summary-pdf/").status_code
        == 403
    )

    # Complete encounter (auto-finalizes draft note too)
    assert (
        doc_client.post(
            f"/api/v1/opd/encounters/{enc.id}/complete/",
            data={},
            format="json",
            HTTP_IDEMPOTENCY_KEY="pat-enc-complete-1",
        ).status_code
        == 200
    )

    # Now patient_1 sees finalized clinical record & downloads both Discharge Summary PDF & Certificate PDF
    rec_res = pat1_client.get("/api/v1/patient/clinical-records/")
    assert rec_res.status_code == 200
    rec_data = rec_res.json()["data"]
    assert rec_data["has_active_allergies"] is True
    assert rec_data["allergies"][0]["substance"] == "Aspirin"
    assert len(rec_data["completed_encounters"]) == 1
    assert rec_data["completed_encounters"][0]["follow_up_plan"]["warning_signs"] == "Fever > 103F"
    assert len(rec_data["certificates"]) == 1

    pdf_res = pat1_client.get(f"/api/v1/patient/encounters/{enc.id}/discharge-summary-pdf/")
    assert pdf_res.status_code == 200
    assert pdf_res["Cache-Control"] == "private, no-store"
    assert pdf_res.content.startswith(b"%PDF-")

    cert_pdf = pat1_client.get(f"/api/v1/patient/certificates/{cert_id}/pdf/")
    assert cert_pdf.status_code == 200
    assert cert_pdf["Cache-Control"] == "private, no-store"
    assert cert_pdf.content.startswith(b"%PDF-")

    # Cross-patient isolation (pat2 blocked) and non-patient staff blocked (doc_client blocked)
    assert pat2_client.get("/api/v1/patient/clinical-records/").json()["data"]["completed_encounters"] == []
    assert (
        pat2_client.get(f"/api/v1/patient/encounters/{enc.id}/discharge-summary-pdf/").status_code
        == 403
    )
    assert pat2_client.get(f"/api/v1/patient/certificates/{cert_id}/pdf/").status_code == 403
    assert doc_client.get("/api/v1/patient/clinical-records/").status_code == 403
