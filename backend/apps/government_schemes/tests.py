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
    ServiceCatalog,
)
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent, AuditOutcome
from apps.billing.models import Invoice, InvoiceStatus, InvoiceType
from apps.common.exceptions import NextCareApiError
from apps.emr.models import ClinicalNote, NoteStatus, NoteType
from apps.finance.models import (
    AccountType,
    FinanceAccount,
    FinancialPeriod,
    JournalEntry,
    JournalEntryStatus,
)
from apps.finance.services import consume_settlement_outbox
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
from apps.insurance.models import (
    InsuranceClaim,
    InsurerMaster,
    InsurerType,
    PatientInsurancePolicy,
)
from apps.integration.models import IntegrationOutbox, OutboxStatus
from apps.ipd.models import Admission, AdmissionStatus, InsurancePreauthStatus
from apps.medical_records.models import MedicalRecordIndex, MrdRecordSourceType
from apps.opd.models import Encounter, EncounterStatus
from apps.patients.models import (
    ConsentStatus,
    IdentityStatus,
    Patient,
    PatientConsent,
    PatientPortalDelegation,
    PatientType,
    PortalDelegationRelationship,
    PortalDelegationStatus,
    PortalDelegationVerificationStatus,
)
from apps.payments.models import Payment
from apps.rural_healthcare.models import (
    ConcessionCategory,
    GovernmentSchemeInfo,
    RuralConcessionTag,
)

from .models import (
    GovAuthStatus,
    GovBeneficiaryEnrollment,
    GovBeneficiaryVerificationStatus,
    GovClaimDocument,
    GovClaimDocumentCategory,
    GovClaimStatus,
    GovClaimStatusEvent,
    GovPatientContributionTrace,
    GovSchemeAuthorization,
    GovSchemeCategory,
    GovSchemeClaim,
    GovSchemeRuleConfig,
    GovSchemeSettlement,
    GovTreatmentPackage,
)
from .serializers import (
    GovBeneficiaryCreateSerializer,
    GovBeneficiarySerializer,
    GovClaimDocumentCreateSerializer,
    GovClaimDocumentSerializer,
    GovClaimStatusEventSerializer,
    GovContributionCollectSerializer,
    GovEnumSchemaCoverageSerializer,
    GovPatientContributionTraceSerializer,
    GovSchemeAuthCreateSerializer,
    GovSchemeAuthDecideSerializer,
    GovSchemeAuthSerializer,
    GovSchemeClaimCreateSerializer,
    GovSchemeClaimResubmitSerializer,
    GovSchemeClaimReviewSerializer,
    GovSchemeClaimSerializer,
    GovSchemeClaimSettleSerializer,
    GovSchemeClaimSubmitSerializer,
    GovSchemeRuleSerializer,
    GovSchemeRuleUpsertSerializer,
    GovSchemeSettlementSerializer,
    GovTreatmentPackageSerializer,
    GovTreatmentPackageUpsertSerializer,
)
from .services import resolve_hospital

PASSWORD = "synthetic-dev-password-only"

GOV_PERMISSIONS_ALL = [
    ("scheme_rule", PermissionAction.VIEW),
    ("scheme_rule", PermissionAction.CONFIGURE),
    ("package", PermissionAction.VIEW),
    ("package", PermissionAction.CONFIGURE),
    ("beneficiary", PermissionAction.VIEW),
    ("beneficiary", PermissionAction.CREATE),
    ("beneficiary", PermissionAction.APPROVE),
    ("authorization", PermissionAction.VIEW),
    ("authorization", PermissionAction.CREATE),
    ("authorization", PermissionAction.UPDATE),
    ("authorization", PermissionAction.APPROVE),
    ("claim", PermissionAction.VIEW),
    ("claim", PermissionAction.CREATE),
    ("claim", PermissionAction.UPDATE),
    ("claim", PermissionAction.APPROVE),
    ("claim_document", PermissionAction.CREATE),
    ("contribution", PermissionAction.CREATE),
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


def _setup_gov_env():
    fx = seed_appointment_fixtures()
    now = timezone.now()

    for doc_type, prefix in (
        ("GOV_BENEFICIARY", "GOVBEN"),
        ("GOV_AUTH", "GOVAUTH"),
        ("GOV_CLAIM", "GOVCLM"),
        ("GOV_CLAIM_DOC", "GOVDOC"),
        ("GOV_SETTLEMENT", "GOVSET"),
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

    for res, act in GOV_PERMISSIONS_ALL:
        _grant_perm(r01, "FR-GOV", res, act, ScopeType.HOSPITAL)
        _grant_perm(r10, "FR-GOV", res, act, ScopeType.HOSPITAL)
        _grant_perm(r11, "FR-GOV", res, act, ScopeType.HOSPITAL)
    _grant_perm(r10, "FR-INS", "claim", PermissionAction.CREATE, ScopeType.HOSPITAL)

    for res, act in (
        ("scheme_rule", PermissionAction.VIEW),
        ("package", PermissionAction.VIEW),
        ("beneficiary", PermissionAction.VIEW),
        ("beneficiary", PermissionAction.CREATE),
        ("authorization", PermissionAction.VIEW),
        ("authorization", PermissionAction.CREATE),
        ("authorization", PermissionAction.UPDATE),
        ("claim", PermissionAction.VIEW),
        ("claim", PermissionAction.CREATE),
        ("claim", PermissionAction.UPDATE),
        ("claim_document", PermissionAction.CREATE),
        ("contribution", PermissionAction.CREATE),
    ):
        _grant_perm(r05, "FR-GOV", res, act, ScopeType.HOSPITAL)

    for res in ("beneficiary", "authorization", "claim"):
        _grant_perm(r14, "FR-GOV", res, PermissionAction.VIEW, ScopeType.HOSPITAL)

    for res in ("scheme_rule", "package", "beneficiary", "authorization", "claim", "report"):
        _grant_perm(r15, "FR-GOV", res, PermissionAction.VIEW, ScopeType.HOSPITAL)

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

    gov_user, gov_grant, gov_client = _mk_actor("govadm", r01, ws_ins)
    fin_user, fin_grant, fin_client = _mk_actor("govfin", r11, ws_fin)
    auditor_user, auditor_grant, auditor_client = _mk_actor("govaud", r15, ws_qual)
    it_user, it_grant, it_client = _mk_actor("govit", r16, ws_adm)
    pat2_user, pat2_grant, pat2_client = _mk_actor(
        "govpat2", r14, ws_pat, id_type=IdentityType.PATIENT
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
        "gov_user": gov_user,
        "gov_grant": gov_grant,
        "gov_client": gov_client,
        "fin_user": fin_user,
        "fin_grant": fin_grant,
        "fin_client": fin_client,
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
        encounter_number=f"ENC-GOV-{uuid.uuid4().hex[:6].upper()}",
        patient=patient,
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        status=EncounterStatus.COMPLETED,
        created_by=env["doc_user_1"],
    )
    adm = Admission.objects.create(
        admission_number=f"IPD-GOV-{uuid.uuid4().hex[:6].upper()}",
        hospital=env["hospital"],
        patient=patient,
        encounter=enc,
        department=env["opd_dept"],
        admitting_doctor=env["doc_profile_1"],
        attending_doctor=env["doc_profile_1"],
        provisional_diagnosis="Gallstone Cholecystitis",
        status=AdmissionStatus.ADMITTED,
        bed_exception_approved=True,
        bed_exception_reason="ER surgical stabilization bay",
        bed_exception_approved_by=env["doc_user_1"],
        created_by=env["doc_user_1"],
    )
    inv = Invoice.objects.create(
        hospital=env["hospital"],
        invoice_number=f"INV-GOV-{uuid.uuid4().hex[:6].upper()}",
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
        record_number=f"MRD-GOV-{uuid.uuid4().hex[:6].upper()}",
        hospital=env["hospital"],
        patient=patient,
        encounter=enc,
        department=env["opd_dept"],
        record_source_type=MrdRecordSourceType.OPD_ENCOUNTER,
        created_by=env["gov_user"],
        updated_by=env["gov_user"],
    )
    return enc, adm, inv, cnote, mrd


@pytest.mark.django_db
def test_gov_models_non_deletable_constraints_and_serializers():
    env = _setup_gov_env()
    _, adm, inv, cnote, _ = _create_admission_and_invoice(env, patient=env["patient_1"])

    for s_cls in (
        GovSchemeRuleSerializer,
        GovSchemeRuleUpsertSerializer,
        GovTreatmentPackageSerializer,
        GovTreatmentPackageUpsertSerializer,
        GovBeneficiarySerializer,
        GovBeneficiaryCreateSerializer,
        GovSchemeAuthSerializer,
        GovSchemeAuthCreateSerializer,
        GovSchemeAuthDecideSerializer,
        GovClaimDocumentSerializer,
        GovClaimDocumentCreateSerializer,
        GovClaimStatusEventSerializer,
        GovSchemeSettlementSerializer,
        GovPatientContributionTraceSerializer,
        GovSchemeClaimSerializer,
        GovSchemeClaimCreateSerializer,
        GovSchemeClaimSubmitSerializer,
        GovSchemeClaimReviewSerializer,
        GovSchemeClaimResubmitSerializer,
        GovContributionCollectSerializer,
        GovSchemeClaimSettleSerializer,
        GovEnumSchemaCoverageSerializer,
    ):
        assert len(s_cls().fields) >= 1

    now = timezone.now()
    scheme_info = GovernmentSchemeInfo.objects.create(
        hospital=env["hospital"],
        scheme_code="AB-PMJAY",
        name_en="Ayushman Bharat PM-JAY",
        official_authority="National Health Authority",
        eligibility_summary_en="SECC eligible families",
        approved_by=env["gov_user"],
        approved_at=now,
        created_by=env["gov_user"],
        updated_by=env["gov_user"],
    )
    rule = GovSchemeRuleConfig.objects.create(
        hospital=env["hospital"],
        scheme_info=scheme_info,
        scheme_category=GovSchemeCategory.CENTRAL_HEALTH,
        coverage_cap_per_family_annual=Decimal("500000.00"),
        coverage_cap_per_episode=Decimal("100000.00"),
        effective_from=date.today() - timedelta(days=30),
        created_by=env["gov_user"],
        updated_by=env["gov_user"],
    )
    pkg = GovTreatmentPackage.objects.create(
        hospital=env["hospital"],
        scheme_info=scheme_info,
        package_code="PMJAY-SURG-01",
        package_name_en="Laparoscopic Cholecystectomy",
        linked_service=env["svc_gen"] if isinstance(env["svc_gen"], ServiceCatalog) else None,
        approved_package_rate=Decimal("25000.00"),
        created_by=env["gov_user"],
        updated_by=env["gov_user"],
    )
    ben = GovBeneficiaryEnrollment.objects.create(
        beneficiary_record_number="GOVBEN-2026-000001",
        hospital=env["hospital"],
        patient=env["patient_1"],
        scheme_info=scheme_info,
        beneficiary_scheme_id="PMJAY-AP-112233",
        valid_from=date.today() - timedelta(days=10),
        valid_to=date.today() + timedelta(days=180),
        verification_status=GovBeneficiaryVerificationStatus.MANUAL_CARD_SIGHTED,
        is_eligibility_verified=False,
        checked_at=now,
        checked_by=env["gov_user"],
    )
    auth = GovSchemeAuthorization.objects.create(
        authorization_number="GOVAUTH-2026-000001",
        hospital=env["hospital"],
        patient=env["patient_1"],
        scheme_info=scheme_info,
        beneficiary=ben,
        package=pkg,
        admission=adm,
        requested_amount=Decimal("4500.00"),
        clinical_justification="Laparoscopic surgery required",
        status=GovAuthStatus.DRAFT,
        created_by=env["gov_user"],
        updated_by=env["gov_user"],
    )
    claim = GovSchemeClaim.objects.create(
        claim_number="GOVCLM-2026-000001",
        hospital=env["hospital"],
        patient=env["patient_1"],
        scheme_info=scheme_info,
        beneficiary=ben,
        package=pkg,
        admission=adm,
        invoice=inv,
        authorization=auth,
        claimed_amount=Decimal("4500.00"),
        approved_amount=Decimal("4000.00"),
        status=GovClaimStatus.APPROVED,
        created_by=env["gov_user"],
        updated_by=env["gov_user"],
    )
    hist = GovClaimStatusEvent.objects.create(
        claim=claim,
        from_status=GovClaimStatus.SUBMITTED,
        to_status=GovClaimStatus.APPROVED,
        event_type="claim_approved",
        actor=env["gov_user"],
        occurred_at=now,
    )
    doc = GovClaimDocument.objects.create(
        document_number="GOVDOC-2026-000001",
        hospital=env["hospital"],
        claim=claim,
        patient=env["patient_1"],
        document_category=GovClaimDocumentCategory.DISCHARGE_SUMMARY,
        title="Discharge Summary PDF",
        emr_clinical_note_id=cnote.id,
        uploaded_by=env["gov_user"],
    )
    settlement = GovSchemeSettlement.objects.create(
        settlement_number="GOVSET-2026-000001",
        hospital=env["hospital"],
        claim=claim,
        invoice=inv,
        scheme_info=scheme_info,
        approved_amount_snapshot=Decimal("4000.00"),
        settled_amount=Decimal("3900.00"),
        tds_or_deduction_amount=Decimal("100.00"),
        treasury_payment_reference="PFMS-AB-2026-01",
        settlement_date=date.today(),
        outbox_event_id=uuid.uuid4(),
        settled_by=env["gov_user"],
    )
    pay = Payment.objects.create(
        payment_number="PAY-GOV-TST-01",
        receipt_number="RCP-GOV-TST-01",
        invoice=inv,
        patient_id=env["patient_1"].id,
        amount=Decimal("1000.00"),
        payment_method="cash",
        invoice_net_amount_snapshot=Decimal("5000.00"),
        invoice_balance_before=Decimal("5000.00"),
        invoice_balance_after=Decimal("4000.00"),
        recorded_by=env["gov_user"],
        paid_at=now,
    )
    contrib = GovPatientContributionTrace.objects.create(
        hospital=env["hospital"],
        claim=claim,
        payment=pay,
        amount=Decimal("1000.00"),
        recorded_by=env["gov_user"],
    )

    for model_cls, obj in (
        (GovSchemeRuleConfig, rule),
        (GovTreatmentPackage, pkg),
        (GovBeneficiaryEnrollment, ben),
        (GovSchemeAuthorization, auth),
        (GovSchemeClaim, claim),
        (GovClaimStatusEvent, hist),
        (GovClaimDocument, doc),
        (GovSchemeSettlement, settlement),
        (GovPatientContributionTrace, contrib),
    ):
        with pytest.raises(PermissionError):
            obj.delete()
        with pytest.raises(PermissionError):
            model_cls.objects.filter(id=obj.id).delete()

    with pytest.raises(IntegrityError), transaction.atomic():
        GovBeneficiaryEnrollment.objects.create(
            beneficiary_record_number="GOVBEN-BAD-01",
            hospital=env["hospital"],
            patient=env["patient_1"],
            scheme_info=scheme_info,
            beneficiary_scheme_id="PMJAY-BAD-01",
            valid_from=date.today(),
            valid_to=date.today() + timedelta(days=10),
            verification_status=GovBeneficiaryVerificationStatus.MANUAL_CARD_SIGHTED,
            is_eligibility_verified=True,
            checked_at=now,
            checked_by=env["gov_user"],
        )

    local_auth = GovSchemeAuthorization.objects.create(
        authorization_number="GOVAUTH-LOCAL-DECISION",
        hospital=env["hospital"],
        patient=env["patient_1"],
        scheme_info=scheme_info,
        beneficiary=ben,
        requested_amount=Decimal("1000.00"),
        approved_amount=Decimal("900.00"),
        clinical_justification="Local hospital review without a portal reference",
        status=GovAuthStatus.APPROVED,
        govt_auth_reference="",
        created_by=env["gov_user"],
        updated_by=env["gov_user"],
    )
    assert local_auth.govt_auth_reference == ""

    with pytest.raises(IntegrityError), transaction.atomic():
        GovSchemeClaim.objects.create(
            claim_number="GOVCLM-DUP-INV",
            hospital=env["hospital"],
            patient=env["patient_1"],
            scheme_info=scheme_info,
            beneficiary=ben,
            invoice=inv,
            claimed_amount=Decimal("1000.00"),
            created_by=env["gov_user"],
            updated_by=env["gov_user"],
        )


@pytest.mark.django_db
def test_gov_scheme_reuse_package_limits_beneficiary_verification_and_ipd_sync():
    env = _setup_gov_env()
    _, adm, _, _, _ = _create_admission_and_invoice(env, patient=env["patient_1"])

    # Pre-existing FR-RUR GovernmentSchemeInfo + RuralConcessionTag (must be reused, not duplicated)
    rur_scheme = GovernmentSchemeInfo.objects.create(
        hospital=env["hospital"],
        scheme_code="AAROGYASRI",
        name_en="Dr. YSR Aarogyasri",
        name_te="ఆరోగ్యశ్రీ",
        official_authority="State Health Trust",
        eligibility_summary_en="White ration card households",
        approved_by=env["gov_user"],
        approved_at=timezone.now(),
        created_by=env["gov_user"],
        updated_by=env["gov_user"],
    )
    rur_tag = RuralConcessionTag.objects.create(
        tag_number="RCON-GOV-001",
        hospital=env["hospital"],
        patient=env["patient_1"],
        scheme_info=rur_scheme,
        concession_category=ConcessionCategory.GOVT_SCHEME_BENEFICIARY,
        supporting_reference_number="WAP-99881122",
        tagged_by=env["rec_user"],
    )

    sch_res = env["gov_client"].post(
        "/api/v1/government-schemes/schemes/",
        {
            "scheme_info_id": str(rur_scheme.id),
            "scheme_category": "state_health",
            "payer_category": "GOVT_SCHEME",
            "coverage_cap_per_family_annual": "10000.00",
            "coverage_cap_per_episode": "4500.00",
            "default_patient_copay_pct": "10.00",
            "effective_from": (date.today() - timedelta(days=5)).isoformat(),
            "effective_to": (date.today() + timedelta(days=365)).isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-sch-{uuid.uuid4()}",
    )
    assert sch_res.status_code == 201, _err_ctx(sch_res)
    assert GovernmentSchemeInfo.objects.filter(hospital=env["hospital"]).count() == 1
    assert _data(sch_res)["scheme_code"] == "AAROGYASRI"

    pkg_res = env["gov_client"].post(
        "/api/v1/government-schemes/packages/",
        {
            "scheme_info_id": str(rur_scheme.id),
            "package_code": "AAR-SURG-101",
            "package_name_en": "Cholecystectomy Surgical Package",
            "package_name_te": "గాల్ బ్లాడర్ శస్త్రచికిత్స ప్యాకేజీ",
            "linked_service_id": str(env["svc_gen"].id),
            "approved_package_rate": "4200.00",
            "default_copay_amount": "0.00",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-pkg-{uuid.uuid4()}",
    )
    assert pkg_res.status_code == 201, _err_ctx(pkg_res)
    pkg_id = _data(pkg_res)["id"]

    # Documented manual beneficiary linked to FR-RUR concession tag; tamper flag ignored
    ben_key = f"gov-ben-{uuid.uuid4()}"
    ben_payload = {
        "patient_id": str(env["patient_1"].id),
        "scheme_info_id": str(rur_scheme.id),
        "rural_concession_tag_id": str(rur_tag.id),
        "beneficiary_scheme_id": "WAP-99881122",
        "household_head_name": "Kiran Rao",
        "valid_from": (date.today() - timedelta(days=5)).isoformat(),
        "valid_to": (date.today() + timedelta(days=180)).isoformat(),
        "verification_status": "documented_unverified",
        "is_eligibility_verified": True,
        "remarks": "Ration card documented for local review",
    }
    ben_res = env["rec_client"].post(
        "/api/v1/government-schemes/beneficiaries/",
        ben_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=ben_key,
    )
    assert ben_res.status_code == 201, _err_ctx(ben_res)
    ben_data = _data(ben_res)
    ben_id = ben_data["id"]
    assert ben_data["is_eligibility_verified"] is False
    assert ben_data["verification_status"] == GovBeneficiaryVerificationStatus.DOCUMENTED_UNVERIFIED

    unauthorized_status = env["rec_client"].post(
        "/api/v1/government-schemes/beneficiaries/",
        {**ben_payload, "verification_status": "manual_card_sighted"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-ben-bypass-{uuid.uuid4()}",
    )
    assert unauthorized_status.status_code == 400, _err_ctx(unauthorized_status)
    reviewed = env["gov_client"].post(
        f"/api/v1/government-schemes/beneficiaries/{ben_id}/review/",
        {"verification_status": "manual_card_sighted", "review_notes": "Physical card sighted by reviewer."},
        format="json",
    )
    assert reviewed.status_code == 200, _err_ctx(reviewed)
    assert _data(reviewed)["verification_status"] == GovBeneficiaryVerificationStatus.MANUAL_CARD_SIGHTED
    assert _data(reviewed)["is_eligibility_verified"] is False

    # Replay & payload mismatch check
    ben_rep = env["rec_client"].post(
        "/api/v1/government-schemes/beneficiaries/",
        ben_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=ben_key,
    )
    assert ben_rep.status_code == 200, _err_ctx(ben_rep)
    assert str(_data(ben_rep)["id"]) == str(ben_id)

    # External verification endpoint MUST fail closed 424
    ext_res = env["gov_client"].post(
        f"/api/v1/government-schemes/beneficiaries/{ben_id}/verify-external/",
        {},
        format="json",
    )
    assert ext_res.status_code == 424, _err_ctx(ext_res)
    assert ext_res.data["error"]["code"] == "GOV_EXTERNAL_PORTAL_UNAVAILABLE"

    # Package rate enforcement (requested > approved_package_rate 4200 -> 422)
    over_pkg = env["rec_client"].post(
        "/api/v1/government-schemes/authorizations/",
        {
            "patient_id": str(env["patient_1"].id),
            "beneficiary_id": ben_id,
            "package_id": pkg_id,
            "admission_id": str(adm.id),
            "requested_amount": "4300.00",
            "clinical_justification": "Exceeds package limit test",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-au-over-{uuid.uuid4()}",
    )
    assert over_pkg.status_code == 422, _err_ctx(over_pkg)
    assert over_pkg.data["error"]["code"] == "EXCEEDS_PACKAGE_RATE"

    au_res = env["rec_client"].post(
        "/api/v1/government-schemes/authorizations/",
        {
            "patient_id": str(env["patient_1"].id),
            "beneficiary_id": ben_id,
            "package_id": pkg_id,
            "admission_id": str(adm.id),
            "requested_amount": "4200.00",
            "clinical_justification": "Elective surgical package",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-au-ok-{uuid.uuid4()}",
    )
    assert au_res.status_code == 201, _err_ctx(au_res)
    au_id = _data(au_res)["id"]

    assert (
        env["rec_client"]
        .post(
            f"/api/v1/government-schemes/authorizations/{au_id}/submit/",
            {},
            format="json",
        )
        .status_code
        == 200
    )
    dec_res = env["gov_client"].post(
        f"/api/v1/government-schemes/authorizations/{au_id}/decide/",
        {
            "decision": "partially_approved",
            "approved_amount": "4000.00",
            "govt_auth_reference": "AAR-TRUST-8891",
            "decision_notes": "Approved under surgical package",
        },
        format="json",
    )
    assert dec_res.status_code == 200, _err_ctx(dec_res)
    assert _data(dec_res)["approved_amount"] == "4000.00"
    assert _data(dec_res)["decision_origin"] == "local_hospital_review_only"

    adm.refresh_from_db()
    assert adm.insurance_payer_category == "GOVT_SCHEME"
    assert adm.insurance_preauth_reference == _data(au_res)["authorization_number"]
    assert adm.insurance_preauth_status == InsurancePreauthStatus.PENDING
    assert IntegrationOutbox.objects.filter(event_type="gov.authorization.decided.v1").exists()

    # FR-RUR concession review still fails closed 424 FR_GOV_SERVICE_UNAVAILABLE
    _grant_perm(Role.objects.get(code="R-10"), "FR-RUR", "concession_tag", PermissionAction.APPROVE)
    rur_fail = env["bil_client"].post(
        f"/api/v1/rural/concessions/{rur_tag.id}/review/",
        {"verification_status": "verified_external_gov"},
        format="json",
    )
    assert rur_fail.status_code == 424, _err_ctx(rur_fail)
    assert rur_fail.data["error"]["code"] == "FR_GOV_SERVICE_UNAVAILABLE"

    # Multi-enrollment annual family cap cannot be bypassed (4000 approved + 4000 + 2500 > 10000)
    ben_dup_res = env["rec_client"].post(
        "/api/v1/government-schemes/beneficiaries/",
        {
            "patient_id": str(env["patient_1"].id),
            "scheme_info_id": str(rur_scheme.id),
            "beneficiary_scheme_id": "WAP-ALT-FAMILY-02",
            "valid_from": (date.today() - timedelta(days=5)).isoformat(),
            "valid_to": (date.today() + timedelta(days=180)).isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-ben-dup-{uuid.uuid4()}",
    )
    assert ben_dup_res.status_code == 201, _err_ctx(ben_dup_res)
    ben_dup_id = _data(ben_dup_res)["id"]
    au2 = _data(
        env["rec_client"].post(
            "/api/v1/government-schemes/authorizations/",
            {
                "patient_id": str(env["patient_1"].id),
                "beneficiary_id": ben_dup_id,
                "requested_amount": "4000.00",
                "clinical_justification": "Second procedure under alt enrollment",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-au2-{uuid.uuid4()}",
        )
    )["id"]
    assert env["rec_client"].post(f"/api/v1/government-schemes/authorizations/{au2}/submit/", {}, format="json").status_code == 200
    assert (
        env["gov_client"]
        .post(
            f"/api/v1/government-schemes/authorizations/{au2}/decide/",
            {"decision": "approved", "approved_amount": "4000.00"},
            format="json",
        )
        .status_code
        == 200
    )
    cap_bypass = env["rec_client"].post(
        "/api/v1/government-schemes/authorizations/",
        {
            "patient_id": str(env["patient_1"].id),
            "beneficiary_id": ben_dup_id,
            "requested_amount": "2500.00",
            "clinical_justification": "Exceeds remaining 2000 annual family balance",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-au3-cap-{uuid.uuid4()}",
    )
    assert cap_bypass.status_code == 422, _err_ctx(cap_bypass)
    assert cap_bypass.data["error"]["code"] == "EXCEEDS_SCHEME_ANNUAL_CAP"

    # Rejected beneficiary cannot authorize
    rej_ben_id = _data(
        env["rec_client"].post(
            "/api/v1/government-schemes/beneficiaries/",
            {
                "patient_id": str(env["patient_2"].id),
                "scheme_info_id": str(rur_scheme.id),
                "beneficiary_scheme_id": "WAP-REJ-01",
                "valid_from": (date.today() - timedelta(days=5)).isoformat(),
                "valid_to": (date.today() + timedelta(days=30)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-ben-rej-{uuid.uuid4()}",
        )
    )["id"]
    reject_ben = env["gov_client"].post(
        f"/api/v1/government-schemes/beneficiaries/{rej_ben_id}/review/",
        {"verification_status": "rejected", "review_notes": "Evidence did not meet the documented criteria."},
        format="json",
    )
    assert reject_ben.status_code == 200, _err_ctx(reject_ben)
    assert _data(reject_ben)["is_eligibility_verified"] is False
    rej_au = env["rec_client"].post(
        "/api/v1/government-schemes/authorizations/",
        {
            "patient_id": str(env["patient_2"].id),
            "beneficiary_id": rej_ben_id,
            "requested_amount": "1000.00",
            "clinical_justification": "Rejected beneficiary check",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-au-rej-{uuid.uuid4()}",
    )
    assert rej_au.status_code == 409, _err_ctx(rej_au)
    assert rej_au.data["error"]["code"] == "BENEFICIARY_VERIFICATION_REJECTED"


@pytest.mark.django_db
def test_gov_claim_lifecycle_documents_contribution_settlement_reconcile_and_utilization(settings):
    env = _setup_gov_env()
    _, adm, inv, cnote, mrd = _create_admission_and_invoice(
        env, patient=env["patient_1"], net_amount=Decimal("5000.00")
    )

    sch_data = _data(
        env["gov_client"].post(
            "/api/v1/government-schemes/schemes/",
            {
                "scheme_code": "AB-PMJAY",
                "name_en": "Ayushman Bharat PM-JAY",
                "name_te": "ఆయుష్మాన్ భారత్",
                "official_authority": "National Health Authority",
                "eligibility_summary_en": "SECC families",
                "coverage_cap_per_family_annual": "500000.00",
                "coverage_cap_per_episode": "100000.00",
                "effective_from": (date.today() - timedelta(days=5)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-sch2-{uuid.uuid4()}",
        )
    )
    scheme_info_id = sch_data["scheme_info"]
    ben_id = _data(
        env["rec_client"].post(
            "/api/v1/government-schemes/beneficiaries/",
            {
                "patient_id": str(env["patient_1"].id),
                "scheme_info_id": scheme_info_id,
                "beneficiary_scheme_id": "PMJAY-CARD-5566",
                "valid_from": (date.today() - timedelta(days=5)).isoformat(),
                "valid_to": (date.today() + timedelta(days=90)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-ben2-{uuid.uuid4()}",
        )
    )["id"]

    clm_res = env["bil_client"].post(
        "/api/v1/government-schemes/claims/",
        {
            "patient_id": str(env["patient_1"].id),
            "beneficiary_id": ben_id,
            "invoice_id": str(inv.id),
            "admission_id": str(adm.id),
            "claimed_amount": "5000.00",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-clm-{uuid.uuid4()}",
    )
    assert clm_res.status_code == 201, _err_ctx(clm_res)
    claim_id = _data(clm_res)["id"]

    # Document required before submission
    sub0 = env["bil_client"].post(
        f"/api/v1/government-schemes/claims/{claim_id}/submit/",
        {},
        format="json",
    )
    assert sub0.status_code == 409, _err_ctx(sub0)
    assert sub0.data["error"]["code"] == "CLAIM_DOCUMENTS_REQUIRED"

    # External DocumentFile fails closed 424
    ext_doc = env["bil_client"].post(
        f"/api/v1/government-schemes/claims/{claim_id}/documents/",
        {
            "document_category": "scheme_card",
            "title": "External Binary Upload",
            "external_document_file_id": str(uuid.uuid4()),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-doc-ext-{uuid.uuid4()}",
    )
    assert ext_doc.status_code == 424, _err_ctx(ext_doc)
    assert ext_doc.data["error"]["code"] == "DOCUMENT_SERVICE_UNAVAILABLE"

    attachment_url = f"/api/v1/government-schemes/claims/{claim_id}/documents/"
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

    assert (
        env["bil_client"]
        .post(
            f"/api/v1/government-schemes/claims/{claim_id}/documents/",
            {
                "document_category": "discharge_summary",
                "title": "Signed Discharge Summary",
                "emr_clinical_note_id": str(cnote.id),
                "mrd_record_index_id": str(mrd.id),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-doc1-{uuid.uuid4()}",
        )
        .status_code
        == 201
    )

    # submit_to_external_portal=True fails closed 424
    sub_ext = env["bil_client"].post(
        f"/api/v1/government-schemes/claims/{claim_id}/submit/",
        {"submit_to_external_portal": True},
        format="json",
    )
    assert sub_ext.status_code == 424, _err_ctx(sub_ext)

    sub_ok = env["bil_client"].post(
        f"/api/v1/government-schemes/claims/{claim_id}/submit/",
        {"notes": "Submitted to local hospital review only"},
        format="json",
    )
    assert sub_ok.status_code == 200, _err_ctx(sub_ok)
    assert _data(sub_ok)["submission_origin"] == "local_hospital_record_only"
    assert _data(sub_ok)["portal_claim_reference"] == ""

    # Reject -> Resubmit -> Approve
    assert (
        env["fin_client"]
        .post(
            f"/api/v1/government-schemes/claims/{claim_id}/review/",
            {"decision": "rejected", "reason_or_notes": "Attach breakup"},
            format="json",
        )
        .status_code
        == 200
    )
    resub = env["bil_client"].post(
        f"/api/v1/government-schemes/claims/{claim_id}/resubmit/",
        {"claimed_amount": "5000.00", "notes": "Re-verified discharge note"},
        format="json",
    )
    assert resub.status_code == 200, _err_ctx(resub)
    assert _data(resub)["resubmission_count"] == 1

    app_res = env["fin_client"].post(
        f"/api/v1/government-schemes/claims/{claim_id}/review/",
        {
            "decision": "approved",
            "approved_amount": "4500.00",
            "patient_contribution_amount": "500.00",
            "disallowed_amount": "0.00",
        },
        format="json",
    )
    assert app_res.status_code == 200, _err_ctx(app_res)
    assert _data(app_res)["review_origin"] == "local_hospital_review_only"

    from apps.billing.test_governed_adjustments import exercise_payer_correction

    exercise_payer_correction(env, settings, GovSchemeClaim.objects.get(pk=claim_id), "FR-GOV")

    # Patient contribution through FR-PAY
    contrib_res = env["bil_client"].post(
        f"/api/v1/government-schemes/claims/{claim_id}/collect-contribution/",
        {
            "amount": "500.00",
            "payment_method": "upi",
            "transaction_reference": "UPI-GOV-500",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-con-{uuid.uuid4()}",
    )
    assert contrib_res.status_code == 201, _err_ctx(contrib_res)
    assert _data(contrib_res)["payment_number"].startswith("PAY-")

    # post_to_finance=True fails closed 424
    settle_424 = env["fin_client"].post(
        f"/api/v1/government-schemes/claims/{claim_id}/settle/",
        {
            "settled_amount": "4300.00",
            "tds_or_deduction_amount": "200.00",
            "treasury_payment_reference": "PFMS-424",
            "settlement_date": date.today().isoformat(),
            "post_to_finance": True,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-s424-{uuid.uuid4()}",
    )
    assert settle_424.status_code == 424, _err_ctx(settle_424)
    assert settle_424.data["error"]["code"] == "FR_FIN_LEDGER_UNAVAILABLE"

    settle_ok = env["fin_client"].post(
        f"/api/v1/government-schemes/claims/{claim_id}/settle/",
        {
            "settled_amount": "4300.00",
            "tds_or_deduction_amount": "200.00",
            "disallowed_amount": "0.00",
            "treasury_payment_reference": "PFMS-2026-991",
            "settlement_date": date.today().isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-sok-{uuid.uuid4()}",
    )
    assert settle_ok.status_code == 201, _err_ctx(settle_ok)
    set_data = _data(settle_ok)
    assert set_data["settlement_number"].startswith("GOVSET-")
    assert set_data["finance_posting_status"] == "pending_fr_fin_posting"

    for evt_type in (
        "gov.claim.submitted.v1",
        "gov.claim.settled.v1",
        "gov.receivable.recognized.v1",
        "gov.invoice_reconciliation_requested.v1",
    ):
        assert IntegrationOutbox.objects.filter(event_type=evt_type).exists(), evt_type

    rec_res = env["bil_client"].get(f"/api/v1/government-schemes/claims/{claim_id}/reconcile/")
    assert rec_res.status_code == 200, _err_ctx(rec_res)
    rec_data = _data(rec_res)
    assert rec_data["net_patient_payments"] == "500.00"
    assert rec_data["settled_amount"] == "4300.00"
    assert rec_data["tds_or_deduction_amount"] == "200.00"
    assert rec_data["residual_unreconciled_balance"] == "0.00"
    assert rec_data["reconciliation_status"] == "reconciled"
    assert rec_data["invoice_balance_due"] == "0.00"
    from unittest.mock import patch

    with patch("apps.government_schemes.services.settled_invoice_credit", return_value=Decimal("4500.01")):
        mismatch = _data(env["bil_client"].get(f"/api/v1/government-schemes/claims/{claim_id}/reconcile/"))
        assert mismatch["reconciliation_status"] == "balance_mismatch"
        assert mismatch["residual_unreconciled_balance"] == "-0.01"

    util_res = env["fin_client"].get("/api/v1/government-schemes/utilization/")
    assert util_res.status_code == 200, _err_ctx(util_res)
    rows = _data(util_res)
    assert len(rows) == 1
    assert rows[0]["scheme_code"] == "AB-PMJAY"
    assert str(rows[0]["total_settled_amount"]) == "4300.00"
    assert rows[0]["claim_status_counts"][GovClaimStatus.SETTLED] == 1
    assert rows[0]["total_patient_contribution_assessed"] == "500.00"
    assert rows[0]["total_patient_contribution_collected"] == "500.00"
    assert rows[0]["settlement_amount_semantics"] == "recorded_settlement_advice_not_bank_receipt"
    filtered_util = env["fin_client"].get(
        f"/api/v1/government-schemes/utilization/?scheme_info_id={scheme_info_id}&created_from={date.today().isoformat()}&created_to={date.today().isoformat()}"
    )
    assert filtered_util.status_code == 200, _err_ctx(filtered_util)
    assert len(_data(filtered_util)) == 1
    invalid_util = env["fin_client"].get(
        "/api/v1/government-schemes/utilization/?created_from=not-a-date"
    )
    assert invalid_util.status_code == 400, _err_ctx(invalid_util)


@pytest.mark.django_db
def test_gov_rbac_portal_delegation_overpayment_and_ins_exclusion():
    env = _setup_gov_env()
    _, adm1, inv1, cnote1, _ = _create_admission_and_invoice(env, patient=env["patient_1"])
    _, _, inv2, _, _ = _create_admission_and_invoice(env, patient=env["patient_2"])

    scheme_id = _data(
        env["gov_client"].post(
            "/api/v1/government-schemes/schemes/",
            {
                "scheme_code": "EHS-AP",
                "name_en": "Employee Health Scheme",
                "official_authority": "Dr YSR EHS",
                "eligibility_summary_en": "Govt employees",
                "effective_from": (date.today() - timedelta(days=5)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-rb-s-{uuid.uuid4()}",
        )
    )["scheme_info"]
    ben_id = _data(
        env["rec_client"].post(
            "/api/v1/government-schemes/beneficiaries/",
            {
                "patient_id": str(env["patient_1"].id),
                "scheme_info_id": scheme_id,
                "beneficiary_scheme_id": "EHS-001",
                "valid_from": (date.today() - timedelta(days=5)).isoformat(),
                "valid_to": (date.today() + timedelta(days=60)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-rb-b-{uuid.uuid4()}",
        )
    )["id"]

    # Mutual exclusion with FR-INS claim on same invoice (inv2 already claimed by INS)
    ins_master = InsurerMaster.objects.create(
        hospital=env["hospital"],
        insurer_code="INS-LOCK",
        name="Insurer Lock",
        insurer_type=InsurerType.PRIVATE_INSURER,
        created_by=env["gov_user"],
        updated_by=env["gov_user"],
    )
    ins_pol = PatientInsurancePolicy.objects.create(
        policy_record_number="POL-LOCK-01",
        hospital=env["hospital"],
        patient=env["patient_2"],
        insurer=ins_master,
        policy_number="LOCK-999",
        valid_from=date.today() - timedelta(days=5),
        valid_to=date.today() + timedelta(days=90),
        created_by=env["gov_user"],
        updated_by=env["gov_user"],
    )
    InsuranceClaim.objects.create(
        claim_number="CLM-LOCK-01",
        hospital=env["hospital"],
        patient=env["patient_2"],
        policy=ins_pol,
        insurer=ins_master,
        invoice=inv2,
        claimed_amount=Decimal("1000.00"),
        created_by=env["gov_user"],
        updated_by=env["gov_user"],
    )
    ben2_id = _data(
        env["rec_client"].post(
            "/api/v1/government-schemes/beneficiaries/",
            {
                "patient_id": str(env["patient_2"].id),
                "scheme_info_id": scheme_id,
                "beneficiary_scheme_id": "EHS-002",
                "valid_from": (date.today() - timedelta(days=5)).isoformat(),
                "valid_to": (date.today() + timedelta(days=60)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-rb-b2-{uuid.uuid4()}",
        )
    )["id"]
    dup_ins = env["bil_client"].post(
        "/api/v1/government-schemes/claims/",
        {
            "patient_id": str(env["patient_2"].id),
            "beneficiary_id": ben2_id,
            "invoice_id": str(inv2.id),
            "claimed_amount": "1000.00",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-rb-dup-{uuid.uuid4()}",
    )
    assert dup_ins.status_code == 409, _err_ctx(dup_ins)
    assert dup_ins.data["error"]["code"] == "INVOICE_ALREADY_CLAIMED_IN_FR_INS"

    clm_res = env["bil_client"].post(
        "/api/v1/government-schemes/claims/",
        {
            "patient_id": str(env["patient_1"].id),
            "beneficiary_id": ben_id,
            "invoice_id": str(inv1.id),
            "admission_id": str(adm1.id),
            "claimed_amount": "2000.00",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-rb-c1-{uuid.uuid4()}",
    )
    assert clm_res.status_code == 201, _err_ctx(clm_res)
    clm_id = _data(clm_res)["id"]

    # GOV -> INS mutual exclusion: existing GovSchemeClaim blocks FR-INS claim on same invoice (409)
    p1_ins_pol = PatientInsurancePolicy.objects.create(
        policy_record_number="POL-GOV-REV-01",
        hospital=env["hospital"],
        patient=env["patient_1"],
        insurer=ins_master,
        policy_number="REV-001",
        valid_from=date.today() - timedelta(days=5),
        valid_to=date.today() + timedelta(days=90),
        created_by=env["gov_user"],
        updated_by=env["gov_user"],
    )
    gov_to_ins = env["bil_client"].post(
        "/api/v1/insurance/claims/",
        {
            "patient_id": str(env["patient_1"].id),
            "policy_id": str(p1_ins_pol.id),
            "invoice_id": str(inv1.id),
            "claimed_amount": "2000.00",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-to-ins-{uuid.uuid4()}",
    )
    assert gov_to_ins.status_code == 409, _err_ctx(gov_to_ins)
    assert gov_to_ins.data["error"]["code"] == "INVOICE_ALREADY_CLAIMED_IN_FR_GOV"
    assert InsuranceClaim.objects.filter(invoice=inv1).count() == 0

    # R-14 patient isolation & delegated scope_billing
    assert env["pat1_client"].get(f"/api/v1/government-schemes/claims/{clm_id}/").status_code == 200
    assert env["pat2_client"].get(f"/api/v1/government-schemes/claims/{clm_id}/").status_code == 403
    assert (
        env["pat1_client"]
        .get("/api/v1/government-schemes/utilization/")
        .status_code
        == 403
    )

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
    assert (
        env["pat2_client"].get(f"/api/v1/government-schemes/claims/{clm_id}/", **ctx_hdr).status_code
        == 403
    )
    delegation.scope_billing = True
    delegation.save(update_fields=["scope_billing"])
    assert (
        env["pat2_client"].get(f"/api/v1/government-schemes/claims/{clm_id}/", **ctx_hdr).status_code
        == 200
    )

    # Prior patient payment leaves 500 INR unpaid -> 1000 INR settlement blocked (422)
    Payment.objects.create(
        payment_number="PAY-GOV-OVP-01",
        receipt_number="RCP-GOV-OVP-01",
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
            f"/api/v1/government-schemes/claims/{clm_id}/documents/",
            {
                "document_category": "discharge_summary",
                "title": "Discharge Summary",
                "emr_clinical_note_id": str(cnote1.id),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-rb-d1-{uuid.uuid4()}",
        )
        .status_code
        == 201
    )
    assert (
        env["bil_client"]
        .post(f"/api/v1/government-schemes/claims/{clm_id}/submit/", {}, format="json")
        .status_code
        == 200
    )
    assert (
        env["fin_client"]
        .post(
            f"/api/v1/government-schemes/claims/{clm_id}/review/",
            {"decision": "approved", "approved_amount": "2000.00"},
            format="json",
        )
        .status_code
        == 200
    )
    ovp = env["fin_client"].post(
        f"/api/v1/government-schemes/claims/{clm_id}/settle/",
        {
            "settled_amount": "1000.00",
            "treasury_payment_reference": "PFMS-OVP-01",
            "settlement_date": date.today().isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-rb-ovp-{uuid.uuid4()}",
    )
    assert ovp.status_code == 422, _err_ctx(ovp)
    assert ovp.data["error"]["code"] == "SETTLEMENT_EXCEEDS_INVOICE_BALANCE"

    # R-15 Auditor read-only; R-16 IT Admin denied
    assert env["auditor_client"].get("/api/v1/government-schemes/claims/").status_code == 200
    assert (
        env["auditor_client"]
        .post("/api/v1/government-schemes/schemes/", {}, format="json")
        .status_code
        == 403
    )
    assert env["it_client"].get("/api/v1/government-schemes/claims/").status_code == 403
    assert AuditEvent.objects.filter(
        module_code="FR-GOV",
        action="auth.permission_denied",
        outcome=AuditOutcome.DENIED,
    ).exists()


@pytest.mark.django_db
def test_gov_atomic_settlement_rollback_and_same_key_retry(monkeypatch):
    env = _setup_gov_env()
    _, adm, inv, cnote, _ = _create_admission_and_invoice(
        env, patient=env["patient_1"], net_amount=Decimal("3000.00")
    )

    scheme_id = _data(
        env["gov_client"].post(
            "/api/v1/government-schemes/schemes/",
            {
                "scheme_code": "CGHS",
                "name_en": "Central Government Health Scheme",
                "official_authority": "MoHFW",
                "eligibility_summary_en": "CGHS cardholders",
                "coverage_cap_per_family_annual": "100000.00",
                "effective_from": (date.today() - timedelta(days=5)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-rbk-s-{uuid.uuid4()}",
        )
    )["scheme_info"]
    ben_id = _data(
        env["rec_client"].post(
            "/api/v1/government-schemes/beneficiaries/",
            {
                "patient_id": str(env["patient_1"].id),
                "scheme_info_id": scheme_id,
                "beneficiary_scheme_id": "CGHS-4455",
                "valid_from": (date.today() - timedelta(days=5)).isoformat(),
                "valid_to": (date.today() + timedelta(days=90)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-rbk-b-{uuid.uuid4()}",
        )
    )["id"]
    clm_id = _data(
        env["bil_client"].post(
            "/api/v1/government-schemes/claims/",
            {
                "patient_id": str(env["patient_1"].id),
                "beneficiary_id": ben_id,
                "invoice_id": str(inv.id),
                "admission_id": str(adm.id),
                "claimed_amount": "3000.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-rbk-c-{uuid.uuid4()}",
        )
    )["id"]
    assert (
        env["bil_client"]
        .post(
            f"/api/v1/government-schemes/claims/{clm_id}/documents/",
            {
                "document_category": "discharge_summary",
                "title": "Discharge Summary",
                "emr_clinical_note_id": str(cnote.id),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-rbk-d-{uuid.uuid4()}",
        )
        .status_code
        == 201
    )
    assert (
        env["bil_client"]
        .post(f"/api/v1/government-schemes/claims/{clm_id}/submit/", {}, format="json")
        .status_code
        == 200
    )
    assert (
        env["fin_client"]
        .post(
            f"/api/v1/government-schemes/claims/{clm_id}/review/",
            {"decision": "approved", "approved_amount": "3000.00"},
            format="json",
        )
        .status_code
        == 200
    )

    seq_before = DocumentNumberSequence.objects.get(
        document_type="GOV_SETTLEMENT", financial_year="2026-27"
    ).current_value
    settle_key = f"gov-rbk-set-{uuid.uuid4()}"
    settle_payload = {
        "settled_amount": "3000.00",
        "tds_or_deduction_amount": "0.00",
        "disallowed_amount": "0.00",
        "treasury_payment_reference": "PFMS-RBK-01",
        "settlement_date": date.today().isoformat(),
    }

    import apps.government_schemes.services as gov_svc

    real_emit = gov_svc._emit_gov_outbox
    mock_emit = Mock(side_effect=RuntimeError("Simulated outbox persistence fault"))
    monkeypatch.setattr(gov_svc, "_emit_gov_outbox", mock_emit)

    fail_res = env["fin_client"].post(
        f"/api/v1/government-schemes/claims/{clm_id}/settle/",
        settle_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=settle_key,
    )
    mock_emit.assert_called_once()
    assert fail_res.status_code == 500, _err_ctx(fail_res)

    assert GovSchemeSettlement.objects.filter(claim_id=clm_id).count() == 0
    assert GovSchemeClaim.objects.get(id=clm_id).status == GovClaimStatus.APPROVED
    assert GovBeneficiaryEnrollment.objects.get(id=ben_id).annual_utilized_amount == Decimal("0.00")
    assert (
        DocumentNumberSequence.objects.get(
            document_type="GOV_SETTLEMENT", financial_year="2026-27"
        ).current_value
        == seq_before
    )

    monkeypatch.setattr(gov_svc, "_emit_gov_outbox", real_emit)
    retry_res = env["fin_client"].post(
        f"/api/v1/government-schemes/claims/{clm_id}/settle/",
        settle_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=settle_key,
    )
    assert retry_res.status_code == 201, _err_ctx(retry_res)
    assert GovSchemeSettlement.objects.filter(claim_id=clm_id).count() == 1
    assert GovBeneficiaryEnrollment.objects.get(id=ben_id).annual_utilized_amount == Decimal("3000.00")


@pytest.mark.django_db(transaction=True)
def test_gov_concurrent_claim_settlement_and_seed_demo_idempotency(settings):
    env = _setup_gov_env()
    _, adm, inv, cnote, _ = _create_admission_and_invoice(
        env, patient=env["patient_1"], net_amount=Decimal("4000.00")
    )

    scheme_id = _data(
        env["gov_client"].post(
            "/api/v1/government-schemes/schemes/",
            {
                "scheme_code": "PMJAY-CONC",
                "name_en": "PM-JAY Concurrency",
                "official_authority": "NHA",
                "eligibility_summary_en": "Eligible families",
                "effective_from": (date.today() - timedelta(days=5)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-cc-s-{uuid.uuid4()}",
        )
    )["scheme_info"]
    ben_id = _data(
        env["rec_client"].post(
            "/api/v1/government-schemes/beneficiaries/",
            {
                "patient_id": str(env["patient_1"].id),
                "scheme_info_id": scheme_id,
                "beneficiary_scheme_id": "PMJAY-CONC-11",
                "valid_from": (date.today() - timedelta(days=5)).isoformat(),
                "valid_to": (date.today() + timedelta(days=90)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-cc-b-{uuid.uuid4()}",
        )
    )["id"]

    shared_clm_key = f"gov-cc-clm-{uuid.uuid4()}"
    shared_clm_payload = {
        "patient_id": str(env["patient_1"].id),
        "beneficiary_id": ben_id,
        "invoice_id": str(inv.id),
        "admission_id": str(adm.id),
        "claimed_amount": "4000.00",
    }

    def _create_claim_worker(_idx: int) -> int:
        try:
            cli = APIClient()
            _attach_session(cli, env["bil_user"], env["bil_grant"])
            resp = cli.post(
                "/api/v1/government-schemes/claims/",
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
    assert GovSchemeClaim.objects.filter(invoice=inv).count() == 1
    claim_id = str(GovSchemeClaim.objects.get(invoice=inv).id)

    assert (
        env["bil_client"]
        .post(
            f"/api/v1/government-schemes/claims/{claim_id}/documents/",
            {
                "document_category": "discharge_summary",
                "title": "Discharge Summary",
                "emr_clinical_note_id": str(cnote.id),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-cc-d-{uuid.uuid4()}",
        )
        .status_code
        == 201
    )
    assert (
        env["bil_client"]
        .post(f"/api/v1/government-schemes/claims/{claim_id}/submit/", {}, format="json")
        .status_code
        == 200
    )
    assert (
        env["fin_client"]
        .post(
            f"/api/v1/government-schemes/claims/{claim_id}/review/",
            {"decision": "approved", "approved_amount": "4000.00"},
            format="json",
        )
        .status_code
        == 200
    )

    def _settle_worker(idx: int) -> int:
        try:
            cli = APIClient()
            _attach_session(cli, env["fin_user"], env["fin_grant"])
            resp = cli.post(
                f"/api/v1/government-schemes/claims/{claim_id}/settle/",
                {
                    "settled_amount": "4000.00",
                    "tds_or_deduction_amount": "0.00",
                    "disallowed_amount": "0.00",
                    "treasury_payment_reference": f"PFMS-CONC-{idx}",
                    "settlement_date": date.today().isoformat(),
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"gov-cc-set-{idx}-{uuid.uuid4()}",
            )
            return resp.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        settle_statuses = sorted(list(pool.map(_settle_worker, range(4))))
    assert settle_statuses == [201, 409, 409, 409], settle_statuses
    assert GovSchemeSettlement.objects.filter(claim_id=claim_id).count() == 1

    # Simultaneous cross-module FR-INS vs FR-GOV claim race on same finalized invoice
    race_patient = Patient.objects.create(
        hospital=env["hospital"],
        uhid=f"NC-2026-{uuid.uuid4().int % 900000 + 100000}",
        patient_type=PatientType.REGULAR,
        first_name="Suresh",
        last_name="Reddy",
        age_years_estimate=39,
        preferred_language="en",
        identity_status=IdentityStatus.UNVERIFIED,
    )
    _, adm_race, inv_race, _, _ = _create_admission_and_invoice(
        env, patient=race_patient, net_amount=Decimal("2500.00")
    )
    race_ins = InsurerMaster.objects.create(
        hospital=env["hospital"],
        insurer_code="INS-RACE",
        name="Insurer Race",
        insurer_type=InsurerType.PRIVATE_INSURER,
        supports_cashless=True,
        created_by=env["gov_user"],
        updated_by=env["gov_user"],
    )
    race_pol = PatientInsurancePolicy.objects.create(
        policy_record_number="POL-RACE-01",
        hospital=env["hospital"],
        patient=race_patient,
        insurer=race_ins,
        policy_number="RACE-991",
        valid_from=date.today() - timedelta(days=5),
        valid_to=date.today() + timedelta(days=90),
        cashless_eligible=True,
        created_by=env["gov_user"],
        updated_by=env["gov_user"],
    )
    race_ben_res = env["rec_client"].post(
        "/api/v1/government-schemes/beneficiaries/",
        {
            "patient_id": str(race_patient.id),
            "scheme_info_id": scheme_id,
            "beneficiary_scheme_id": "PMJAY-RACE-22",
            "valid_from": (date.today() - timedelta(days=5)).isoformat(),
            "valid_to": (date.today() + timedelta(days=90)).isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gov-cc-rb-{uuid.uuid4()}",
    )
    assert race_ben_res.status_code == 201, _err_ctx(race_ben_res)
    race_ben_id = _data(race_ben_res)["id"]

    def _cross_module_worker(target: str) -> int:
        try:
            cli = APIClient()
            _attach_session(cli, env["bil_user"], env["bil_grant"])
            if target == "ins":
                resp = cli.post(
                    "/api/v1/insurance/claims/",
                    {
                        "patient_id": str(race_patient.id),
                        "policy_id": str(race_pol.id),
                        "invoice_id": str(inv_race.id),
                        "admission_id": str(adm_race.id),
                        "is_cashless": True,
                        "claimed_amount": "2500.00",
                    },
                    format="json",
                    HTTP_IDEMPOTENCY_KEY=f"xm-ins-{uuid.uuid4()}",
                )
            else:
                resp = cli.post(
                    "/api/v1/government-schemes/claims/",
                    {
                        "patient_id": str(race_patient.id),
                        "beneficiary_id": race_ben_id,
                        "invoice_id": str(inv_race.id),
                        "admission_id": str(adm_race.id),
                        "claimed_amount": "2500.00",
                    },
                    format="json",
                    HTTP_IDEMPOTENCY_KEY=f"xm-gov-{uuid.uuid4()}",
                )
            return resp.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        xm_statuses = sorted(list(pool.map(_cross_module_worker, ("ins", "gov"))))
    assert xm_statuses == [201, 409], xm_statuses
    ins_cnt = InsuranceClaim.objects.filter(invoice=inv_race).count()
    gov_cnt = GovSchemeClaim.objects.filter(invoice=inv_race).count()
    assert ins_cnt + gov_cnt == 1, (ins_cnt, gov_cnt)

    # seed_demo idempotency check (scoped test-only DEBUG override)
    settings.DEBUG = True
    call_command("seed_demo")
    call_command("seed_demo")
    assert Permission.objects.filter(module_code="FR-GOV").count() == 19
    assert (
        DocumentNumberSequence.objects.filter(
            document_type__in=(
                "GOV_BENEFICIARY",
                "GOV_AUTH",
                "GOV_CLAIM",
                "GOV_CLAIM_DOC",
                "GOV_SETTLEMENT",
            ),
            financial_year="2026-27",
        ).count()
        == 5
    )
    assert Workspace.objects.count() == len(V4_PORTALS)


@pytest.mark.django_db
def test_gov_settlement_finance_mapping_missing_config_and_replay_are_safe():
    from apps.finance.tests import _synthetic_posting_mapping

    env = _setup_gov_env()
    _, admission, invoice, _, _ = _create_admission_and_invoice(
        env, patient=env["patient_1"], net_amount=Decimal("3250.00")
    )
    now = timezone.now()
    scheme = GovernmentSchemeInfo.objects.create(
        hospital=env["hospital"], scheme_code=f"FIN-{uuid.uuid4().hex[:8]}",
        name_en="Synthetic Finance Mapping Scheme", official_authority="Synthetic test authority",
        eligibility_summary_en="Synthetic persisted integration fixture", approved_by=env["gov_user"],
        approved_at=now, created_by=env["gov_user"], updated_by=env["gov_user"],
    )
    beneficiary = GovBeneficiaryEnrollment.objects.create(
        beneficiary_record_number=f"GOV-FIN-{uuid.uuid4().hex[:8]}", hospital=env["hospital"],
        patient=env["patient_1"], scheme_info=scheme,
        beneficiary_scheme_id=f"SYN-{uuid.uuid4().hex[:8]}",
        valid_from=date(2098, 1, 1), valid_to=date(2100, 1, 1),
        verification_status=GovBeneficiaryVerificationStatus.MANUAL_CARD_SIGHTED,
        is_eligibility_verified=False, checked_at=now, checked_by=env["gov_user"],
    )
    claim = GovSchemeClaim.objects.create(
        claim_number=f"GOV-FIN-{uuid.uuid4().hex[:8]}", hospital=env["hospital"],
        patient=env["patient_1"], scheme_info=scheme, beneficiary=beneficiary,
        admission=admission, invoice=invoice, claimed_amount=Decimal("3250.00"),
        approved_amount=Decimal("3250.00"), status=GovClaimStatus.APPROVED,
        created_by=env["gov_user"], updated_by=env["gov_user"],
    )
    event_id = uuid.uuid4()
    settlement_id = uuid.uuid4()
    settlement_date = date(2099, 4, 10)
    FinancialPeriod.objects.create(
        hospital=env["hospital"], name=f"Synthetic GOV period {uuid.uuid4().hex[:8]}",
        starts_on=date(2099, 1, 1), ends_on=date(2099, 12, 31),
    )
    settled_debit = FinanceAccount.objects.create(
        hospital=env["hospital"], code=f"GOV-SET-D-{uuid.uuid4().hex[:6]}",
        name="Synthetic GOV settlement debit", account_type=AccountType.ASSET,
    )
    settled_credit = FinanceAccount.objects.create(
        hospital=env["hospital"], code=f"GOV-SET-C-{uuid.uuid4().hex[:6]}",
        name="Synthetic GOV settlement credit", account_type=AccountType.ASSET,
    )
    _synthetic_posting_mapping(
        hospital=env["hospital"], source_system="FR-GOV", component="settled_amount",
        debit_account=settled_debit, credit_account=settled_credit,
    )
    IntegrationOutbox.objects.create(
        event_id=event_id, event_type="gov.claim.settled.v1", schema_version=1,
        aggregate_type="GovSchemeSettlement", aggregate_id=settlement_id,
        payload={"event_id": str(event_id), "source_module": "FR-GOV", "settlement_id": str(settlement_id)},
        occurred_at=now, available_at=now, correlation_id=uuid.uuid4(),
    )
    settlement = GovSchemeSettlement.objects.create(
        id=settlement_id, settlement_number=f"GOVSET-FIN-{uuid.uuid4().hex[:8]}",
        hospital=env["hospital"], claim=claim, invoice=invoice, scheme_info=scheme,
        approved_amount_snapshot=Decimal("3250.00"), settled_amount=Decimal("3000.00"),
        tds_or_deduction_amount=Decimal("250.00"), treasury_payment_reference="SYNTHETIC-TEST-ONLY",
        settlement_date=settlement_date, outbox_event_id=event_id, settled_by=env["gov_user"],
    )
    outbox = IntegrationOutbox.objects.get(event_id=event_id)
    outbox.payload.update({
        "schema_version": 1, "hospital_id": str(settlement.hospital_id),
        "claim_id": str(claim.pk), "invoice_id": str(invoice.pk),
        "settlement_number": settlement.settlement_number,
        "settlement_date": settlement_date.isoformat(), "currency": "INR",
        "settled_amount": "3000.00", "tds_or_deduction_amount": "250.00", "disallowed_amount": "0.00",
    })
    outbox.save(update_fields=["payload"])

    # Missing the nonzero deduction mapping must keep the durable event pending and post nothing.
    assert consume_settlement_outbox(outbox.id) == "pending"
    outbox.refresh_from_db()
    assert outbox.status == OutboxStatus.PENDING
    assert outbox.attempt_count == 1
    assert not JournalEntry.objects.filter(
        hospital=env["hospital"], source_system="FR-GOV", source_reference=str(settlement.id)
    ).exists()

    deduction_debit = FinanceAccount.objects.create(
        hospital=env["hospital"], code=f"GOV-TDS-D-{uuid.uuid4().hex[:6]}",
        name="Synthetic GOV deduction debit", account_type=AccountType.ASSET,
    )
    deduction_credit = FinanceAccount.objects.create(
        hospital=env["hospital"], code=f"GOV-TDS-C-{uuid.uuid4().hex[:6]}",
        name="Synthetic GOV deduction credit", account_type=AccountType.LIABILITY,
    )
    _synthetic_posting_mapping(
        hospital=env["hospital"], source_system="FR-GOV", component="tds_or_deduction_amount",
        debit_account=deduction_debit, credit_account=deduction_credit,
    )
    assert consume_settlement_outbox(outbox.id) == "processed"
    outbox.refresh_from_db()
    assert outbox.status == OutboxStatus.PUBLISHED
    posted = JournalEntry.objects.get(
        hospital=env["hospital"], source_system="FR-GOV", source_reference=str(settlement.id)
    )
    assert posted.status == JournalEntryStatus.POSTED
    assert posted.total_debit == posted.total_credit == Decimal("3250.00")
    assert posted.lines.count() == 4

    assert consume_settlement_outbox(outbox.id) == "idempotent"
    assert JournalEntry.objects.filter(
        hospital=env["hospital"], source_system="FR-GOV", source_reference=str(settlement.id)
    ).count() == 1


@pytest.mark.django_db
def test_gov_hospital_resolution_fails_closed_for_ambiguous_unscoped_grant():
    first = HospitalProfile.objects.create(
        hospital_code="GOV-SCOPE-1",
        hospital_name="First Scope Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    second = HospitalProfile.objects.create(
        hospital_code="GOV-SCOPE-2",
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
        code="GOV-SCOPE-DEPT",
        name="Second Hospital Department",
        is_clinical=False,
    )
    request.active_grant = SimpleNamespace(
        user_role=SimpleNamespace(department=department)
    )
    assert resolve_hospital(request).id == second.id
    assert resolve_hospital(request).id != first.id



@pytest.mark.django_db
def test_gov_scheme_lifecycle_package_beneficiary_auth_resubmit_and_utilization_export():
    env = _setup_gov_env()
    sch = _data(
        env["gov_client"].post(
            "/api/v1/government-schemes/schemes/",
            {
                "scheme_code": "STATE-EHS",
                "eligibility_summary_en": "Synthetic employee eligibility",
                "name_en": "State Employee Health Scheme",
                "official_authority": "State Health Authority",
                "effective_from": (date.today() - timedelta(days=5)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-sch-life-{uuid.uuid4()}",
        )
    )
    scheme_id = sch["id"]
    scheme_info_id = sch["scheme_info"]

    sus = env["gov_client"].post(
        f"/api/v1/government-schemes/schemes/{scheme_id}/suspend/",
        {"reason": "Periodic review"},
        format="json",
    )
    assert sus.status_code == 200
    assert _data(sus)["is_active"] is False

    act = env["gov_client"].post(
        f"/api/v1/government-schemes/schemes/{scheme_id}/activate/",
        {"reason": "Re-activated"},
        format="json",
    )
    assert act.status_code == 200
    assert _data(act)["is_active"] is True

    pkg = _data(
        env["gov_client"].post(
            "/api/v1/government-schemes/packages/",
            {
                "scheme_info_id": scheme_info_id,
                "package_code": "EHS-GEN-01",
                "package_name_en": "General Ward Package",
                "approved_package_rate": "3000.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-pkg-patch-{uuid.uuid4()}",
        )
    )
    pkg_patch = env["gov_client"].patch(
        f"/api/v1/government-schemes/packages/{pkg['id']}/",
        {"approved_package_rate": "3500.00"},
        format="json",
    )
    assert pkg_patch.status_code == 200
    assert _data(pkg_patch)["approved_package_rate"] == "3500.00"

    ben = _data(
        env["rec_client"].post(
            "/api/v1/government-schemes/beneficiaries/",
            {
                "patient_id": str(env["patient_1"].id),
                "scheme_info_id": scheme_info_id,
                "beneficiary_scheme_id": "EHS-EMP-001",
                "valid_from": (date.today() - timedelta(days=2)).isoformat(),
                "valid_to": (date.today() + timedelta(days=60)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-ben-patch-{uuid.uuid4()}",
        )
    )
    # Explicit edit authorization belongs only to this synthetic lifecycle case.
    _grant_perm(Role.objects.get(code="R-01"), "FR-GOV", "beneficiary", PermissionAction.UPDATE)
    ben_patch = env["gov_client"].patch(
        f"/api/v1/government-schemes/beneficiaries/{ben['id']}/",
        {"family_card_number": "FAM-8899"},
        format="json",
    )
    assert ben_patch.status_code == 200
    assert _data(ben_patch)["family_card_number"] == "FAM-8899"

    au = _data(
        env["rec_client"].post(
            "/api/v1/government-schemes/authorizations/",
            {
                "patient_id": str(env["patient_1"].id),
                "beneficiary_id": ben["id"],
                "package_id": pkg["id"],
                "requested_amount": "3000.00",
                "clinical_justification": "Initial justification",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"gov-au-resub-{uuid.uuid4()}",
        )
    )
    resub = env["rec_client"].post(
        f"/api/v1/government-schemes/authorizations/{au['id']}/resubmit/",
        {"requested_amount": "3200.00", "clinical_justification": "Corrected justification"},
        format="json",
    )
    assert resub.status_code == 200
    assert _data(resub)["status"] == "submitted"
    assert _data(resub)["requested_amount"] == "3200.00"

    exp_csv = env["gov_client"].get("/api/v1/government-schemes/utilization/export/?format=csv")
    assert exp_csv.status_code == 200
    assert "text/csv" in exp_csv["Content-Type"]
