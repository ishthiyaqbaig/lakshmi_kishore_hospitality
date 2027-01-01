from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connections, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import (
    Department,
    DocumentNumberSequence,
    HospitalProfile,
)
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent, AuditOutcome
from apps.billing.models import Invoice, InvoiceStatus, InvoiceType
from apps.common.exceptions import NextCareApiError
from apps.emr.models import ClinicalNote, NoteStatus, NoteType
from apps.iam.constants import V4_PORTALS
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
from apps.integration.models import IntegrationOutbox
from apps.ipd.models import Admission, AdmissionStatus, InsurancePreauthStatus
from apps.medical_records.models import MedicalRecordIndex, MrdRecordSourceType
from apps.opd.models import Encounter, EncounterStatus
from apps.patients.models import (
    ConsentStatus,
    IdentityStatus,
    PatientConsent,
    PatientPortalDelegation,
    PortalDelegationRelationship,
    PortalDelegationStatus,
    PortalDelegationVerificationStatus,
)
from apps.payments.models import Payment

from .models import (
    ClaimDocumentCategory,
    ClaimStatus,
    EligibilityStatus,
    EligibilityVerificationMode,
    InsuranceClaim,
    InsuranceClaimDocument,
    InsuranceClaimStatusEvent,
    InsuranceCopayTrace,
    InsuranceEligibilityRecord,
    InsurancePreAuthorization,
    InsuranceSettlement,
    InsurerMaster,
    InsurerType,
    PatientInsurancePolicy,
    PreAuthStatus,
    TpaMaster,
)
from .serializers import (
    InsuranceClaimCreateSerializer,
    InsuranceClaimDocumentCreateSerializer,
    InsuranceClaimDocumentSerializer,
    InsuranceClaimResubmitSerializer,
    InsuranceClaimReviewSerializer,
    InsuranceClaimSerializer,
    InsuranceClaimSettleSerializer,
    InsuranceClaimStatusEventSerializer,
    InsuranceClaimSubmitSerializer,
    InsuranceCopayCollectSerializer,
    InsuranceCopayTraceSerializer,
    InsuranceEligibilityCreateSerializer,
    InsuranceEligibilitySerializer,
    InsuranceEnumSchemaCoverageSerializer,
    InsurancePreAuthCreateSerializer,
    InsurancePreAuthDecideSerializer,
    InsurancePreAuthSerializer,
    InsuranceSettlementSerializer,
    InsurerMasterSerializer,
    InsurerUpsertSerializer,
    PatientInsurancePolicyCreateSerializer,
    PatientInsurancePolicySerializer,
    PatientInsurancePolicyUpdateSerializer,
    TpaMasterSerializer,
    TpaUpsertSerializer,
)
from .services import resolve_hospital

PASSWORD = "synthetic-dev-password-only"

INS_PERMISSIONS_ALL = [
    ("insurer_master", PermissionAction.VIEW),
    ("insurer_master", PermissionAction.CONFIGURE),
    ("tpa_master", PermissionAction.VIEW),
    ("tpa_master", PermissionAction.CONFIGURE),
    ("policy", PermissionAction.VIEW),
    ("policy", PermissionAction.CREATE),
    ("policy", PermissionAction.UPDATE),
    ("eligibility", PermissionAction.VIEW),
    ("eligibility", PermissionAction.CREATE),
    ("eligibility", PermissionAction.APPROVE),
    ("preauth", PermissionAction.VIEW),
    ("preauth", PermissionAction.CREATE),
    ("preauth", PermissionAction.UPDATE),
    ("preauth", PermissionAction.APPROVE),
    ("claim", PermissionAction.VIEW),
    ("claim", PermissionAction.CREATE),
    ("claim", PermissionAction.UPDATE),
    ("claim", PermissionAction.APPROVE),
    ("claim_document", PermissionAction.CREATE),
    ("copay", PermissionAction.CREATE),
    ("settlement", PermissionAction.APPROVE),
    ("report", PermissionAction.VIEW),
]


def _err_ctx(resp) -> str:
    body = getattr(resp, "data", None)
    if body is None:
        raw = getattr(resp, "content", b"") or b""
        return (
            raw.decode("utf-8", errors="replace")[:400]
            if isinstance(raw, (bytes, bytearray))
            else str(raw)[:400]
        )
    return str(body)[:400]


def _data(resp):
    body = getattr(resp, "data", None)
    assert isinstance(body, dict) and "data" in body, _err_ctx(resp)
    assert "meta" in body, _err_ctx(resp)
    return body["data"]


def _grant_perm(
    role: Role,
    module_code: str,
    resource_code: str,
    action: str,
    scope_type: str = ScopeType.HOSPITAL,
) -> Permission:
    perm, _ = Permission.objects.get_or_create(
        module_code=module_code,
        resource_code=resource_code,
        action=action,
        defaults={"description": f"{module_code} {resource_code} {action}"},
    )
    RolePermission.objects.get_or_create(
        role=role,
        permission=perm,
        scope_type=scope_type,
    )
    return perm


def _get_portal_ws(slug: str) -> Workspace:
    portal = next(p for p in V4_PORTALS if p["slug"] == slug)
    ws, _ = Workspace.objects.get_or_create(
        slug=portal["slug"],
        defaults={
            "portal_index": portal["index"],
            "name": portal["name"],
            "audience": portal["audience"],
            "accent_hex": portal["accent"],
            "requires_grant": portal["requires_grant"],
            "is_enabled": True,
        },
    )
    return ws


def _setup_ins_env():
    fx = seed_appointment_fixtures()
    now = timezone.now()

    for doc_type, prefix in (
        ("INS_POLICY", "POL"),
        ("INS_ELIGIBILITY", "ELG"),
        ("INS_PREAUTH", "PAUTH"),
        ("INS_CLAIM", "CLM"),
        ("INS_CLAIM_DOC", "CLMDOC"),
        ("INS_SETTLEMENT", "INSSET"),
        ("PAYMENT", "PAY"),
        ("PAYMENT_RECEIPT", "RCP"),
    ):
        DocumentNumberSequence.objects.get_or_create(
            document_type=doc_type,
            financial_year="2026-27",
            defaults={"prefix": prefix, "current_value": 1000, "padding_length": 6},
        )

    p1 = fx["patient_1"]
    p1.portal_user = fx["pat_user"]
    p1.identity_status = IdentityStatus.VERIFIED
    p1.save(update_fields=["portal_user", "identity_status"])

    r01, _ = Role.objects.get_or_create(
        code="R-01",
        defaults={"name": "Hospital Administrator", "is_system_role": True},
    )
    r05 = Role.objects.get(code="R-05")
    r10 = Role.objects.get(code="R-10")
    r11, _ = Role.objects.get_or_create(
        code="R-11",
        defaults={"name": "Finance Officer", "is_system_role": True},
    )
    r14 = Role.objects.get(code="R-14")
    r15, _ = Role.objects.get_or_create(
        code="R-15",
        defaults={"name": "Auditor", "is_system_role": True},
    )
    r16, _ = Role.objects.get_or_create(
        code="R-16",
        defaults={"name": "IT Administrator", "is_system_role": True},
    )

    for res, act in INS_PERMISSIONS_ALL:
        _grant_perm(r01, "FR-INS", res, act, ScopeType.HOSPITAL)
        _grant_perm(r10, "FR-INS", res, act, ScopeType.HOSPITAL)
        _grant_perm(r11, "FR-INS", res, act, ScopeType.HOSPITAL)

    for res, act in (
        ("insurer_master", PermissionAction.VIEW),
        ("tpa_master", PermissionAction.VIEW),
        ("policy", PermissionAction.VIEW),
        ("policy", PermissionAction.CREATE),
        ("policy", PermissionAction.UPDATE),
        ("eligibility", PermissionAction.VIEW),
        ("eligibility", PermissionAction.CREATE),
        ("preauth", PermissionAction.VIEW),
        ("preauth", PermissionAction.CREATE),
        ("preauth", PermissionAction.UPDATE),
        ("claim", PermissionAction.VIEW),
        ("claim", PermissionAction.CREATE),
        ("claim", PermissionAction.UPDATE),
        ("claim_document", PermissionAction.CREATE),
        ("copay", PermissionAction.CREATE),
    ):
        _grant_perm(r05, "FR-INS", res, act, ScopeType.HOSPITAL)

    for res in ("policy", "eligibility", "preauth", "claim"):
        _grant_perm(r14, "FR-INS", res, PermissionAction.VIEW, ScopeType.HOSPITAL)

    for res in (
        "insurer_master",
        "tpa_master",
        "policy",
        "eligibility",
        "preauth",
        "claim",
        "report",
    ):
        _grant_perm(r15, "FR-INS", res, PermissionAction.VIEW, ScopeType.HOSPITAL)

    ws_ins = _get_portal_ws("insurance")
    ws_fin = _get_portal_ws("finance")
    ws_qual = _get_portal_ws("quality")
    ws_adm = _get_portal_ws("administration")
    ws_pat = _get_portal_ws("patient")
    ws_bil = _get_portal_ws("billing")

    def _mk_actor(prefix: str, role: Role, ws: Workspace, id_type=IdentityType.STAFF):
        u = User.objects.create_user(
            username=f"{prefix}_{uuid.uuid4().hex[:6]}",
            password=PASSWORD,
            first_name=prefix.title(),
            last_name="User",
            identity_type=id_type,
            account_state=AccountState.ACTIVE,
            is_active=True,
        )
        ur = UserRole.objects.create(
            user=u,
            role=role,
            department=None,
            valid_from=now,
            assigned_by=u,
            is_active=True,
        )
        gr = WorkspaceGrant.objects.create(
            user_role=ur,
            workspace=ws,
            valid_from=now,
            approved_by=u,
        )
        cli = APIClient()
        _attach_session(cli, u, gr)
        return u, gr, cli

    ins_user, ins_grant, ins_client = _mk_actor("insadm", r01, ws_ins)
    fin_user, fin_grant, fin_client = _mk_actor("insfin", r11, ws_fin)
    auditor_user, auditor_grant, auditor_client = _mk_actor("insaud", r15, ws_qual)
    it_user, it_grant, it_client = _mk_actor("insit", r16, ws_adm)
    pat2_user, pat2_grant, pat2_client = _mk_actor(
        "inspat2", r14, ws_pat, id_type=IdentityType.PATIENT
    )
    p2 = fx["patient_2"]
    p2.portal_user = pat2_user
    p2.save(update_fields=["portal_user"])

    rec_client = APIClient()
    _attach_session(rec_client, fx["rec_user"], fx["rec_grant"])
    from django.conf import settings

    from apps.payments.models import CounterSession

    day = timezone.localdate().isoformat()
    settings.BILLING_FINANCIAL_AUTHORITIES = {
        **settings.BILLING_FINANCIAL_AUTHORITIES,
        str(fx["hospital"].pk): {str(fx["bil_user"].pk): {
            "approved": True, "actions": ["counter"], "reference": "isolated-test",
            "currency": "INR", "from": day, "until": day, "counters": ["TEST"],
        }},
    }
    CounterSession.objects.create(hospital=fx["hospital"], cashier=fx["bil_user"],
                                  counter="TEST", currency="INR", opening=0)
    bil_client = APIClient()
    _attach_session(bil_client, fx["bil_user"], fx["bil_grant"])
    pat1_client = APIClient()
    _attach_session(pat1_client, fx["pat_user"], fx["pat_grant"])

    return {
        **fx,
        "ws_ins": ws_ins,
        "ws_fin": ws_fin,
        "ws_bil": ws_bil,
        "ins_user": ins_user,
        "ins_grant": ins_grant,
        "ins_client": ins_client,
        "fin_user": fin_user,
        "fin_grant": fin_grant,
        "fin_client": fin_client,
        "new_finance_reviewer": lambda: _mk_actor("reviewfin", r11, ws_fin)[2],
        "rec_client": rec_client,
        "bil_client": bil_client,
        "auditor_client": auditor_client,
        "it_client": it_client,
        "pat1_client": pat1_client,
        "pat2_user": pat2_user,
        "pat2_client": pat2_client,
    }


def _create_admission_and_invoice(
    env,
    *,
    patient,
    net_amount: Decimal = Decimal("5000.00"),
    invoice_status: str = InvoiceStatus.FINAL,
):
    enc = Encounter.objects.create(
        encounter_number=f"ENC-INS-{uuid.uuid4().hex[:6].upper()}",
        patient=patient,
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        status=EncounterStatus.COMPLETED,
        created_by=env["doc_user_1"],
    )
    adm = Admission.objects.create(
        admission_number=f"IPD-INS-{uuid.uuid4().hex[:6].upper()}",
        hospital=env["hospital"],
        patient=patient,
        encounter=enc,
        department=env["opd_dept"],
        admitting_doctor=env["doc_profile_1"],
        attending_doctor=env["doc_profile_1"],
        provisional_diagnosis="Acute Appendicitis",
        status=AdmissionStatus.ADMITTED,
        bed_exception_approved=True,
        bed_exception_reason="ER surgical stabilization bay",
        bed_exception_approved_by=env["doc_user_1"],
        created_by=env["doc_user_1"],
    )
    inv = Invoice.objects.create(
        hospital=env["hospital"],
        invoice_number=f"INV-INS-{uuid.uuid4().hex[:6].upper()}",
        patient_id=patient.id,
        encounter_id=enc.id,
        admission_id=adm.id,
        invoice_type=InvoiceType.OTHER,
        gross_amount=net_amount,
        discount_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        net_amount=net_amount,
        balance_due=net_amount if invoice_status != InvoiceStatus.CANCELLED else Decimal("0.00"),
        currency="INR",
        status=invoice_status,
        created_by=env["bil_user"],
        finalized_by=env["bil_user"] if invoice_status == InvoiceStatus.FINAL else None,
        finalized_at=timezone.now() if invoice_status == InvoiceStatus.FINAL else None,
    )
    cnote = ClinicalNote.objects.create(
        encounter=enc,
        patient=patient,
        note_type=NoteType.DISCHARGE,
        note_status=NoteStatus.FINAL,
        created_by=env["doc_user_1"],
        finalized_by=env["doc_user_1"],
        finalized_at=timezone.now(),
    )
    mrd = MedicalRecordIndex.objects.create(
        record_number=f"MRD-INS-{uuid.uuid4().hex[:6].upper()}",
        hospital=env["hospital"],
        patient=patient,
        encounter=enc,
        department=env["opd_dept"],
        record_source_type=MrdRecordSourceType.OPD_ENCOUNTER,
        created_by=env["ins_user"],
        updated_by=env["ins_user"],
    )
    return enc, adm, inv, cnote, mrd


@pytest.mark.django_db
def test_ins_models_non_deletable_constraints_and_serializers():
    env = _setup_ins_env()
    _, adm, inv, cnote, _ = _create_admission_and_invoice(env, patient=env["patient_1"])

    for s_cls in (
        InsurerMasterSerializer,
        InsurerUpsertSerializer,
        TpaMasterSerializer,
        TpaUpsertSerializer,
        PatientInsurancePolicySerializer,
        PatientInsurancePolicyCreateSerializer,
        PatientInsurancePolicyUpdateSerializer,
        InsuranceEligibilitySerializer,
        InsuranceEligibilityCreateSerializer,
        InsurancePreAuthSerializer,
        InsurancePreAuthCreateSerializer,
        InsurancePreAuthDecideSerializer,
        InsuranceClaimDocumentSerializer,
        InsuranceClaimDocumentCreateSerializer,
        InsuranceClaimStatusEventSerializer,
        InsuranceSettlementSerializer,
        InsuranceCopayTraceSerializer,
        InsuranceClaimSerializer,
        InsuranceClaimCreateSerializer,
        InsuranceClaimSubmitSerializer,
        InsuranceClaimReviewSerializer,
        InsuranceClaimResubmitSerializer,
        InsuranceCopayCollectSerializer,
        InsuranceClaimSettleSerializer,
        InsuranceEnumSchemaCoverageSerializer,
    ):
        assert len(s_cls().fields) >= 1

    insurer = InsurerMaster.objects.create(
        hospital=env["hospital"],
        insurer_code="STAR",
        name="Star Health & Allied Insurance",
        insurer_type=InsurerType.PRIVATE_INSURER,
        created_by=env["ins_user"],
        updated_by=env["ins_user"],
    )
    tpa = TpaMaster.objects.create(
        hospital=env["hospital"],
        tpa_code="MDINDIA",
        name="MDIndia Health Insurance TPA",
        insurer=insurer,
        created_by=env["ins_user"],
        updated_by=env["ins_user"],
    )
    pol = PatientInsurancePolicy.objects.create(
        policy_record_number="POL-2026-000001",
        hospital=env["hospital"],
        patient=env["patient_1"],
        insurer=insurer,
        tpa=tpa,
        policy_number="SH-88990011",
        valid_from=date.today() - timedelta(days=30),
        valid_to=date.today() + timedelta(days=335),
        sum_insured=Decimal("500000.00"),
        created_by=env["ins_user"],
        updated_by=env["ins_user"],
    )
    elg = InsuranceEligibilityRecord.objects.create(
        eligibility_number="ELG-2026-000001",
        hospital=env["hospital"],
        patient=env["patient_1"],
        policy=pol,
        verification_mode=EligibilityVerificationMode.MANUAL_CARD_SIGHTING,
        eligibility_status=EligibilityStatus.MANUAL_SIGHTING_RECORDED,
        is_coverage_approved=False,
        checked_at=timezone.now(),
        checked_by=env["ins_user"],
    )
    pa = InsurancePreAuthorization.objects.create(
        preauth_number="PAUTH-2026-000001",
        hospital=env["hospital"],
        patient=env["patient_1"],
        policy=pol,
        insurer=insurer,
        tpa=tpa,
        admission=adm,
        requested_amount=Decimal("4500.00"),
        clinical_justification="Laparoscopic appendectomy",
        status=PreAuthStatus.DRAFT,
        created_by=env["ins_user"],
        updated_by=env["ins_user"],
    )
    claim = InsuranceClaim.objects.create(
        claim_number="CLM-2026-000001",
        hospital=env["hospital"],
        patient=env["patient_1"],
        policy=pol,
        insurer=insurer,
        tpa=tpa,
        admission=adm,
        invoice=inv,
        preauth=pa,
        claimed_amount=Decimal("4500.00"),
        approved_amount=Decimal("4000.00"),
        status=ClaimStatus.APPROVED,
        created_by=env["ins_user"],
        updated_by=env["ins_user"],
    )
    hist = InsuranceClaimStatusEvent.objects.create(
        claim=claim,
        from_status=ClaimStatus.SUBMITTED,
        to_status=ClaimStatus.APPROVED,
        event_type="claim_approved",
        actor=env["ins_user"],
        occurred_at=timezone.now(),
    )
    doc = InsuranceClaimDocument.objects.create(
        document_number="CLMDOC-2026-000001",
        hospital=env["hospital"],
        claim=claim,
        patient=env["patient_1"],
        document_category=ClaimDocumentCategory.DISCHARGE_SUMMARY,
        title="Discharge Summary PDF",
        emr_clinical_note_id=cnote.id,
        uploaded_by=env["ins_user"],
    )
    settlement = InsuranceSettlement.objects.create(
        settlement_number="INSSET-2026-000001",
        hospital=env["hospital"],
        claim=claim,
        invoice=inv,
        insurer=insurer,
        approved_amount_snapshot=Decimal("4000.00"),
        settled_amount=Decimal("3800.00"),
        tds_deducted_amount=Decimal("200.00"),
        payment_reference="UTR-STAR-001",
        settlement_date=date.today(),
        outbox_event_id=uuid.uuid4(),
        settled_by=env["ins_user"],
    )
    pay = Payment.objects.create(
        payment_number="PAY-INS-TST-01",
        receipt_number="RCP-INS-TST-01",
        invoice=inv,
        patient_id=env["patient_1"].id,
        amount=Decimal("1000.00"),
        payment_method="cash",
        invoice_net_amount_snapshot=Decimal("5000.00"),
        invoice_balance_before=Decimal("5000.00"),
        invoice_balance_after=Decimal("4000.00"),
        recorded_by=env["ins_user"],
        paid_at=timezone.now(),
    )
    copay = InsuranceCopayTrace.objects.create(
        hospital=env["hospital"],
        claim=claim,
        payment=pay,
        amount=Decimal("1000.00"),
        recorded_by=env["ins_user"],
    )

    # Non-deletable model instance + queryset enforcement (POL-11)
    for model_cls, obj in (
        (InsurerMaster, insurer),
        (TpaMaster, tpa),
        (PatientInsurancePolicy, pol),
        (InsuranceEligibilityRecord, elg),
        (InsurancePreAuthorization, pa),
        (InsuranceClaim, claim),
        (InsuranceClaimStatusEvent, hist),
        (InsuranceClaimDocument, doc),
        (InsuranceSettlement, settlement),
        (InsuranceCopayTrace, copay),
    ):
        with pytest.raises(PermissionError):
            obj.delete()
        with pytest.raises(PermissionError):
            model_cls.objects.filter(id=obj.id).delete()

    # DB constraint enforcement inside atomic savepoints
    with pytest.raises(IntegrityError), transaction.atomic():
        InsuranceEligibilityRecord.objects.create(
            eligibility_number="ELG-BAD-01",
            hospital=env["hospital"],
            patient=env["patient_1"],
            policy=pol,
            verification_mode=EligibilityVerificationMode.STAFF_DOCUMENTED,
            eligibility_status=EligibilityStatus.DOCUMENTED_UNVERIFIED,
            is_coverage_approved=True,
            checked_at=timezone.now(),
            checked_by=env["ins_user"],
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        PatientInsurancePolicy.objects.create(
            policy_record_number="POL-BAD-DATE",
            hospital=env["hospital"],
            patient=env["patient_1"],
            insurer=insurer,
            policy_number="SH-BAD-01",
            valid_from=date.today(),
            valid_to=date.today() - timedelta(days=1),
            created_by=env["ins_user"],
            updated_by=env["ins_user"],
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        InsurancePreAuthorization.objects.create(
            preauth_number="PAUTH-BAD-REF",
            hospital=env["hospital"],
            patient=env["patient_1"],
            policy=pol,
            insurer=insurer,
            requested_amount=Decimal("1000.00"),
            approved_amount=Decimal("900.00"),
            clinical_justification="Missing auth ref",
            status=PreAuthStatus.APPROVED,
            insurer_auth_reference="",
            created_by=env["ins_user"],
            updated_by=env["ins_user"],
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        InsuranceClaim.objects.create(
            claim_number="CLM-DUP-INV",
            hospital=env["hospital"],
            patient=env["patient_1"],
            policy=pol,
            insurer=insurer,
            invoice=inv,
            claimed_amount=Decimal("1000.00"),
            created_by=env["ins_user"],
            updated_by=env["ins_user"],
        )


@pytest.mark.django_db
def test_ins_masters_policy_eligibility_and_preauth_ipd_sync(settings):
    env = _setup_ins_env()
    _, adm, _, _, _ = _create_admission_and_invoice(env, patient=env["patient_1"])

    ins_res = env["ins_client"].post(
        "/api/v1/insurance/insurers/",
        {
            "insurer_code": "HDFC_ERGO",
            "name": "HDFC ERGO General Insurance",
            "insurer_type": "private_insurer",
            "payer_category": "INSURANCE",
            "irdai_registration_no": "IRDAI-146",
            "supports_cashless": True,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ins-m-{uuid.uuid4()}",
    )
    assert ins_res.status_code == 201, _err_ctx(ins_res)
    insurer_id = _data(ins_res)["id"]

    tpa_res = env["ins_client"].post(
        "/api/v1/insurance/tpas/",
        {
            "tpa_code": "MEDIASSIST",
            "name": "Medi Assist Insurance TPA",
            "insurer_id": insurer_id,
            "license_number": "TPA-LIC-009",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tpa-m-{uuid.uuid4()}",
    )
    assert tpa_res.status_code == 201, _err_ctx(tpa_res)
    tpa_id = _data(tpa_res)["id"]

    pol_key = f"pol-k-{uuid.uuid4()}"
    pol_payload = {
        "patient_id": str(env["patient_1"].id),
        "insurer_id": insurer_id,
        "tpa_id": tpa_id,
        "policy_number": "HDFC-POL-99001",
        "policy_holder_name": "Kiran Rao",
        "holder_relationship": "self",
        "valid_from": (date.today() - timedelta(days=10)).isoformat(),
        "valid_to": (date.today() + timedelta(days=180)).isoformat(),
        "sum_insured": "300000.00",
        "copay_percentage": "20.00",
        "cashless_eligible": True,
    }
    pol_res = env["rec_client"].post(
        "/api/v1/insurance/policies/",
        pol_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=pol_key,
    )
    assert pol_res.status_code == 201, _err_ctx(pol_res)
    pol_data = _data(pol_res)
    policy_id = pol_data["id"]

    # Idempotency replay & payload mismatch
    pol_replay = env["rec_client"].post(
        "/api/v1/insurance/policies/",
        pol_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=pol_key,
    )
    assert pol_replay.status_code == 200, _err_ctx(pol_replay)
    assert str(_data(pol_replay)["id"]) == str(policy_id)

    pol_mismatch = env["rec_client"].post(
        "/api/v1/insurance/policies/",
        {**pol_payload, "policy_number": "HDFC-POL-DIFF"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=pol_key,
    )
    assert pol_mismatch.status_code == 409, _err_ctx(pol_mismatch)

    # Unverified manual eligibility NEVER approves external coverage (even if body tampers flag)
    elg_res = env["rec_client"].post(
        "/api/v1/insurance/eligibilities/",
        {
            "patient_id": str(env["patient_1"].id),
            "policy_id": policy_id,
            "verification_mode": "manual_card_sighting",
            "eligibility_status": "manual_sighting_recorded",
            "is_coverage_approved": True,
            "remarks": "Physical card sighted at reception counter",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"elg-man-{uuid.uuid4()}",
    )
    assert elg_res.status_code == 201, _err_ctx(elg_res)
    elg_data = _data(elg_res)
    assert elg_data["is_coverage_approved"] is False
    assert elg_data["eligibility_status"] == EligibilityStatus.MANUAL_SIGHTING_RECORDED

    # Verified-external status cannot be forged on manual creation endpoint (424)
    forged_elg = env["rec_client"].post(
        "/api/v1/insurance/eligibilities/",
        {
            "patient_id": str(env["patient_1"].id),
            "policy_id": policy_id,
            "verification_mode": "manual_card_sighting",
            "eligibility_status": "verified_external_payer",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"elg-forged-{uuid.uuid4()}",
    )
    assert forged_elg.status_code == 424, _err_ctx(forged_elg)

    # External payer verification MUST fail closed 424 without live payer gateway
    ext_res = env["ins_client"].post(
        f"/api/v1/insurance/eligibilities/{elg_data['id']}/verify-external/",
        {"verification_notes": "Attempt live TPA gateway ping"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"elg-ext-{uuid.uuid4()}",
    )
    assert ext_res.status_code == 424, _err_ctx(ext_res)
    assert ext_res.data["error"]["code"] == "INSURANCE_PAYER_ADAPTER_UNAVAILABLE"

    # Pre-auth create -> submit -> partially approved -> syncs IPD Admission
    pa_res = env["rec_client"].post(
        "/api/v1/insurance/preauths/",
        {
            "patient_id": str(env["patient_1"].id),
            "policy_id": policy_id,
            "admission_id": str(adm.id),
            "eligibility_record_id": elg_data["id"],
            "is_cashless_requested": True,
            "requested_amount": "4500.00",
            "clinical_justification": "Planned surgical admission",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pa-c-{uuid.uuid4()}",
    )
    assert pa_res.status_code == 201, _err_ctx(pa_res)
    pa_id = _data(pa_res)["id"]

    # Reception (R-05) cannot approve preauth (403)
    pa_unauth_dec = env["rec_client"].post(
        f"/api/v1/insurance/preauths/{pa_id}/decide/",
        {
            "decision": "approved",
            "approved_amount": "4000.00",
            "insurer_auth_reference": "AUTH-UNAUTH",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pa-d-403-{uuid.uuid4()}",
    )
    assert pa_unauth_dec.status_code == 403, _err_ctx(pa_unauth_dec)

    pa_sub = env["rec_client"].post(
        f"/api/v1/insurance/preauths/{pa_id}/submit/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pa-s-{uuid.uuid4()}",
    )
    assert pa_sub.status_code == 200, _err_ctx(pa_sub)
    assert _data(pa_sub)["status"] == PreAuthStatus.SUBMITTED
    policy = PatientInsurancePolicy.objects.get(pk=policy_id)
    payer = policy.insurer
    payer.external_adapter_key = "isolated"
    payer.save()
    from django.utils import timezone as clock

    day = clock.localdate().isoformat()
    adapter = Mock()
    settings.INSURANCE_PAYER_ADAPTERS = {
        (str(payer.hospital_id), str(payer.pk), payer.external_adapter_key): {
            "approved": True, "reference": "SYNTH", "from": day, "until": day, "adapter": adapter,
        }
    }
    verify_path = f"/api/v1/insurance/eligibilities/{elg_data['id']}/verify-external/"
    adapter.exchange.return_value = {"authenticated": True, "hospital_id": str(uuid.uuid4())}
    assert env["ins_client"].post(verify_path, {}, format="json").status_code == 424

    def synthetic_response(timeout, **scope):
        return {**scope, "authenticated": True, "reference": "SYNTH-ONLY",
                "outcome": "eligible" if scope["operation"] == "eligibility" else "received"}

    adapter.exchange.side_effect = synthetic_response
    verified = env["ins_client"].post(verify_path, {}, format="json")
    assert verified.status_code == 200, _err_ctx(verified)
    assert _data(verified)["verified"] is True
    dispatched = env["rec_client"].post(
        f"/api/v1/insurance/preauths/{pa_id}/submit/", {"dispatch": True}, format="json",
    )
    assert dispatched.status_code == 200, _err_ctx(dispatched)
    assert _data(dispatched)["outcome"] == "received"
    assert InsurancePreAuthorization.objects.get(pk=pa_id).status == PreAuthStatus.SUBMITTED

    pa_dec = env["ins_client"].post(
        f"/api/v1/insurance/preauths/{pa_id}/decide/",
        {
            "decision": "partially_approved",
            "approved_amount": "4000.00",
            "insurer_auth_reference": "PA-HDFC-2026-881",
            "decision_notes": "Approved up to 4000 INR",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pa-d-{uuid.uuid4()}",
    )
    assert pa_dec.status_code == 200, _err_ctx(pa_dec)
    pa_dec_data = _data(pa_dec)
    assert pa_dec_data["status"] == PreAuthStatus.PARTIALLY_APPROVED
    assert pa_dec_data["approved_amount"] == "4000.00"

    adm.refresh_from_db()
    assert adm.insurance_payer_category == "INSURANCE"
    assert adm.insurance_preauth_reference == "PA-HDFC-2026-881"
    assert adm.insurance_preauth_status == InsurancePreauthStatus.APPROVED
    assert IntegrationOutbox.objects.filter(event_type="ins.preauth.decided.v1").exists()


@pytest.mark.django_db
def test_ins_claim_lifecycle_documents_copay_settlement_reconciliation_and_receivables(settings):
    env = _setup_ins_env()
    _, adm, inv, cnote, mrd = _create_admission_and_invoice(
        env, patient=env["patient_1"], net_amount=Decimal("5000.00")
    )

    ins_id = _data(
        env["ins_client"].post(
            "/api/v1/insurance/insurers/",
            {"insurer_code": "ICICI", "name": "ICICI Lombard", "supports_cashless": True},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"ins-{uuid.uuid4()}",
        )
    )["id"]

    pol_id = _data(
        env["rec_client"].post(
            "/api/v1/insurance/policies/",
            {
                "patient_id": str(env["patient_1"].id),
                "insurer_id": ins_id,
                "policy_number": "ICICI-112233",
                "policy_holder_name": "Kiran Rao",
                "valid_from": (date.today() - timedelta(days=5)).isoformat(),
                "valid_to": (date.today() + timedelta(days=90)).isoformat(),
                "sum_insured": "200000.00",
                "copay_percentage": "20.00",
                "cashless_eligible": True,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"pol-{uuid.uuid4()}",
        )
    )["id"]

    clm_res = env["bil_client"].post(
        "/api/v1/insurance/claims/",
        {
            "patient_id": str(env["patient_1"].id),
            "policy_id": pol_id,
            "invoice_id": str(inv.id),
            "admission_id": str(adm.id),
            "is_cashless": True,
            "claimed_amount": "5000.00",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"clm-c-{uuid.uuid4()}",
    )
    assert clm_res.status_code == 201, _err_ctx(clm_res)
    claim_id = _data(clm_res)["id"]

    claim = InsuranceClaim.objects.get(pk=claim_id)
    coverage = claim.history_events.get(event_type="created").snapshot_json["coverage"]
    assert coverage["policy_id"] == str(claim.policy_id)
    assert coverage["copay_percentage"] == "20.00"
    assert coverage["valid_to"] == claim.policy.valid_to.isoformat()

    # Cannot submit claim without supporting documents
    sub_empty = env["bil_client"].post(
        f"/api/v1/insurance/claims/{claim_id}/submit/",
        {"payer_claim_reference": "CLM-EMPTY"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"clm-sub0-{uuid.uuid4()}",
    )
    assert sub_empty.status_code == 409, _err_ctx(sub_empty)
    assert sub_empty.data["error"]["code"] == "CLAIM_DOCUMENTS_REQUIRED"

    # External DocumentFile ID fails closed 424 until apps.documents exists
    ext_doc = env["bil_client"].post(
        f"/api/v1/insurance/claims/{claim_id}/documents/",
        {
            "document_category": "policy_card",
            "title": "External Document Attachment",
            "external_document_file_id": str(uuid.uuid4()),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"clm-doc-ext-{uuid.uuid4()}",
    )
    assert ext_doc.status_code == 424, _err_ctx(ext_doc)
    assert ext_doc.data["error"]["code"] == "DOCUMENT_SERVICE_UNAVAILABLE"

    attachment_url = f"/api/v1/insurance/claims/{claim_id}/documents/"
    attachment_key = f"synthetic-attachment-{uuid.uuid4()}"
    attachment = {"document_category": "discharge_summary", "title": "Synthetic replay",
                  "file_name": "original.pdf", "mime_type": "application/pdf",
                  "emr_clinical_note_id": str(cnote.id)}
    for filename, allowed in (("original.pdf", (201,)), ("original.pdf", (200, 201)), ("changed.pdf", (409,))):
        response = env["bil_client"].post(
            attachment_url, {**attachment, "file_name": filename}, format="json",
            HTTP_IDEMPOTENCY_KEY=attachment_key,
        )
        assert response.status_code in allowed, _err_ctx(response)

    # Valid EMR ClinicalNote + MRD index references succeed
    d1 = env["bil_client"].post(
        f"/api/v1/insurance/claims/{claim_id}/documents/",
        {
            "document_category": "discharge_summary",
            "title": "Signed Discharge Summary",
            "file_name": "discharge_summary.pdf",
            "mime_type": "application/pdf",
            "emr_clinical_note_id": str(cnote.id),
            "mrd_record_index_id": str(mrd.id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"clm-doc1-{uuid.uuid4()}",
    )
    assert d1.status_code == 201, _err_ctx(d1)

    sub_res = env["bil_client"].post(
        f"/api/v1/insurance/claims/{claim_id}/submit/",
        {"payer_claim_reference": "ICICI-EXT-901", "notes": "Submitted with EMR summary"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"clm-sub1-{uuid.uuid4()}",
    )
    assert sub_res.status_code == 200, _err_ctx(sub_res)
    assert _data(sub_res)["status"] == ClaimStatus.SUBMITTED

    # Reject -> Resubmit -> Approve
    rej_res = env["fin_client"].post(
        f"/api/v1/insurance/claims/{claim_id}/review/",
        {"decision": "rejected", "reason_or_notes": "Need itemized break-up confirmation"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"clm-rej-{uuid.uuid4()}",
    )
    assert rej_res.status_code == 200, _err_ctx(rej_res)
    assert _data(rej_res)["status"] == ClaimStatus.REJECTED

    resub_res = env["bil_client"].post(
        f"/api/v1/insurance/claims/{claim_id}/resubmit/",
        {"claimed_amount": "5000.00", "notes": "Attached clarified itemized ledger"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"clm-resub-{uuid.uuid4()}",
    )
    assert resub_res.status_code == 200, _err_ctx(resub_res)
    resub_data = _data(resub_res)
    assert resub_data["status"] == ClaimStatus.RESUBMITTED
    assert resub_data["resubmission_count"] == 1

    app_res = env["fin_client"].post(
        f"/api/v1/insurance/claims/{claim_id}/review/",
        {
            "decision": "approved",
            "approved_amount": "4000.00",
            "patient_copay_amount": "1000.00",
            "disallowed_amount": "0.00",
            "reason_or_notes": "80% cashless approved, 20% patient co-pay",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"clm-app-{uuid.uuid4()}",
    )
    assert app_res.status_code == 200, _err_ctx(app_res)
    assert _data(app_res)["receivable_amount"] == "4000.00"

    from apps.billing.test_governed_adjustments import exercise_payer_correction

    exercise_payer_correction(env, settings, InsuranceClaim.objects.get(pk=claim_id), "FR-INS")

    # Patient co-payment through FR-PAY
    copay_res = env["bil_client"].post(
        f"/api/v1/insurance/claims/{claim_id}/collect-copay/",
        {
            "amount": "1000.00",
            "payment_method": "upi",
            "transaction_reference": "UPI-COPAY-887766",
            "notes": "20% cashless co-payment",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"clm-copay-{uuid.uuid4()}",
    )
    assert copay_res.status_code == 201, _err_ctx(copay_res)
    assert _data(copay_res)["payment_number"].startswith("PAY-")

    inv.refresh_from_db()
    assert inv.status == InvoiceStatus.PART_PAID
    assert inv.balance_due == Decimal("4000.00")

    # Exceeding approved settlement returns 422; post_to_finance=True fails closed 424
    settle_over = env["fin_client"].post(
        f"/api/v1/insurance/claims/{claim_id}/settle/",
        {
            "settled_amount": "4500.00",
            "tds_deducted_amount": "0.00",
            "disallowed_amount": "0.00",
            "payment_reference": "NEFT-OVER",
            "settlement_date": date.today().isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"clm-set-over-{uuid.uuid4()}",
    )
    assert settle_over.status_code == 422, _err_ctx(settle_over)

    settle_424 = env["fin_client"].post(
        f"/api/v1/insurance/claims/{claim_id}/settle/",
        {
            "settled_amount": "3800.00",
            "tds_deducted_amount": "200.00",
            "disallowed_amount": "0.00",
            "payment_reference": "NEFT-FIN-424",
            "settlement_date": date.today().isoformat(),
            "post_to_finance": True,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"clm-set-424-{uuid.uuid4()}",
    )
    assert settle_424.status_code == 424, _err_ctx(settle_424)
    assert settle_424.data["error"]["code"] == "FR_FIN_LEDGER_UNAVAILABLE"

    # Atomic single settlement + TDS (3800 + 200 = 4000)
    settle_ok = env["fin_client"].post(
        f"/api/v1/insurance/claims/{claim_id}/settle/",
        {
            "settled_amount": "3800.00",
            "tds_deducted_amount": "200.00",
            "disallowed_amount": "0.00",
            "payment_reference": "NEFT-ICICI-778899",
            "settlement_date": date.today().isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"clm-set-ok-{uuid.uuid4()}",
    )
    assert settle_ok.status_code == 201, _err_ctx(settle_ok)
    settle_data = _data(settle_ok)
    assert settle_data["settlement_number"].startswith("INSSET-")
    assert settle_data["finance_posting_status"] == "pending_fr_fin_posting"

    for evt_type in (
        "ins.claim.submitted.v1",
        "ins.claim.settled.v1",
        "ins.receivable.recognized.v1",
        "ins.invoice_reconciliation_requested.v1",
    ):
        assert IntegrationOutbox.objects.filter(event_type=evt_type).exists(), evt_type

    # Invoice reconciliation & Insurer receivables report
    rec_res = env["bil_client"].get(f"/api/v1/insurance/claims/{claim_id}/reconcile/")
    assert rec_res.status_code == 200, _err_ctx(rec_res)
    rec_data = _data(rec_res)
    assert rec_data["net_patient_payments"] == "1000.00"
    assert rec_data["settled_amount"] == "3800.00"
    assert rec_data["tds_deducted_amount"] == "200.00"
    assert rec_data["residual_unreconciled_balance"] == "0.00"
    assert rec_data["reconciliation_status"] == "reconciled"

    summary = env["fin_client"].get("/api/v1/insurance/reports/claims/")
    assert summary.status_code == 200, _err_ctx(summary)
    report = _data(summary)
    assert report["total_claims"] == sum(row["count"] for row in report["by_status"]) == 1
    assert report["settled_amount"] == "3800.00"
    assert report["policy_expiries"] is None
    for group in ("by_insurer", "by_tpa"):
        assert report[group][0]["count"] == 1
        assert Decimal(report[group][0]["settled"]) == Decimal("3800")
    endpoint = "/api/v1/insurance/reports/claims/"
    assert env["fin_client"].get(endpoint, {"expiry_from": "2026-01-01"}).status_code == 400
    end_date = InsuranceClaim.objects.get(pk=claim_id).policy.valid_to.isoformat()
    expiry = env["fin_client"].get(endpoint, {"expiry_from": end_date, "expiry_to": end_date})
    assert sum(row["count"] for row in _data(expiry)["policy_expiries"]) >= 1
    assert report["receivable_amount"] == report["by_status"][0]["receivable_amount"]

    rep_res = env["fin_client"].get("/api/v1/insurance/receivables/")
    assert rep_res.status_code == 200, _err_ctx(rep_res)
    rows = _data(rep_res)
    assert len(rows) == 1
    assert rows[0]["insurer_code"] == "ICICI"
    assert str(rows[0]["total_settled_amount"]) == "3800.00"


@pytest.mark.django_db
def test_ins_rbac_patient_isolation_expired_policy_and_patient_mismatch():
    env = _setup_ins_env()
    _, adm1, inv1, cnote1, _ = _create_admission_and_invoice(env, patient=env["patient_1"])
    _, _, inv2, _, _ = _create_admission_and_invoice(env, patient=env["patient_2"])

    ins_id = _data(
        env["ins_client"].post(
            "/api/v1/insurance/insurers/",
            {"insurer_code": "BAJAJ", "name": "Bajaj Allianz", "supports_cashless": True},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"rb-ins-{uuid.uuid4()}",
        )
    )["id"]

    # Expired policy rejected on claim creation
    exp_pol_id = _data(
        env["rec_client"].post(
            "/api/v1/insurance/policies/",
            {
                "patient_id": str(env["patient_1"].id),
                "insurer_id": ins_id,
                "policy_number": "BAJ-EXP-001",
                "policy_holder_name": "Kiran Rao",
                "valid_from": (date.today() - timedelta(days=400)).isoformat(),
                "valid_to": (date.today() - timedelta(days=10)).isoformat(),
                "sum_insured": "100000.00",
                "cashless_eligible": True,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"rb-exp-{uuid.uuid4()}",
        )
    )["id"]
    exp_clm = env["bil_client"].post(
        "/api/v1/insurance/claims/",
        {
            "patient_id": str(env["patient_1"].id),
            "policy_id": exp_pol_id,
            "invoice_id": str(inv1.id),
            "claimed_amount": "1000.00",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rb-exp-clm-{uuid.uuid4()}",
    )
    assert exp_clm.status_code == 409, _err_ctx(exp_clm)
    assert exp_clm.data["error"]["code"] == "POLICY_EXPIRED_OR_INACTIVE"

    active_pol_id = _data(
        env["rec_client"].post(
            "/api/v1/insurance/policies/",
            {
                "patient_id": str(env["patient_1"].id),
                "insurer_id": ins_id,
                "policy_number": "BAJ-ACT-001",
                "policy_holder_name": "Kiran Rao",
                "valid_from": (date.today() - timedelta(days=5)).isoformat(),
                "valid_to": (date.today() + timedelta(days=90)).isoformat(),
                "sum_insured": "200000.00",
                "cashless_eligible": True,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"rb-act-{uuid.uuid4()}",
        )
    )["id"]

    # Cross-patient invoice mismatch blocked
    mismatch_res = env["bil_client"].post(
        "/api/v1/insurance/claims/",
        {
            "patient_id": str(env["patient_1"].id),
            "policy_id": active_pol_id,
            "invoice_id": str(inv2.id),
            "claimed_amount": "1000.00",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rb-mis-{uuid.uuid4()}",
    )
    # Patient-scoped lookup must not reveal the other patient's invoice.
    assert mismatch_res.status_code == 404, _err_ctx(mismatch_res)
    assert mismatch_res.data["error"]["code"] == "RESOURCE_NOT_FOUND"

    clm_res = env["bil_client"].post(
        "/api/v1/insurance/claims/",
        {
            "patient_id": str(env["patient_1"].id),
            "policy_id": active_pol_id,
            "invoice_id": str(inv1.id),
            "admission_id": str(adm1.id),
            "claimed_amount": "2000.00",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rb-clm1-{uuid.uuid4()}",
    )
    assert clm_res.status_code == 201, _err_ctx(clm_res)
    clm_id = _data(clm_res)["id"]

    # R-14 patient 1 can read own claim; patient 2 gets 403; neither can mutate
    assert env["pat1_client"].get(f"/api/v1/insurance/claims/{clm_id}/").status_code == 200
    assert env["pat2_client"].get(f"/api/v1/insurance/claims/{clm_id}/").status_code == 403
    assert env["pat1_client"].post("/api/v1/insurance/insurers/", {}, format="json").status_code == 403

    # Delegated patient portal enforces scope_billing=True (non-billing delegate gets 403)
    del_consent = PatientConsent.objects.create(
        patient=env["patient_1"],
        consent_type="portal_delegation",
        consent_status=ConsentStatus.GRANTED,
        captured_by_id=env["rec_user"].id,
    )
    delegation = PatientPortalDelegation.objects.create(
        hospital=env["hospital"],
        patient=env["patient_1"],
        guardian_user=env["pat2_user"],
        consent_record=del_consent,
        relationship=PortalDelegationRelationship.CAREGIVER,
        verification_status=PortalDelegationVerificationStatus.VERIFIED,
        status=PortalDelegationStatus.ACTIVE,
        scope_clinical=True,
        scope_appointments=True,
        scope_billing=False,
        verified_by=env["rec_user"],
        verified_at=timezone.now(),
        created_by=env["rec_user"],
    )
    ctx_hdr = {"HTTP_X_PATIENT_CONTEXT": str(env["patient_1"].id)}
    assert env["pat2_client"].get(f"/api/v1/insurance/claims/{clm_id}/", **ctx_hdr).status_code == 403
    delegation.scope_billing = True
    delegation.save(update_fields=["scope_billing"])
    assert env["pat2_client"].get(f"/api/v1/insurance/claims/{clm_id}/", **ctx_hdr).status_code == 200

    # Prior patient payment leaves 500.00 INR balance -> 1000.00 settlement rejected (422)
    Payment.objects.create(
        payment_number="PAY-PRE-OVP-01",
        receipt_number="RCP-PRE-OVP-01",
        invoice=inv1,
        patient_id=env["patient_1"].id,
        amount=Decimal("4500.00"),
        payment_method="cash",
        invoice_net_amount_snapshot=Decimal("5000.00"),
        invoice_balance_before=Decimal("5000.00"),
        invoice_balance_after=Decimal("500.00"),
        recorded_by=env["bil_user"],
        paid_at=timezone.now(),
    )
    assert (
        env["bil_client"]
        .post(
            f"/api/v1/insurance/claims/{clm_id}/documents/",
            {
                "document_category": "discharge_summary",
                "title": "Discharge Summary",
                "emr_clinical_note_id": str(cnote1.id),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"rb-doc1-{uuid.uuid4()}",
        )
        .status_code
        == 201
    )
    assert (
        env["bil_client"]
        .post(
            f"/api/v1/insurance/claims/{clm_id}/submit/",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"rb-sub1-{uuid.uuid4()}",
        )
        .status_code
        == 200
    )
    assert (
        env["fin_client"]
        .post(
            f"/api/v1/insurance/claims/{clm_id}/review/",
            {"decision": "approved", "approved_amount": "2000.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"rb-app1-{uuid.uuid4()}",
        )
        .status_code
        == 200
    )
    overpay_settle = env["fin_client"].post(
        f"/api/v1/insurance/claims/{clm_id}/settle/",
        {
            "settled_amount": "1000.00",
            "tds_deducted_amount": "0.00",
            "disallowed_amount": "0.00",
            "payment_reference": "UTR-OVP-01",
            "settlement_date": date.today().isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rb-ovp1-{uuid.uuid4()}",
    )
    assert overpay_settle.status_code == 422, _err_ctx(overpay_settle)
    assert overpay_settle.data["error"]["code"] == "SETTLEMENT_EXCEEDS_INVOICE_BALANCE"

    # R-15 Auditor read-only, no writes
    assert env["auditor_client"].get("/api/v1/insurance/claims/").status_code == 200
    assert env["auditor_client"].get("/api/v1/insurance/receivables/").status_code == 200
    assert (
        env["auditor_client"]
        .post("/api/v1/insurance/insurers/", {"insurer_code": "NOPE", "name": "Nope"}, format="json")
        .status_code
        == 403
    )

    # R-16 IT Admin denied clinical/insurance records
    assert env["it_client"].get("/api/v1/insurance/claims/").status_code == 403
    assert AuditEvent.objects.filter(
        module_code="FR-INS",
        action="auth.permission_denied",
        outcome=AuditOutcome.DENIED,
    ).exists()


@pytest.mark.django_db
def test_ins_atomic_settlement_rollback_and_same_key_retry(monkeypatch):
    env = _setup_ins_env()
    _, adm, inv, cnote, _ = _create_admission_and_invoice(
        env, patient=env["patient_1"], net_amount=Decimal("3000.00")
    )

    ins_id = _data(
        env["ins_client"].post(
            "/api/v1/insurance/insurers/",
            {"insurer_code": "NIA", "name": "New India Assurance", "supports_cashless": True},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"rbk-ins-{uuid.uuid4()}",
        )
    )["id"]
    pol_id = _data(
        env["rec_client"].post(
            "/api/v1/insurance/policies/",
            {
                "patient_id": str(env["patient_1"].id),
                "insurer_id": ins_id,
                "policy_number": "NIA-77001",
                "policy_holder_name": "Kiran Rao",
                "valid_from": (date.today() - timedelta(days=5)).isoformat(),
                "valid_to": (date.today() + timedelta(days=90)).isoformat(),
                "sum_insured": "150000.00",
                "cashless_eligible": True,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"rbk-pol-{uuid.uuid4()}",
        )
    )["id"]
    clm_id = _data(
        env["bil_client"].post(
            "/api/v1/insurance/claims/",
            {
                "patient_id": str(env["patient_1"].id),
                "policy_id": pol_id,
                "invoice_id": str(inv.id),
                "admission_id": str(adm.id),
                "claimed_amount": "3000.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"rbk-clm-{uuid.uuid4()}",
        )
    )["id"]
    assert (
        env["bil_client"]
        .post(
            f"/api/v1/insurance/claims/{clm_id}/documents/",
            {
                "document_category": "discharge_summary",
                "title": "Discharge Note",
                "emr_clinical_note_id": str(cnote.id),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"rbk-doc-{uuid.uuid4()}",
        )
        .status_code
        == 201
    )
    assert (
        env["bil_client"]
        .post(
            f"/api/v1/insurance/claims/{clm_id}/submit/",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"rbk-sub-{uuid.uuid4()}",
        )
        .status_code
        == 200
    )
    assert (
        env["fin_client"]
        .post(
            f"/api/v1/insurance/claims/{clm_id}/review/",
            {"decision": "approved", "approved_amount": "3000.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"rbk-app-{uuid.uuid4()}",
        )
        .status_code
        == 200
    )

    seq_before = DocumentNumberSequence.objects.get(
        document_type="INS_SETTLEMENT", financial_year="2026-27"
    ).current_value
    settle_key = f"rbk-set-{uuid.uuid4()}"
    settle_payload = {
        "settled_amount": "2900.00",
        "tds_deducted_amount": "0.00",
        "disallowed_amount": "0.00",
        "payment_reference": "UTR-ROLLBACK-01",
        "settlement_date": date.today().isoformat(),
    }

    import apps.insurance.services as ins_svc

    real_emit = ins_svc._emit_ins_outbox
    mock_emit = Mock(side_effect=RuntimeError("Simulated outbox persistence fault"))
    monkeypatch.setattr(ins_svc, "_emit_ins_outbox", mock_emit)

    fail_res = env["fin_client"].post(
        f"/api/v1/insurance/claims/{clm_id}/settle/",
        settle_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=settle_key,
    )
    mock_emit.assert_called_once()
    assert fail_res.status_code == 500, _err_ctx(fail_res)

    assert InsuranceSettlement.objects.filter(claim_id=clm_id).count() == 0
    clm_obj = InsuranceClaim.objects.get(id=clm_id)
    assert clm_obj.status == ClaimStatus.APPROVED
    assert (
        DocumentNumberSequence.objects.get(
            document_type="INS_SETTLEMENT", financial_year="2026-27"
        ).current_value
        == seq_before
    )

    monkeypatch.setattr(ins_svc, "_emit_ins_outbox", real_emit)
    retry_res = env["fin_client"].post(
        f"/api/v1/insurance/claims/{clm_id}/settle/",
        settle_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=settle_key,
    )
    assert retry_res.status_code == 201, _err_ctx(retry_res)
    assert InsuranceSettlement.objects.filter(claim_id=clm_id).count() == 1
    path = f"/api/v1/insurance/claims/{clm_id}/disputes/"
    evidence = {"action": "opened", "reference": "SYNTH-OPEN", "notes": "Review short payment"}
    assert env["auditor_client"].post(path, evidence, format="json").status_code == 403
    first = env["fin_client"].post(path, evidence, format="json")
    assert first.status_code == 200, _err_ctx(first)
    repeat = env["fin_client"].post(path, evidence, format="json")
    assert _data(first)["id"] == _data(repeat)["id"]
    event = clm_obj.history_events.get(event_type="dispute_opened")
    assert event.snapshot_json["settlement_review"]["shortfall"] == "100.00"
    close = dict(evidence, action="closed", reference="SYNTH-CLOSE")
    assert env["fin_client"].post(path, close, format="json").status_code == 403
    assert clm_obj.history_events.filter(event_type="dispute_closed").count() == 0
    checker = env["new_finance_reviewer"]()
    assert checker.post(path, evidence, format="json").status_code == 409
    closed = checker.post(path, close, format="json")
    assert closed.status_code == 200, _err_ctx(closed)
    assert _data(checker.post(path, close, format="json"))["id"] == _data(closed)["id"]
    assert clm_obj.history_events.filter(event_type="dispute_closed").count() == 1
    assert InsuranceSettlement.objects.filter(claim_id=clm_id).count() == 1


@pytest.mark.django_db(transaction=True)
def test_ins_concurrent_claim_settlement_and_seed_demo_idempotency(settings):
    env = _setup_ins_env()
    _, adm, inv, cnote, _ = _create_admission_and_invoice(
        env, patient=env["patient_1"], net_amount=Decimal("4000.00")
    )

    ins_id = _data(
        env["ins_client"].post(
            "/api/v1/insurance/insurers/",
            {"insurer_code": "OICL", "name": "Oriental Insurance", "supports_cashless": True},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"conc-ins-{uuid.uuid4()}",
        )
    )["id"]
    pol_id = _data(
        env["rec_client"].post(
            "/api/v1/insurance/policies/",
            {
                "patient_id": str(env["patient_1"].id),
                "insurer_id": ins_id,
                "policy_number": "OICL-998877",
                "policy_holder_name": "Kiran Rao",
                "valid_from": (date.today() - timedelta(days=5)).isoformat(),
                "valid_to": (date.today() + timedelta(days=90)).isoformat(),
                "sum_insured": "200000.00",
                "cashless_eligible": True,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"conc-pol-{uuid.uuid4()}",
        )
    )["id"]

    # Concurrent same-key claim creation must produce exactly 1 claim ([200, 200, 200, 201])
    shared_clm_key = f"conc-clm-{uuid.uuid4()}"
    shared_clm_payload = {
        "patient_id": str(env["patient_1"].id),
        "policy_id": pol_id,
        "invoice_id": str(inv.id),
        "admission_id": str(adm.id),
        "is_cashless": True,
        "claimed_amount": "4000.00",
    }

    def _create_claim_worker(_idx: int) -> int:
        try:
            cli = APIClient()
            _attach_session(cli, env["bil_user"], env["bil_grant"])
            resp = cli.post(
                "/api/v1/insurance/claims/",
                shared_clm_payload,
                format="json",
                HTTP_IDEMPOTENCY_KEY=shared_clm_key,
            )
            return resp.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        clm_statuses = sorted(list(pool.map(_create_claim_worker, range(4))))
    assert clm_statuses == [200, 200, 200, 201], clm_statuses
    assert InsuranceClaim.objects.filter(invoice=inv).count() == 1
    claim_id = str(InsuranceClaim.objects.get(invoice=inv).id)

    assert (
        env["bil_client"]
        .post(
            f"/api/v1/insurance/claims/{claim_id}/documents/",
            {
                "document_category": "discharge_summary",
                "title": "Discharge Summary",
                "emr_clinical_note_id": str(cnote.id),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"conc-doc-{uuid.uuid4()}",
        )
        .status_code
        == 201
    )
    assert (
        env["bil_client"]
        .post(
            f"/api/v1/insurance/claims/{claim_id}/submit/",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"conc-sub-{uuid.uuid4()}",
        )
        .status_code
        == 200
    )
    assert (
        env["fin_client"]
        .post(
            f"/api/v1/insurance/claims/{claim_id}/review/",
            {"decision": "approved", "approved_amount": "4000.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"conc-app-{uuid.uuid4()}",
        )
        .status_code
        == 200
    )

    # Concurrent distinct-key settlement race must settle exactly once ([201, 409, 409, 409])
    def _settle_worker(idx: int) -> int:
        try:
            cli = APIClient()
            _attach_session(cli, env["fin_user"], env["fin_grant"])
            resp = cli.post(
                f"/api/v1/insurance/claims/{claim_id}/settle/",
                {
                    "settled_amount": "4000.00",
                    "tds_deducted_amount": "0.00",
                    "disallowed_amount": "0.00",
                    "payment_reference": f"NEFT-CONC-{idx}",
                    "settlement_date": date.today().isoformat(),
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"conc-set-{idx}-{uuid.uuid4()}",
            )
            return resp.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        settle_statuses = sorted(list(pool.map(_settle_worker, range(4))))
    assert settle_statuses == [201, 409, 409, 409], settle_statuses
    assert InsuranceSettlement.objects.filter(claim_id=claim_id).count() == 1

    # seed_demo idempotency check (scoped test-only DEBUG override)
    settings.DEBUG = True
    call_command("seed_demo")
    call_command("seed_demo")
    assert Permission.objects.filter(module_code="FR-INS").count() == 22
    assert (
        DocumentNumberSequence.objects.filter(
            document_type__in=(
                "INS_POLICY",
                "INS_ELIGIBILITY",
                "INS_PREAUTH",
                "INS_CLAIM",
                "INS_CLAIM_DOC",
                "INS_SETTLEMENT",
            ),
            financial_year="2026-27",
        ).count()
        == 6
    )
    assert Workspace.objects.count() == len(V4_PORTALS)


@pytest.mark.django_db
def test_settled_ipd_invoice_blocks_additional_patient_payment():
    from apps.common.exceptions import NextCareApiError
    from apps.payments.services import record_payment

    env, patient, invoice, claim = _approved_full_claim()
    response = env["fin_client"].post(
        f"/api/v1/insurance/claims/{claim.id}/settle/",
        {
            "settled_amount": str(invoice.net_amount),
            "payment_reference": "UTR-SYNTHETIC-FULL",
            "settlement_date": date.today().isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="settlement-full-01",
    )
    assert response.status_code == 201, response.content
    invoice.refresh_from_db()
    assert invoice.balance_due == Decimal("0.00")
    assert invoice.status == InvoiceStatus.PAID
    with pytest.raises(NextCareApiError) as denied:
        record_payment(
            invoice_id=invoice.id,
            patient_id=patient.id,
            amount=Decimal("1.00"),
            payment_method="cash",
            actor_user=env["bil_user"],
        )
    assert denied.value.status_code in (409, 422)
    assert not Payment.objects.filter(invoice=invoice).exists()


def _approved_full_claim():
    env = _setup_ins_env()
    patient = env["patient_1"]
    _, admission, invoice, _, _ = _create_admission_and_invoice(env, patient=patient)
    ownership = {
        "hospital": env["hospital"],
        "created_by": env["ins_user"],
        "updated_by": env["ins_user"],
    }
    insurer = InsurerMaster.objects.create(
        insurer_code="FULL",
        name="Synthetic payer",
        insurer_type=InsurerType.PRIVATE_INSURER,
        **ownership,
    )
    policy = PatientInsurancePolicy.objects.create(
        policy_record_number="POL-FULL",
        patient=patient,
        insurer=insurer,
        policy_number="FULL-1",
        valid_from=date.today() - timedelta(days=1),
        valid_to=date.today() + timedelta(days=30),
        sum_insured=invoice.net_amount,
        **ownership,
    )
    claim = InsuranceClaim.objects.create(
        claim_number="CLM-FULL",
        patient=patient,
        policy=policy,
        insurer=insurer,
        admission=admission,
        invoice=invoice,
        claimed_amount=invoice.net_amount,
        approved_amount=invoice.net_amount,
        receivable_amount=invoice.net_amount,
        status=ClaimStatus.APPROVED,
        **ownership,
    )
    return env, patient, invoice, claim


@pytest.mark.django_db(transaction=True)
def test_concurrent_full_settlement_and_patient_collection():
    from threading import Barrier

    env, patient, invoice, claim = _approved_full_claim()
    start = Barrier(2)

    def collect():
        try:
            client = APIClient()
            _attach_session(client, env["bil_user"], env["bil_grant"])
            start.wait(timeout=10)
            response = client.post(
                f"/api/v1/insurance/claims/{claim.pk}/collect-copay/",
                {"amount": "1.00", "payment_method": "cash"},
                format="json", HTTP_IDEMPOTENCY_KEY="concurrent-patient-copay",
            )
            return response.status_code
        finally:
            connections.close_all()

    def settle():
        try:
            client = APIClient()
            _attach_session(client, env["fin_user"], env["fin_grant"])
            start.wait(timeout=10)
            response = client.post(
                f"/api/v1/insurance/claims/{claim.pk}/settle/",
                {
                    "settled_amount": str(invoice.net_amount),
                    "payment_reference": "UTR-CONCURRENT",
                    "settlement_date": date.today().isoformat(),
                },
                format="json", HTTP_IDEMPOTENCY_KEY="concurrent-settlement",
            )
            return response.status_code
        finally:
            connections.close_all()

    claim.patient_copay_amount = Decimal("1.00")
    claim.save(update_fields=["patient_copay_amount"])
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(lambda fn: fn(), (collect, settle)))
    assert statuses == [201, 422], statuses
    settlements = InsuranceSettlement.objects.filter(invoice=invoice).count()
    payments = Payment.objects.filter(invoice=invoice).count()
    assert (settlements, payments) in {(0, 1), (1, 0)}


@pytest.mark.django_db
def test_ins_hospital_resolution_fails_closed_for_ambiguous_unscoped_grant():
    first = HospitalProfile.objects.create(
        hospital_code="INS-SCOPE-1",
        hospital_name="First Scope Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    second = HospitalProfile.objects.create(
        hospital_code="INS-SCOPE-2",
        hospital_name="Second Scope Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )

    request = SimpleNamespace(active_grant=None)
    with pytest.raises(NextCareApiError) as error:
        resolve_hospital(request)
    assert error.value.code == "HOSPITAL_SCOPE_UNRESOLVED"
    assert error.value.status_code == 409

    department = Department.objects.create(
        hospital=second,
        code="INS-SCOPE-DEPT",
        name="Second Hospital Department",
        is_clinical=False,
    )
    request.active_grant = SimpleNamespace(
        user_role=SimpleNamespace(department=department)
    )
    assert resolve_hospital(request).id == second.id
    assert resolve_hospital(request).id != first.id
