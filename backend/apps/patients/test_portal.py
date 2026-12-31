import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import Department, HospitalProfile, ServiceCatalog
from apps.appointments.models import (
    Appointment,
    AppointmentStatus,
    DoctorProfile,
    QueueToken,
    QueueTokenStatus,
)
from apps.audit.models import AuditEvent, AuditOutcome
from apps.billing.models import Invoice, InvoiceItem, InvoiceStatus
from apps.iam.models import (
    AccountState,
    IdentityType,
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
from apps.opd.models import Encounter, EncounterStatus
from apps.patients.models import IdentityStatus, Patient, PatientType
from apps.patients.serializers import PatientPatchRequestSerializer
from apps.payments.models import Payment, PaymentMethod, PaymentStatus
from apps.prescriptions.models import (
    Medicine,
    MedicineDosageForm,
    Prescription,
    PrescriptionItem,
    PrescriptionStatus,
)


def _ensure_patient_account(
    *,
    username: str,
    password: str,
    link_patient: Patient | None = None,
    verify_identity: bool = False,
):
    now = timezone.now()
    user = User.objects.create_user(
        username=username,
        password=password,
        first_name=username,
        last_name="Synthetic",
        identity_type=IdentityType.PATIENT,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    role_pat, _ = Role.objects.get_or_create(
        code="R-14", defaults={"name": "Patient", "is_system_role": True, "is_active": True}
    )
    perm_own, _ = Permission.objects.get_or_create(
        module_code="FR-POR", resource_code="own_records", action=PermissionAction.VIEW
    )
    RolePermission.objects.get_or_create(
        role=role_pat, permission=perm_own, scope_type=ScopeType.SELF
    )
    ws_patient, _ = Workspace.objects.get_or_create(
        slug="patient",
        defaults={
            "portal_index": 22,
            "name": "Patient",
            "audience": "patient",
            "accent_hex": "#087f80",
            "requires_grant": True,
            "is_enabled": True,
        },
    )
    ur = UserRole.objects.create(
        user=user, role=role_pat, valid_from=now, assigned_by=user, is_active=True
    )
    WorkspaceGrant.objects.create(
        user_role=ur, workspace=ws_patient, valid_from=now, approved_by=user
    )
    if link_patient is not None:
        link_patient.portal_user = user
        update_fields = ["portal_user"]
        if verify_identity:
            link_patient.identity_status = IdentityStatus.VERIFIED
            update_fields.append("identity_status")
        link_patient.save(update_fields=update_fields)
    return user


def _login_client(username: str, password: str, workspace_slug: str) -> APIClient:
    client = APIClient()
    res = client.post(
        "/api/v1/auth/login/",
        {"username": username, "password": password, "workspace_slug": workspace_slug},
        format="json",
    )
    assert res.status_code == 200, res.content
    return client


@pytest.mark.django_db
def test_patient_portal_identity_isolation_release_gates_and_pdfs():
    password = "Str0ngPatient#Test99"
    now = timezone.now()
    today_ist = timezone.localdate()

    hospital = HospitalProfile.objects.create(
        hospital_code="LKSH-PORTAL-TEST",
        hospital_name="Lakshmi Kishore Synthetic Test Hospital",
        registration_number="TEST-REG-01",
        state="Andhra Pradesh",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
        is_active=True,
    )
    dept_opd = Department.objects.create(
        hospital=hospital,
        code="OPD-GEN-PT",
        name="General Medicine",
        is_clinical=True,
        allows_appointments=True,
        is_active=True,
    )
    svc = ServiceCatalog.objects.create(
        service_code="CONS-PT-TEST",
        name="Outpatient Consultation",
        service_category="CONSULTATION",
        department=dept_opd,
        is_active=True,
    )
    med = Medicine.objects.create(
        medicine_code="MED-PT-500",
        generic_name="Paracetamol",
        brand_name="SynthPara 500",
        strength="500 mg",
        dosage_form=MedicineDosageForm.TABLET,
        applicable_routes=["oral"],
        default_route="oral",
        is_active=True,
    )

    doc_user = User.objects.create_user(
        username="portal.test.doc",
        password=password,
        first_name="Dr. Asha",
        last_name="Verifier",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    role_doc, _ = Role.objects.get_or_create(
        code="R-03", defaults={"name": "Doctor", "is_system_role": True, "is_active": True}
    )
    ws_doc, _ = Workspace.objects.get_or_create(
        slug="doctor",
        defaults={
            "portal_index": 3,
            "name": "Doctor",
            "audience": "staff",
            "accent_hex": "#087f80",
            "requires_grant": True,
            "is_enabled": True,
        },
    )
    doc_ur = UserRole.objects.create(
        user=doc_user, role=role_doc, department=dept_opd, valid_from=now, assigned_by=doc_user, is_active=True
    )
    WorkspaceGrant.objects.create(
        user_role=doc_ur, workspace=ws_doc, valid_from=now, approved_by=doc_user
    )
    doctor_profile = DoctorProfile.objects.create(
        user=doc_user,
        registration_number="SYNTH-DOC-PT-01",
        department=dept_opd,
        consultation_room_label="OPD Room 2",
        is_available_for_booking=True,
    )

    patient_a = Patient.objects.create(
        hospital=hospital,
        uhid="NC-PT-0001",
        patient_type=PatientType.REGULAR,
        first_name="Asha",
        last_name="PatientA",
        age_years_estimate=32,
        mobile_primary="9000000001",
        identity_status=IdentityStatus.VERIFIED,
    )
    patient_b = Patient.objects.create(
        hospital=hospital,
        uhid="NC-PT-0002",
        patient_type=PatientType.REGULAR,
        first_name="Ravi",
        last_name="PatientB",
        age_years_estimate=44,
        mobile_primary="9000000002",
        identity_status=IdentityStatus.VERIFIED,
    )

    # Validation guard: cannot link a STAFF user to a Patient profile
    bad_patient = Patient(
        hospital=hospital,
        uhid="NC-PT-BAD",
        patient_type=PatientType.REGULAR,
        first_name="BadLink",
        age_years_estimate=25,
        portal_user=doc_user,
    )
    with pytest.raises(ValidationError):
        bad_patient.full_clean()

    # Serializer guard: PATCH request serializer rejects portal_user writes
    patch_ser = PatientPatchRequestSerializer(
        data={"first_name": "Allowed", "portal_user": str(doc_user.id)}
    )
    assert not patch_ser.is_valid()
    assert "portal_user" in patch_ser.errors

    # Link Patient A & Patient B to distinct patient IAM accounts
    user_a = _ensure_patient_account(
        username="portal.patient.a", password=password, link_patient=patient_a
    )
    _ensure_patient_account(
        username="portal.patient.b", password=password, link_patient=patient_b
    )
    _ensure_patient_account(username="portal.patient.unmapped", password=password)

    # Unique OneToOne guard: second Patient cannot link same portal_user
    with pytest.raises(IntegrityError), transaction.atomic():
        Patient.objects.create(
            hospital=hospital,
            uhid="NC-PT-DUP",
            patient_type=PatientType.REGULAR,
            first_name="Dup",
            age_years_estimate=20,
            portal_user=user_a,
        )

    # Seed clinical & billing fixtures for A and B
    appt_a = Appointment.objects.create(
        appointment_number="APT-PT-A1",
        patient=patient_a,
        doctor=doctor_profile,
        department=dept_opd,
        service=svc,
        service_code=svc.service_code,
        appointment_date=today_ist + timedelta(days=1),
        start_at=now + timedelta(days=1),
        end_at=now + timedelta(days=1, minutes=15),
        status=AppointmentStatus.CONFIRMED,
    )
    appt_b = Appointment.objects.create(
        appointment_number="APT-PT-B1",
        patient=patient_b,
        doctor=doctor_profile,
        department=dept_opd,
        service=svc,
        service_code=svc.service_code,
        appointment_date=today_ist + timedelta(days=2),
        start_at=now + timedelta(days=2),
        end_at=now + timedelta(days=2, minutes=15),
        status=AppointmentStatus.CONFIRMED,
    )

    QueueToken.objects.create(
        token_number="Q-A1",
        sequence_number=1,
        queue_date=today_ist,
        department=dept_opd,
        doctor=doctor_profile,
        patient=patient_a,
        appointment=appt_a,
        status=QueueTokenStatus.WAITING,
    )
    QueueToken.objects.create(
        token_number="Q-B1",
        sequence_number=2,
        queue_date=today_ist,
        department=dept_opd,
        doctor=doctor_profile,
        patient=patient_b,
        appointment=appt_b,
        status=QueueTokenStatus.CALLED,
    )

    enc_a = Encounter.objects.create(
        encounter_number="ENC-PT-A1",
        patient=patient_a,
        department=dept_opd,
        doctor=doctor_profile,
        appointment=appt_a,
        status=EncounterStatus.COMPLETED,
    )
    enc_b = Encounter.objects.create(
        encounter_number="ENC-PT-B1",
        patient=patient_b,
        department=dept_opd,
        doctor=doctor_profile,
        appointment=appt_b,
        status=EncounterStatus.COMPLETED,
    )

    rx_a_final = Prescription.objects.create(
        prescription_number="RX-PT-A-FINAL",
        encounter=enc_a,
        patient=patient_a,
        doctor=doctor_profile,
        department=dept_opd,
        prescribed_by=doc_user,
        prescriber_name_snapshot="Dr. Asha Verifier",
        department_name_snapshot="General Medicine",
        status=PrescriptionStatus.DRAFT,
    )
    PrescriptionItem.objects.create(
        prescription=rx_a_final,
        line_number=1,
        medicine=med,
        medicine_code_snapshot=med.medicine_code,
        medicine_name_snapshot="SynthPara 500",
        dosage_form_snapshot="tablet",
        dose=Decimal("500.000"),
        dose_unit="mg",
        route="oral",
        frequency="BID",
        duration=5,
    )
    PrescriptionItem.objects.create(
        prescription=rx_a_final,
        line_number=2,
        medicine=None,
        is_non_formulary=True,
        non_formulary_reason="External allergy-safe formulation",
        medicine_code_snapshot="NON-FORMULARY",
        medicine_name_snapshot="Montelukast (Montair Demo)",
        generic_name_snapshot="Montelukast",
        brand_name_snapshot="Montair Demo",
        strength_snapshot="10 mg",
        dosage_form_snapshot="tablet",
        dose=Decimal("1.000"),
        dose_unit="tablet",
        route="oral",
        frequency="0-0-1",
        duration=5,
    )
    rx_a_final.status = PrescriptionStatus.FINALIZED
    rx_a_final.finalized_by = doc_user
    rx_a_final.finalized_at = now
    rx_a_final.non_formulary_review_confirmed = True
    rx_a_final.save(
        update_fields=[
            "status",
            "finalized_by",
            "finalized_at",
            "non_formulary_review_confirmed",
        ]
    )
    rx_a_draft = Prescription.objects.create(
        prescription_number="RX-PT-A-DRAFT",
        encounter=enc_a,
        patient=patient_a,
        doctor=doctor_profile,
        department=dept_opd,
        prescribed_by=doc_user,
        prescriber_name_snapshot="Dr. Asha Verifier",
        department_name_snapshot="General Medicine",
        status=PrescriptionStatus.DRAFT,
    )
    rx_b_final = Prescription.objects.create(
        prescription_number="RX-PT-B-FINAL",
        encounter=enc_b,
        patient=patient_b,
        doctor=doctor_profile,
        department=dept_opd,
        prescribed_by=doc_user,
        prescriber_name_snapshot="Dr. Asha Verifier",
        department_name_snapshot="General Medicine",
        status=PrescriptionStatus.FINALIZED,
        finalized_by=doc_user,
        finalized_at=now,
    )

    inv_a_final = Invoice.objects.create(
        invoice_number="INV-PT-A-FINAL",
        hospital=hospital,
        patient_id=patient_a.id,
        gross_amount=Decimal("500.00"),
        net_amount=Decimal("500.00"),
        balance_due=Decimal("200.00"),
        status=InvoiceStatus.PART_PAID,
        finalized_by=doc_user,
        finalized_at=now,
    )
    InvoiceItem.objects.create(
        invoice=inv_a_final,
        line_number=1,
        service=svc,
        service_code=svc.service_code,
        description=svc.name,
        quantity=Decimal("1.000"),
        unit_price=Decimal("500.00"),
        net_amount=Decimal("500.00"),
    )
    inv_a_draft = Invoice.objects.create(
        invoice_number="INV-PT-A-DRAFT",
        hospital=hospital,
        patient_id=patient_a.id,
        gross_amount=Decimal("900.00"),
        net_amount=Decimal("900.00"),
        balance_due=Decimal("900.00"),
        status=InvoiceStatus.DRAFT,
    )
    inv_b_final = Invoice.objects.create(
        invoice_number="INV-PT-B-FINAL",
        hospital=hospital,
        patient_id=patient_b.id,
        gross_amount=Decimal("800.00"),
        net_amount=Decimal("800.00"),
        balance_due=Decimal("0.00"),
        status=InvoiceStatus.PAID,
        finalized_by=doc_user,
        finalized_at=now,
    )

    pay_a = Payment.objects.create(
        payment_number="PAY-PT-A1",
        receipt_number="RCP-PT-A1",
        invoice=inv_a_final,
        patient_id=patient_a.id,
        payment_method=PaymentMethod.UPI,
        amount=Decimal("300.00"),
        transaction_reference="UPI-A-REF-01",
        status=PaymentStatus.COMPLETED,
        invoice_net_amount_snapshot=Decimal("500.00"),
        invoice_balance_before=Decimal("500.00"),
        invoice_balance_after=Decimal("200.00"),
        recorded_by=doc_user,
        paid_at=now,
    )
    pay_b = Payment.objects.create(
        payment_number="PAY-PT-B1",
        receipt_number="RCP-PT-B1",
        invoice=inv_b_final,
        patient_id=patient_b.id,
        payment_method=PaymentMethod.CASH,
        amount=Decimal("800.00"),
        status=PaymentStatus.COMPLETED,
        invoice_net_amount_snapshot=Decimal("800.00"),
        invoice_balance_before=Decimal("800.00"),
        invoice_balance_after=Decimal("0.00"),
        recorded_by=doc_user,
        paid_at=now,
    )

    # 1. Unauthenticated requests rejected (401)
    anon = APIClient()
    for ep in (
        "/api/v1/patient/me/",
        "/api/v1/patient/overview/",
        "/api/v1/patient/appointments/",
        "/api/v1/patient/queue-status/",
        "/api/v1/patient/prescriptions/",
        "/api/v1/patient/invoices/",
        "/api/v1/patient/payments/",
        f"/api/v1/patient/prescriptions/{rx_a_final.id}/pdf/",
        f"/api/v1/patient/invoices/{inv_a_final.id}/pdf/",
        f"/api/v1/patient/payments/{pay_a.id}/pdf/",
    ):
        assert anon.get(ep).status_code == 401

    # 2. Staff role cannot hit patient endpoints (403)
    staff_client = _login_client("portal.test.doc", password, "doctor")
    assert staff_client.get("/api/v1/patient/me/").status_code == 403
    assert staff_client.get(f"/api/v1/patient/invoices/{inv_a_final.id}/pdf/").status_code == 403

    # 3. Unmapped patient account denied (403 + AuditEvent)
    unmapped_client = _login_client("portal.patient.unmapped", password, "patient")
    assert unmapped_client.get("/api/v1/patient/me/").status_code == 403
    assert unmapped_client.get("/api/v1/patient/overview/").status_code == 403
    assert AuditEvent.objects.filter(
        action="fr_por.unmapped_patient_denied", outcome=AuditOutcome.DENIED
    ).exists()

    # 4. Authenticated Patient A gets ONLY A's records + accurate overview sums
    client_a = _login_client("portal.patient.a", password, "patient")

    me_res = client_a.get("/api/v1/patient/me/")
    assert me_res.status_code == 200
    me_data = me_res.json()["data"]
    assert me_data["uhid"] == "NC-PT-0001"
    assert "portal_user" not in me_data

    ov_res = client_a.get("/api/v1/patient/overview/")
    assert ov_res.status_code == 200
    ov = ov_res.json()["data"]
    assert ov["upcoming_appointments_count"] == 1
    assert ov["active_queue_tokens_count"] == 1
    assert ov["finalized_prescriptions_count"] == 1
    assert ov["finalized_invoices_count"] == 1
    assert ov["outstanding_balance_inr"] == "200.00"
    assert ov["payments_count"] == 1
    assert ov["total_paid_inr"] == "300.00"

    appts = client_a.get("/api/v1/patient/appointments/").json()["data"]
    assert [a["appointment_number"] for a in appts] == ["APT-PT-A1"]

    queues = client_a.get("/api/v1/patient/queue-status/").json()["data"]
    assert [q["token_number"] for q in queues] == ["Q-A1"]

    rxs = client_a.get("/api/v1/patient/prescriptions/").json()["data"]
    assert [r["prescription_number"] for r in rxs] == ["RX-PT-A-FINAL"]
    assert rxs[0]["non_formulary_review_confirmed"] is True
    assert len(rxs[0]["items"]) == 2
    assert rxs[0]["items"][0]["is_non_formulary"] is False
    assert rxs[0]["items"][1]["is_non_formulary"] is True
    assert rxs[0]["items"][1]["non_formulary_reason"] == "External allergy-safe formulation"

    invs = client_a.get("/api/v1/patient/invoices/").json()["data"]
    assert [i["invoice_number"] for i in invs] == ["INV-PT-A-FINAL"]

    pays = client_a.get("/api/v1/patient/payments/").json()["data"]
    assert [p["receipt_number"] for p in pays] == ["RCP-PT-A1"]

    # 5. Patient A downloads OWN finalized PDFs cleanly (200 application/pdf + no-store)
    for url in (
        f"/api/v1/patient/prescriptions/{rx_a_final.id}/pdf/",
        f"/api/v1/patient/invoices/{inv_a_final.id}/pdf/",
        f"/api/v1/patient/payments/{pay_a.id}/pdf/",
    ):
        pdf_res = client_a.get(url)
        assert pdf_res.status_code == 200
        assert pdf_res["Content-Type"] == "application/pdf"
        assert pdf_res["Cache-Control"] == "no-store"
        assert pdf_res.content.startswith(b"%PDF-")

    # Legacy invoices without a hospital must not disclose a receipt or crash.
    orphan_invoice = Invoice.objects.create(
        invoice_number="INV-PT-UNSCOPED", patient_id=patient_a.id,
        gross_amount=Decimal("300.00"), net_amount=Decimal("300.00"),
        balance_due=Decimal("0.00"), status=InvoiceStatus.PAID,
    )
    orphan_payment = Payment.objects.create(
        payment_number="PAY-PT-UNSCOPED", receipt_number="RCP-PT-UNSCOPED",
        invoice=orphan_invoice, patient_id=patient_a.id, payment_method=PaymentMethod.CASH,
        amount=Decimal("300.00"), status=PaymentStatus.COMPLETED,
        invoice_net_amount_snapshot=Decimal("300.00"), invoice_balance_before=Decimal("300.00"),
        invoice_balance_after=Decimal("0.00"), recorded_by=doc_user, paid_at=now,
    )
    assert client_a.get(f"/api/v1/patient/payments/{orphan_payment.id}/pdf/").status_code == 403

    # 6. Cross-patient and draft PDF access strictly denied (403 + AuditEvent)
    assert client_a.get(f"/api/v1/patient/prescriptions/{rx_b_final.id}/pdf/").status_code == 403
    assert client_a.get(f"/api/v1/patient/invoices/{inv_b_final.id}/pdf/").status_code == 403
    assert client_a.get(f"/api/v1/patient/payments/{pay_b.id}/pdf/").status_code == 403
    assert client_a.get(f"/api/v1/patient/prescriptions/{rx_a_draft.id}/pdf/").status_code == 403
    assert client_a.get(f"/api/v1/patient/invoices/{inv_a_draft.id}/pdf/").status_code == 403
    assert client_a.get(f"/api/v1/patient/invoices/{uuid.uuid4()}/pdf/").status_code == 404

    # 7. Patient account cannot access staff endpoints either
    assert client_a.get("/api/v1/patients/").status_code == 403
    assert client_a.get("/api/v1/billing/invoices/").status_code == 403
    assert client_a.get("/api/v1/audit/events/").status_code == 403

    # 8. Merged patient profile blocked cleanly
    patient_a.identity_status = IdentityStatus.MERGED
    patient_a.save(update_fields=["identity_status"])
    assert client_a.get("/api/v1/patient/me/").status_code == 403


@pytest.mark.django_db
def test_unverified_linked_patient_cannot_access_portal_records():
    hospital = HospitalProfile.objects.create(
        hospital_code="LKSH-PORTAL-UNVERIFIED",
        hospital_name="Synthetic Unverified Identity Hospital",
        registration_number="TEST-REG-UNVERIFIED",
        state="Andhra Pradesh",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
        is_active=True,
    )
    patient = Patient.objects.create(
        hospital=hospital,
        uhid="NC-PT-UNVERIFIED-ONLY",
        patient_type=PatientType.REGULAR,
        first_name="Unverified",
        last_name="Synthetic",
        age_years_estimate=29,
        identity_status=IdentityStatus.UNVERIFIED,
    )
    _ensure_patient_account(
        username="portal.patient.unverified.only",
        password="Str0ngPatient#Test99",
        link_patient=patient,
        verify_identity=False,
    )

    client = _login_client(
        "portal.patient.unverified.only", "Str0ngPatient#Test99", "patient"
    )
    assert client.get("/api/v1/patient/me/").status_code == 403
    assert client.get("/api/v1/patient/overview/").status_code == 403
    assert AuditEvent.objects.filter(
        action="fr_por.unverified_patient_denied", outcome=AuditOutcome.DENIED
    ).exists()
