from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connections, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import DocumentNumberSequence
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent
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
from apps.nursing.models import (
    AssessmentType,
    CareSetting,
    NursingAssessment,
    NursingAssessmentStatus,
)
from apps.opd.models import Encounter, EncounterStatus
from apps.patients.models import (
    IdentityStatus,
    PatientPortalFeedback,
    PortalFeedbackCategory,
)
from apps.prescriptions.models import Prescription, PrescriptionStatus

from .models import (
    AuditChecklistStatus,
    CapaActionType,
    CapaStatus,
    GrievanceStatus,
    IncidentDomain,
    IncidentStatus,
    InfectionControlRecord,
    InfectionControlStatus,
    InfectionType,
    PendingExternalModule,
    QualityAuditRun,
    QualityAuditTemplate,
    QualityCapaAction,
    QualityCategoryConfig,
    QualityDomainType,
    QualityGrievance,
    QualityIncident,
    QualitySeverity,
    QualityStatusHistory,
)
from .serializers import (
    InfectionControlCreateSerializer,
    InfectionControlRecordSerializer,
    InfectionControlStatusUpdateSerializer,
    QualityAuditChecklistItemSerializer,
    QualityAuditResponseItemSerializer,
    QualityAuditRunCreateSerializer,
    QualityAuditRunSerializer,
    QualityAuditTemplateSerializer,
    QualityAuditTemplateUpsertSerializer,
    QualityCapaActionSerializer,
    QualityCapaCreateSerializer,
    QualityCapaStatusUpdateSerializer,
    QualityCategoryConfigSerializer,
    QualityCategoryUpsertSerializer,
    QualityGrievanceAssignSerializer,
    QualityGrievanceCloseSerializer,
    QualityGrievanceCreateSerializer,
    QualityGrievanceResolveSerializer,
    QualityGrievanceSerializer,
    QualityIncidentAssignSerializer,
    QualityIncidentCloseSerializer,
    QualityIncidentCreateSerializer,
    QualityIncidentInvestigateSerializer,
    QualityIncidentSerializer,
    QualityStatusHistorySerializer,
)
from .services import seed_default_quality_policies

PASSWORD = "synthetic-dev-password-only"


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


def _setup_qlt_env():
    fx = seed_appointment_fixtures()
    now = timezone.now()

    for doc_type, prefix in (
        ("QLT_GRIEVANCE", "GRV"),
        ("QLT_INCIDENT", "INC"),
        ("QLT_INFECTION", "INF"),
        ("QLT_CAPA", "CAPA"),
        ("QLT_AUDIT_RUN", "QAUD"),
    ):
        DocumentNumberSequence.objects.get_or_create(
            document_type=doc_type,
            financial_year="2026-27",
            defaults={"prefix": prefix, "current_value": 1000, "padding_length": 6},
        )

    p1 = fx["patient_1"]
    p1.portal_user = fx["pat_user"]
    p1.save(update_fields=["portal_user"])

    r01, _ = Role.objects.get_or_create(
        code="R-01", defaults={"name": "Hospital Administrator", "is_system_role": True}
    )
    r02, _ = Role.objects.get_or_create(
        code="R-02", defaults={"name": "Hospital Director", "is_system_role": True}
    )
    r03 = Role.objects.get(code="R-03")
    r04, _ = Role.objects.get_or_create(
        code="R-04", defaults={"name": "Nurse", "is_system_role": True}
    )
    r05 = Role.objects.get(code="R-05")
    r14 = Role.objects.get(code="R-14")
    r15, _ = Role.objects.get_or_create(
        code="R-15", defaults={"name": "Auditor", "is_system_role": True}
    )
    r16, _ = Role.objects.get_or_create(
        code="R-16", defaults={"name": "IT Administrator", "is_system_role": True}
    )

    qlt_full = [
        ("category", PermissionAction.VIEW),
        ("category", PermissionAction.CONFIGURE),
        ("grievance", PermissionAction.VIEW),
        ("grievance", PermissionAction.CREATE),
        ("grievance", PermissionAction.UPDATE),
        ("grievance", PermissionAction.APPROVE),
        ("incident", PermissionAction.VIEW),
        ("incident", PermissionAction.CREATE),
        ("incident", PermissionAction.UPDATE),
        ("incident", PermissionAction.APPROVE),
        ("infection_control", PermissionAction.VIEW),
        ("infection_control", PermissionAction.CREATE),
        ("infection_control", PermissionAction.UPDATE),
        ("infection_control", PermissionAction.APPROVE),
        ("capa", PermissionAction.VIEW),
        ("capa", PermissionAction.CREATE),
        ("capa", PermissionAction.UPDATE),
        ("capa", PermissionAction.APPROVE),
        ("audit_checklist", PermissionAction.VIEW),
        ("audit_checklist", PermissionAction.CONFIGURE),
        ("audit_checklist", PermissionAction.CREATE),
        ("indicator_report", PermissionAction.VIEW),
    ]
    for res, act in qlt_full:
        _grant_perm(r01, "FR-QLT", res, act, ScopeType.HOSPITAL)
        _grant_perm(r02, "FR-QLT", res, act, ScopeType.HOSPITAL)

    for res, act, sc in (
        ("category", PermissionAction.VIEW, ScopeType.DEPARTMENT),
        ("grievance", PermissionAction.CREATE, ScopeType.DEPARTMENT),
        ("grievance", PermissionAction.VIEW, ScopeType.DEPARTMENT),
        ("grievance", PermissionAction.UPDATE, ScopeType.DEPARTMENT),
        ("incident", PermissionAction.CREATE, ScopeType.DEPARTMENT),
        ("incident", PermissionAction.VIEW, ScopeType.DEPARTMENT),
        ("incident", PermissionAction.UPDATE, ScopeType.DEPARTMENT),
        ("infection_control", PermissionAction.CREATE, ScopeType.DEPARTMENT),
        ("infection_control", PermissionAction.VIEW, ScopeType.DEPARTMENT),
        ("capa", PermissionAction.VIEW, ScopeType.DEPARTMENT),
        ("capa", PermissionAction.UPDATE, ScopeType.DEPARTMENT),
        ("audit_checklist", PermissionAction.VIEW, ScopeType.DEPARTMENT),
        ("audit_checklist", PermissionAction.CREATE, ScopeType.DEPARTMENT),
    ):
        _grant_perm(r03, "FR-QLT", res, act, sc)
        _grant_perm(r04, "FR-QLT", res, act, sc)

    for res, act in (
        ("category", PermissionAction.VIEW),
        ("grievance", PermissionAction.CREATE),
        ("grievance", PermissionAction.VIEW),
        ("incident", PermissionAction.CREATE),
    ):
        _grant_perm(r05, "FR-QLT", res, act, ScopeType.HOSPITAL)

    _grant_perm(r14, "FR-QLT", "category", PermissionAction.VIEW, ScopeType.HOSPITAL)
    _grant_perm(r14, "FR-QLT", "grievance", PermissionAction.CREATE, ScopeType.SELF)
    _grant_perm(r14, "FR-QLT", "grievance", PermissionAction.VIEW, ScopeType.SELF)

    for res in (
        "category",
        "grievance",
        "incident",
        "infection_control",
        "capa",
        "audit_checklist",
        "indicator_report",
    ):
        _grant_perm(r15, "FR-QLT", res, PermissionAction.VIEW, ScopeType.HOSPITAL)

    ws_qual = _get_portal_ws("quality")
    ws_adm = _get_portal_ws("administration")
    ws_mgmt = _get_portal_ws("management")
    ws_nur = _get_portal_ws("nursing")
    ws_pat = _get_portal_ws("patient")

    def _mk_actor(prefix: str, role: Role, ws: Workspace, dept=None, id_type=IdentityType.STAFF):
        u = User.objects.create_user(
            username=f"{prefix}_{uuid.uuid4().hex[:6]}",
            email=f"{prefix}_{uuid.uuid4().hex[:6]}@nextcare.local",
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
            department=dept,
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

    admin_user, admin_grant, admin_client = _mk_actor("qltadm", r01, ws_qual)
    dir_user, dir_grant, dir_client = _mk_actor("qltdir", r02, ws_mgmt)
    auditor_user, auditor_grant, auditor_client = _mk_actor("qltaud", r15, ws_qual)
    it_user, it_grant, it_client = _mk_actor("qltit", r16, ws_adm)
    nur1_user, nur1_grant, nur1_client = _mk_actor(
        "qltnur1", r04, ws_nur, dept=fx["opd_dept"]
    )
    nur2_user, nur2_grant, nur2_client = _mk_actor(
        "qltnur2", r04, ws_nur, dept=fx["opd_dept"]
    )
    pat2_user, pat2_grant, pat2_client = _mk_actor(
        "qltpat2", r14, ws_pat, id_type=IdentityType.PATIENT
    )
    p2 = fx["patient_2"]
    p2.portal_user = pat2_user
    p2.save(update_fields=["portal_user"])

    doc1_user = fx["doc_user_1"]
    doc1_grant = fx["doc1_grant"]
    doc1_client = APIClient()
    _attach_session(doc1_client, doc1_user, doc1_grant)

    rec_client = APIClient()
    _attach_session(rec_client, fx["rec_user"], fx["rec_grant"])
    pat1_client = APIClient()
    _attach_session(pat1_client, fx["pat_user"], fx["pat_grant"])

    seed_default_quality_policies(hospital=fx["hospital"], actor_user=admin_user)

    return {
        **fx,
        "admin_user": admin_user,
        "admin_grant": admin_grant,
        "admin_client": admin_client,
        "dir_user": dir_user,
        "dir_grant": dir_grant,
        "dir_client": dir_client,
        "auditor_client": auditor_client,
        "it_client": it_client,
        "nur1_user": nur1_user,
        "nur1_client": nur1_client,
        "nur2_user": nur2_user,
        "nur2_client": nur2_client,
        "doc1_user": doc1_user,
        "doc1_grant": doc1_grant,
        "doc1_client": doc1_client,
        "rec_client": rec_client,
        "pat1_client": pat1_client,
        "pat2_client": pat2_client,
    }


@pytest.mark.django_db
def test_qlt_models_constraints_serializers_and_immutability():
    env = _setup_qlt_env()
    hosp = env["hospital"]
    dept = env["opd_dept"]
    admin = env["admin_user"]

    for serializer_cls in (
        QualityCategoryConfigSerializer,
        QualityCategoryUpsertSerializer,
        QualityGrievanceSerializer,
        QualityGrievanceCreateSerializer,
        QualityGrievanceAssignSerializer,
        QualityGrievanceResolveSerializer,
        QualityGrievanceCloseSerializer,
        QualityIncidentSerializer,
        QualityIncidentCreateSerializer,
        QualityIncidentAssignSerializer,
        QualityIncidentInvestigateSerializer,
        QualityIncidentCloseSerializer,
        InfectionControlRecordSerializer,
        InfectionControlCreateSerializer,
        InfectionControlStatusUpdateSerializer,
        QualityCapaActionSerializer,
        QualityCapaCreateSerializer,
        QualityCapaStatusUpdateSerializer,
        QualityAuditTemplateSerializer,
        QualityAuditChecklistItemSerializer,
        QualityAuditTemplateUpsertSerializer,
        QualityAuditRunSerializer,
        QualityAuditResponseItemSerializer,
        QualityAuditRunCreateSerializer,
        QualityStatusHistorySerializer,
    ):
        assert len(serializer_cls().fields) > 0

    cat = QualityCategoryConfig.objects.filter(
        hospital=hosp, domain_type=QualityDomainType.COMPLAINT
    ).first()
    assert cat is not None
    with pytest.raises(PermissionError):
        cat.delete()
    with pytest.raises(PermissionError):
        QualityCategoryConfig.objects.filter(id=cat.id).delete()

    with pytest.raises(IntegrityError), transaction.atomic():
        QualityCategoryConfig.objects.create(
            hospital=hosp,
            domain_type=cat.domain_type,
            category_code=cat.category_code,
            name="Dup Category",
            created_by=admin,
            updated_by=admin,
        )

    grv = QualityGrievance.objects.create(
        grievance_number="GRV-900001",
        hospital=hosp,
        category_config=cat,
        subject="Delay Notice",
        description="Patient waited beyond expected time.",
        sla_due_at=timezone.now() + timedelta(hours=24),
        submitted_by=admin,
    )
    with pytest.raises(PermissionError):
        grv.delete()
    with pytest.raises(PermissionError):
        QualityGrievance.objects.filter(id=grv.id).delete()

    inc_cat = QualityCategoryConfig.objects.filter(
        hospital=hosp, domain_type=QualityDomainType.INCIDENT
    ).first()
    inc = QualityIncident.objects.create(
        incident_number="INC-900001",
        hospital=hosp,
        category_config=inc_cat,
        occurred_at=timezone.now(),
        title="Near Miss",
        description="Intercepted at bedside.",
        reported_by=admin,
    )
    with pytest.raises(PermissionError):
        inc.delete()

    inf_cat = QualityCategoryConfig.objects.filter(
        hospital=hosp, domain_type=QualityDomainType.INFECTION_CONTROL
    ).first()
    inf = InfectionControlRecord.objects.create(
        surveillance_number="INF-900001",
        hospital=hosp,
        category_config=inf_cat,
        infection_type=InfectionType.SSI,
        department=dept,
        organism_or_exposure="Staphylococcus aureus",
        clinical_or_unit_notes="Ward surveillance flag.",
        detected_at=timezone.now(),
        reported_by=admin,
    )
    with pytest.raises(PermissionError):
        inf.delete()

    tpl = QualityAuditTemplate.objects.filter(hospital=hosp).first()
    with pytest.raises(PermissionError):
        tpl.delete()

    run = QualityAuditRun.objects.create(
        audit_run_number="QAUD-900001",
        hospital=hosp,
        template=tpl,
        department=dept,
        responses=[],
        score_percent=Decimal("95.00"),
        audited_by=admin,
    )
    with pytest.raises(PermissionError):
        run.delete()

    capa = QualityCapaAction.objects.create(
        capa_number="CAPA-900001",
        hospital=hosp,
        incident=inc,
        title="Re-train staff",
        action_plan="Schedule refresher training.",
        owner_user=admin,
        due_date=timezone.localdate() + timedelta(days=7),
        created_by=admin,
    )
    with pytest.raises(PermissionError):
        capa.delete()

    with pytest.raises(IntegrityError), transaction.atomic():
        QualityCapaAction.objects.create(
            capa_number="CAPA-900002",
            hospital=hosp,
            title="Orphan CAPA",
            action_plan="Missing parent link.",
            owner_user=admin,
            due_date=timezone.localdate() + timedelta(days=5),
            created_by=admin,
        )

    hist = QualityStatusHistory.objects.create(
        hospital=hosp,
        entity_type="QualityIncident",
        entity_id=inc.id,
        from_status="",
        to_status="reported",
        action_code="incident.reported",
        actor_user=admin,
    )
    with pytest.raises(PermissionError):
        hist.delete()
    with pytest.raises(PermissionError):
        QualityStatusHistory.objects.filter(id=hist.id).delete()
    with pytest.raises(PermissionError):
        QualityStatusHistory.objects.filter(id=hist.id).update(action_code="tampered")
    with pytest.raises(PermissionError):
        hist.action_code = "tampered"
        hist.save()


@pytest.mark.django_db
def test_qlt_grievance_portal_feedback_assignment_resolution_and_closure():
    env = _setup_qlt_env()
    admin = env["admin_client"]
    pat1 = env["pat1_client"]
    rec = env["rec_client"]
    p1 = env["patient_1"]

    fb = PatientPortalFeedback.objects.create(
        feedback_number="PFBK-900001",
        hospital=env["hospital"],
        patient=p1,
        rating=2,
        category=PortalFeedbackCategory.GENERAL,
        comments="Long delay at registration desk.",
        submitted_by=env["pat_user"],
    )

    care_cat = QualityCategoryConfig.objects.get(
        hospital=env["hospital"], category_code="CLINICAL_CARE_CONCERN"
    )
    grv_resp = pat1.post(
        "/api/v1/quality/grievances/",
        {
            "category_config_id": str(care_cat.id),
            "source_portal_feedback_id": str(fb.id),
            "subject": "Escalated Care Experience Complaint",
            "description": "Long wait followed by unclear discharge instructions.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"grv-{uuid.uuid4()}",
    )
    assert grv_resp.status_code == 201, _err_ctx(grv_resp)
    grv_id = _data(grv_resp)["id"]
    assert _data(grv_resp)["status"] == GrievanceStatus.REGISTERED

    # Duplicate escalation of same PatientPortalFeedback rejected (409)
    dup_resp = pat1.post(
        "/api/v1/quality/grievances/",
        {
            "category_config_id": str(care_cat.id),
            "source_portal_feedback_id": str(fb.id),
            "subject": "Duplicate Escalation",
            "description": "Should reject duplicate portal feedback link.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"grv-dup-{uuid.uuid4()}",
    )
    assert dup_resp.status_code == 409, _err_ctx(dup_resp)

    # Req 2: Assign grievance to responsible staff user; reject direct close before resolve
    assert (
        admin.post(
            f"/api/v1/quality/grievances/{grv_id}/close/",
            {"closure_notes": "Premature"},
            format="json",
        ).status_code
        == 409
    )

    asg_resp = admin.post(
        f"/api/v1/quality/grievances/{grv_id}/assign/",
        {
            "assigned_to_user_id": str(env["nur1_user"].id),
            "assigned_department_id": str(env["opd_dept"].id),
            "notes": "Investigate OPD triage handover.",
        },
        format="json",
    )
    assert asg_resp.status_code == 200, _err_ctx(asg_resp)
    assert _data(asg_resp)["status"] == GrievanceStatus.ASSIGNED

    # Assigned nurse resolves grievance; create linked CAPA and confirm open CAPA blocks closure
    investigation = env["nur1_client"].post(
        f"/api/v1/quality/workflow/grievances/{grv_id}/investigate/",
        {"findings": "Reviewed wait logs and identified a shift handover gap."}, format="json",
    )
    assert investigation.status_code == 200, _err_ctx(investigation)
    res_resp = env["nur1_client"].post(
        f"/api/v1/quality/grievances/{grv_id}/resolve/",
        {
            "resolution_summary": "Reviewed wait logs and counselled patient with written instructions.",
            "root_cause_summary": "Shift changeover gap at afternoon desk.",
        },
        format="json",
    )
    assert res_resp.status_code == 200, _err_ctx(res_resp)
    assert _data(res_resp)["status"] == GrievanceStatus.RESOLVED

    capa_resp = admin.post(
        "/api/v1/quality/capas/",
        {
            "grievance_id": grv_id,
            "action_type": CapaActionType.PREVENTIVE,
            "title": "Add afternoon triage handover buffer",
            "action_plan": "Overlap front-desk and nursing shift briefing by 15 minutes.",
            "owner_user_id": str(env["nur1_user"].id),
            "target_department_id": str(env["opd_dept"].id),
            "due_date": (timezone.localdate() + timedelta(days=5)).isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"grv-capa-{uuid.uuid4()}",
    )
    assert capa_resp.status_code == 201, _err_ctx(capa_resp)
    capa_id = _data(capa_resp)["id"]

    # Receptionist cannot close (lacks APPROVE); Admin blocked while CAPA is open (409)
    assert (
        rec.post(
            f"/api/v1/quality/grievances/{grv_id}/close/",
            {"closure_notes": "Denied"},
            format="json",
        ).status_code
        == 403
    )
    blocked_cls = admin.post(
        f"/api/v1/quality/grievances/{grv_id}/close/",
        {"closure_notes": "Open CAPA should block"},
        format="json",
    )
    assert blocked_cls.status_code == 409, _err_ctx(blocked_cls)
    assert blocked_cls.data["error"]["code"] == "OPEN_CAPA_PENDING"

    # Owner implements CAPA, Director verifies CAPA and closes grievance
    assert (
        env["nur1_client"]
        .post(
            f"/api/v1/quality/capas/{capa_id}/status/",
            {"status": CapaStatus.IMPLEMENTED, "implementation_notes": "SOP rolled out."},
            format="json",
        )
        .status_code
        == 200
    )
    assert (
        env["dir_client"]
        .post(
            f"/api/v1/quality/capas/{capa_id}/status/",
            {"status": CapaStatus.VERIFIED, "verification_notes": "Verified over 3 shifts."},
            format="json",
        )
        .status_code
        == 200
    )
    cls_resp = env["dir_client"].post(
        f"/api/v1/quality/grievances/{grv_id}/close/",
        {"closure_notes": "Resolved and preventive handover verified."},
        format="json",
    )
    assert cls_resp.status_code == 200, _err_ctx(cls_resp)
    assert _data(cls_resp)["status"] == GrievanceStatus.CLOSED

    hist_resp = admin.get(f"/api/v1/quality/grievances/{grv_id}/history/")
    assert hist_resp.status_code == 200
    assert [h["to_status"] for h in _data(hist_resp)] == [
        "registered",
        "assigned",
        "under_review",
        "resolved",
        "closed",
    ]

    # Patient sees status milestones without internal investigation notes or staff UUIDs
    pat_grv_list = pat1.get("/api/v1/quality/grievances/")
    assert pat_grv_list.status_code == 200
    pat_row = next(r for r in _data(pat_grv_list) if r["id"] == grv_id)
    assert pat_row["root_cause_summary"] == ""
    assert pat_row["closure_notes"] == ""
    assert pat_row["assigned_to_user"] is None
    assert pat_row["closed_by"] is None

    pat_hist = pat1.get(f"/api/v1/quality/grievances/{grv_id}/history/")
    assert pat_hist.status_code == 200
    assert [h["to_status"] for h in _data(pat_hist)] == [
        "registered",
        "assigned",
        "under_review",
        "resolved",
        "closed",
    ]
    assert all(
        h["reason_or_notes"] == "" and h["assigned_to_user_id"] is None
        for h in _data(pat_hist)
    )


@pytest.mark.django_db
def test_qlt_incidents_med_safety_severity_investigation_capa_and_closure():
    env = _setup_qlt_env()
    admin = env["admin_client"]
    director = env["dir_client"]
    nur1 = env["nur1_client"]
    doc1 = env["doc1_client"]
    p1 = env["patient_1"]
    p2 = env["patient_2"]

    enc = Encounter.objects.create(
        encounter_number="ENC-QLT-001",
        patient=p1,
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        status=EncounterStatus.IN_PROGRESS,
        created_by=env["doc1_user"],
    )
    now_ts = timezone.now()
    assess = NursingAssessment.objects.create(
        assessment_number="NUR-QLT-001",
        encounter=enc,
        care_context=CareSetting.OUTPATIENT,
        patient=p1,
        department=env["opd_dept"],
        assigned_doctor=env["doc_profile_1"],
        recorded_by=env["nur1_user"],
        assessment_type=AssessmentType.OUTPATIENT_VITALS,
        status=NursingAssessmentStatus.COMPLETED,
        completed_at=now_ts,
        completed_by=env["nur1_user"],
    )
    rx = Prescription.objects.create(
        prescription_number="RX-QLT-001",
        encounter=enc,
        patient=p1,
        doctor=env["doc_profile_1"],
        department=env["opd_dept"],
        prescribed_by=env["doc1_user"],
        status=PrescriptionStatus.FINALIZED,
        finalized_at=now_ts,
        finalized_by=env["doc1_user"],
    )
    med_cat = QualityCategoryConfig.objects.get(
        hospital=env["hospital"], category_code="HIGH_ALERT_MED_ERROR"
    )

    # Reject mismatched patient vs prescription (409 PATIENT_MISMATCH)
    mismatch_resp = nur1.post(
        "/api/v1/quality/incidents/",
        {
            "category_config_id": str(med_cat.id),
            "incident_domain": IncidentDomain.MEDICATION_SAFETY,
            "occurred_at": timezone.now().isoformat(),
            "patient_id": str(p2.id),
            "prescription_id": str(rx.id),
            "title": "Patient mismatch guard",
            "description": "Should reject cross-patient prescription link.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"inc-mm-{uuid.uuid4()}",
    )
    assert mismatch_resp.status_code == 409, _err_ctx(mismatch_resp)

    # Req 3 & 5: Report medication-safety incident with canonical RX/NUR/PHM-pending links
    inc_resp = nur1.post(
        "/api/v1/quality/incidents/",
        {
            "category_config_id": str(med_cat.id),
            "incident_domain": IncidentDomain.MEDICATION_SAFETY,
            "severity": QualitySeverity.MAJOR,
            "occurred_at": timezone.now().isoformat(),
            "department_id": str(env["opd_dept"].id),
            "patient_id": str(p1.id),
            "encounter_id": str(enc.id),
            "nursing_assessment_id": str(assess.id),
            "prescription_id": str(rx.id),
            "pending_external_module": PendingExternalModule.FR_PHM,
            "external_reference_code": "PHM-BATCH-LASA-409",
            "title": "LASA look-alike insulin vial intercepted prior to administration",
            "description": "Nurse spotted look-alike strength before dosing.",
            "immediate_containment_taken": "Quarantined shelf bin and notified pharmacy.",
            "harm_reached_patient": False,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"inc-med-{uuid.uuid4()}",
    )
    assert inc_resp.status_code == 201, _err_ctx(inc_resp)
    inc_data = _data(inc_resp)
    inc_id = inc_data["id"]
    assert inc_data["is_medication_related"] is True
    assert inc_data["is_confidential"] is True
    assert IntegrationOutbox.objects.filter(
        event_type="qlt.incident.reported.v1", aggregate_id=inc_id
    ).exists()

    # A confidential incident is hidden from the unassigned investigator.
    assert (
        doc1.post(
            f"/api/v1/quality/incidents/{inc_id}/investigate/",
            {
                "root_cause_analysis": "Unassigned attempt",
                "investigation_findings": "Denied",
            },
            format="json",
        ).status_code
        == 404
    )

    asg = admin.post(
        f"/api/v1/quality/incidents/{inc_id}/assign/",
        {"investigator_id": str(env["doc1_user"].id), "notes": "Lead RCA."},
        format="json",
    )
    assert asg.status_code == 200, _err_ctx(asg)
    assert _data(asg)["status"] == IncidentStatus.ASSIGNED

    # Investigation & severity escalation to critical_sentinel
    inv = doc1.post(
        f"/api/v1/quality/incidents/{inc_id}/investigate/",
        {
            "root_cause_analysis": "Look-alike packaging stored adjacent in ward stock.",
            "investigation_findings": "Verified double-check prevented dosing harm.",
            "severity": QualitySeverity.CRITICAL_SENTINEL,
            "severity_change_reason": "Escalated under high-alert LASA policy.",
        },
        format="json",
    )
    assert inv.status_code == 200, _err_ctx(inv)
    assert _data(inv)["status"] == IncidentStatus.UNDER_INVESTIGATION
    review = director.post(
        f"/api/v1/quality/workflow/incidents/{inc_id}/review/",
        {"notes": "Reviewed findings and confirmed corrective action is needed."}, format="json",
    )
    assert review.status_code == 200, _err_ctx(review)
    assert _data(review)["status"] == IncidentStatus.INVESTIGATION_REVIEWED
    assert _data(inv)["severity"] == QualitySeverity.CRITICAL_SENTINEL

    # Backend closure guard: a required CAPA cannot be omitted, even when the
    # incident investigation itself is complete.
    no_capa_close = director.post(
        f"/api/v1/quality/incidents/{inc_id}/close/",
        {"closure_summary": "Premature close must be rejected."},
        format="json",
    )
    assert no_capa_close.status_code == 409, _err_ctx(no_capa_close)
    assert no_capa_close.data["error"]["code"] == "REQUIRED_CAPA_MISSING"

    # Create CAPA -> transitions incident to capa_pending
    capa_res = admin.post(
        "/api/v1/quality/capas/",
        {
            "incident_id": inc_id,
            "action_type": CapaActionType.CORRECTIVE,
            "title": "Enforce tall-man lettering & separate locked LASA bin",
            "action_plan": "Relocate insulin strength and apply red LASA labels.",
            "owner_user_id": str(env["doc1_user"].id),
            "target_department_id": str(env["opd_dept"].id),
            "due_date": (timezone.localdate() + timedelta(days=3)).isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"inc-capa-{uuid.uuid4()}",
    )
    assert capa_res.status_code == 201, _err_ctx(capa_res)
    capa_id = _data(capa_res)["id"]

    # SoD: CAPA owner (doc1) implements -> cannot self-verify
    assert (
        doc1.post(
            f"/api/v1/quality/capas/{capa_id}/status/",
            {"status": CapaStatus.IMPLEMENTED, "implementation_notes": "Bins separated."},
            format="json",
        ).status_code
        == 200
    )
    pending_close = director.post(
        f"/api/v1/quality/incidents/{inc_id}/close/",
        {"closure_summary": "Unverified CAPA must block closure."},
        format="json",
    )
    assert pending_close.status_code == 409, _err_ctx(pending_close)
    assert pending_close.data["error"]["code"] == "OPEN_CAPA_PENDING"
    self_ver = admin.post(
        f"/api/v1/quality/capas/{capa_id}/status/",
        {"status": CapaStatus.VERIFIED, "verification_notes": "Admin checks."},
        format="json",
    )
    assert self_ver.status_code == 200, _err_ctx(self_ver)

    # Confirm doc1 self-verification fails SoD with another CAPA owned by admin
    capa2_res = director.post(
        "/api/v1/quality/capas/",
        {
            "incident_id": inc_id,
            "action_type": CapaActionType.PREVENTIVE,
            "title": "Audit ward storage bins weekly",
            "action_plan": "Weekly spot check.",
            "owner_user_id": str(env["admin_user"].id),
            "due_date": (timezone.localdate() + timedelta(days=7)).isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"inc-capa2-{uuid.uuid4()}",
    )
    assert capa2_res.status_code == 201
    c2_id = _data(capa2_res)["id"]
    assert (
        admin.post(
            f"/api/v1/quality/capas/{c2_id}/status/",
            {"status": CapaStatus.IMPLEMENTED, "implementation_notes": "Schedule added."},
            format="json",
        ).status_code
        == 200
    )
    assert (
        admin.post(
            f"/api/v1/quality/capas/{c2_id}/status/",
            {"status": CapaStatus.VERIFIED, "verification_notes": "Self verify blocked."},
            format="json",
        ).status_code
        == 409
    )
    assert (
        director.post(
            f"/api/v1/quality/capas/{c2_id}/status/",
            {"status": CapaStatus.VERIFIED, "verification_notes": "Verified by director."},
            format="json",
        ).status_code
        == 200
    )

    cls = director.post(
        f"/api/v1/quality/incidents/{inc_id}/close/",
        {"closure_summary": "All LASA CAPAs implemented and independently verified."},
        format="json",
    )
    assert cls.status_code == 200, _err_ctx(cls)
    assert _data(cls)["status"] == IncidentStatus.CLOSED

    hist = director.get(f"/api/v1/quality/incidents/{inc_id}/history/")
    assert hist.status_code == 200
    assert len(_data(hist)) >= 4
    assert AuditEvent.objects.filter(module_code="FR-QLT", resource_id=inc_id).count() >= 3


@pytest.mark.django_db
def test_qlt_infection_control_checklists_and_indicator_reports():
    env = _setup_qlt_env()
    admin = env["admin_client"]
    director = env["dir_client"]
    auditor = env["auditor_client"]
    nur1 = env["nur1_client"]

    # Req 4: Infection-control surveillance record linked to pending FR-CSSD sterile contract
    inf_cat = QualityCategoryConfig.objects.get(
        hospital=env["hospital"], category_code="SSI_SURGICAL"
    )
    inf_resp = nur1.post(
        "/api/v1/quality/infections/",
        {
            "category_config_id": str(inf_cat.id),
            "infection_type": InfectionType.SSI,
            "severity": QualitySeverity.MAJOR,
            "department_id": str(env["opd_dept"].id),
            "patient_id": str(env["patient_1"].id),
            "pending_external_module": PendingExternalModule.FR_CSSD,
            "external_reference_code": "CSSD-LOAD-771",
            "organism_or_exposure": "Pseudomonas aeruginosa",
            "clinical_or_unit_notes": "Post-procedure dressing swab positive; CSSD load traced.",
            "isolation_required": True,
            "outbreak_flag": True,
            "detected_at": timezone.now().isoformat(),
            "investigator_id": str(env["doc1_user"].id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"inf-{uuid.uuid4()}",
    )
    assert inf_resp.status_code == 201, _err_ctx(inf_resp)
    inf_id = _data(inf_resp)["id"]

    assert (
        admin.post(
            f"/api/v1/quality/infections/{inf_id}/status/",
            {"status": InfectionControlStatus.CONTAINED, "containment_notes": "Sterile tray isolated."},
            format="json",
        ).status_code
        == 200
    )
    action = admin.post(
        "/api/v1/quality/capas/",
        {"infection_record_id": inf_id, "action_type": CapaActionType.PREVENTIVE,
         "title": "Sterile tray check", "action_plan": "Verify tray records before release.",
         "owner_user_id": str(env["nur1_user"].id), "target_department_id": str(env["opd_dept"].id),
         "due_date": (timezone.localdate() + timedelta(days=5)).isoformat()},
        format="json", HTTP_IDEMPOTENCY_KEY=f"infection-capa-{uuid.uuid4()}",
    )
    assert action.status_code == 201, _err_ctx(action)
    url = f"/api/v1/quality/capas/{_data(action)['id']}/status/"
    assert nur1.post(url, {"status": CapaStatus.IMPLEMENTED,
                           "implementation_notes": "Tray review implemented."}, format="json").status_code == 200
    assert director.post(url, {"status": CapaStatus.VERIFIED,
                               "verification_notes": "Verified tray review."}, format="json").status_code == 200
    assert (
        director.post(
            f"/api/v1/quality/infections/{inf_id}/status/",
            {"status": InfectionControlStatus.CLOSED, "containment_notes": "Surveillance cleared."},
            format="json",
        ).status_code
        == 200
    )

    # Req 7: Quality audit checklist configuration & scored audit run
    tpl_resp = admin.post(
        "/api/v1/quality/checklists/templates/",
        {
            "checklist_code": "QLT_HAND_HYGIENE_UNIT",
            "title": "Unit Hand Hygiene & Isolation Compliance",
            "audit_domain": "infection_control",
            "items": [
                {"item_code": "HH-01", "question": "Alcohol rub available at bed", "weight": 60, "is_critical": True},
                {"item_code": "HH-02", "question": "PPE signage visible", "weight": 40, "is_critical": False},
            ],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"qaud-tpl-{uuid.uuid4()}",
    )
    assert tpl_resp.status_code == 201, _err_ctx(tpl_resp)
    tpl_id = _data(tpl_resp)["id"]
    # Seed approval only on this newly created synthetic checklist.
    assert QualityAuditTemplate.objects.filter(
        pk=tpl_id, hospital=env["hospital"], is_hospital_approved=False,
    ).update(is_hospital_approved=True) == 1

    run_resp = nur1.post(
        "/api/v1/quality/checklists/runs/",
        {
            "template_id": tpl_id,
            "department_id": str(env["opd_dept"].id),
            "responses": [
                {"item_code": "HH-01", "compliant": True, "notes": "Verified"},
                {"item_code": "HH-02", "compliant": False, "notes": "Missing placard"},
            ],
            "findings_summary": "Replenish PPE signage.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"qaud-run-{uuid.uuid4()}",
    )
    assert run_resp.status_code == 201, _err_ctx(run_resp)
    run_data = _data(run_resp)
    assert Decimal(str(run_data["score_percent"])) == Decimal("60.00")
    assert run_data["status"] == AuditChecklistStatus.CAPA_REQUIRED
    assert run_data["non_compliant_count"] == 1

    # Req 9: Aggregate quality indicators
    kpi_resp = auditor.get(
        f"/api/v1/quality/indicators/?department_id={env['opd_dept'].id}"
    )
    assert kpi_resp.status_code == 200, _err_ctx(kpi_resp)
    kpi = _data(kpi_resp)
    assert kpi["infection_control"]["total"] >= 1
    assert kpi["audit_checklists"]["capa_required_runs"] >= 1
    assert "Sita" not in str(kpi)


@pytest.mark.django_db
def test_qlt_confidential_incident_isolation_rbac_and_merged_patient():
    env = _setup_qlt_env()
    anon = APIClient()
    pat1 = env["pat1_client"]
    pat2 = env["pat2_client"]
    nur1 = env["nur1_client"]
    nur2 = env["nur2_client"]
    auditor = env["auditor_client"]
    it_cli = env["it_client"]
    p2 = env["patient_2"]

    assert anon.get("/api/v1/quality/grievances/").status_code == 401
    assert anon.get("/api/v1/quality/incidents/").status_code == 401

    # R-14 patient denied confidential staff/clinical FR-QLT endpoints
    assert pat1.get("/api/v1/quality/incidents/").status_code == 403
    assert pat1.get("/api/v1/quality/infections/").status_code == 403
    assert pat1.get("/api/v1/quality/capas/").status_code == 403
    assert pat1.get("/api/v1/quality/checklists/runs/").status_code == 403
    assert pat1.get("/api/v1/quality/indicators/").status_code == 403

    # Confidential incident reported by nur1 must not be exposed to uninvolved peer nur2
    inc_cat = QualityCategoryConfig.objects.get(
        hospital=env["hospital"], category_code="PATIENT_FALL"
    )
    inc_res = nur1.post(
        "/api/v1/quality/incidents/",
        {
            "category_config_id": str(inc_cat.id),
            "incident_domain": IncidentDomain.NURSING_CARE,
            "is_confidential": True,
            "occurred_at": timezone.now().isoformat(),
            "department_id": str(env["opd_dept"].id),
            "title": "Confidential bedside fall",
            "description": "Assisted floor lowering.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"conf-{uuid.uuid4()}",
    )
    assert inc_res.status_code == 201, _err_ctx(inc_res)
    conf_id = _data(inc_res)["id"]

    nur2_list = nur2.get("/api/v1/quality/incidents/")
    assert nur2_list.status_code == 200
    assert not any(row["id"] == conf_id for row in _data(nur2_list))
    assert nur2.get(f"/api/v1/quality/incidents/{conf_id}/history/").status_code == 404

    # Auditor read-only; IT admin completely denied FR-QLT
    assert auditor.get("/api/v1/quality/incidents/").status_code == 200
    assert (
        auditor.post(
            "/api/v1/quality/incidents/",
            {
                "category_config_id": str(inc_cat.id),
                "occurred_at": timezone.now().isoformat(),
                "title": "Denied",
                "description": "Read-only role.",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"aud-{uuid.uuid4()}",
        ).status_code
        == 403
    )
    assert it_cli.get("/api/v1/quality/incidents/").status_code == 403
    assert it_cli.get("/api/v1/quality/indicators/").status_code == 403

    # Patient cross-isolation on grievances
    wait_cat = QualityCategoryConfig.objects.get(
        hospital=env["hospital"], category_code="WAIT_TIME_DELAY"
    )
    p1_grv = pat1.post(
        "/api/v1/quality/grievances/",
        {
            "category_config_id": str(wait_cat.id),
            "subject": "P1 Private Complaint",
            "description": "Wait delay in OPD.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"p1-grv-{uuid.uuid4()}",
    )
    assert p1_grv.status_code == 201, _err_ctx(p1_grv)
    p1_grv_id = _data(p1_grv)["id"]
    p2_list = pat2.get("/api/v1/quality/grievances/")
    assert p2_list.status_code == 200
    assert not any(g["id"] == p1_grv_id for g in _data(p2_list))
    assert pat2.get(f"/api/v1/quality/grievances/{p1_grv_id}/history/").status_code == 404

    # Unpaired pending_external_module without external_reference_code rejected (400)
    unpaired_ext = nur1.post(
        "/api/v1/quality/incidents/",
        {
            "category_config_id": str(inc_cat.id),
            "occurred_at": timezone.now().isoformat(),
            "department_id": str(env["opd_dept"].id),
            "pending_external_module": PendingExternalModule.FR_AST,
            "external_reference_code": "",
            "title": "Unpaired ext ref",
            "description": "Should require paired reference.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"unp-ext-{uuid.uuid4()}",
    )
    assert unpaired_ext.status_code == 400, _err_ctx(unpaired_ext)

    # Department-scoped staff cannot create records in another department
    ot_tpl = QualityAuditTemplate.objects.get(
        hospital=env["hospital"], checklist_code="QLT_WHO_OT_SAFETY"
    )
    xdept_checklist = nur1.post(
        "/api/v1/quality/checklists/runs/",
        {
            "template_id": str(ot_tpl.id),
            "department_id": str(env["cardio_dept"].id),
            "responses": [
                {"item_code": "OT-01", "compliant": True},
                {"item_code": "OT-02", "compliant": True},
                {"item_code": "OT-03", "compliant": True},
                {"item_code": "OT-04", "compliant": True},
            ],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"xdept-{uuid.uuid4()}",
    )
    assert xdept_checklist.status_code == 403, _err_ctx(xdept_checklist)
    xdept_inc = nur1.post(
        "/api/v1/quality/incidents/",
        {
            "category_config_id": str(inc_cat.id),
            "occurred_at": timezone.now().isoformat(),
            "department_id": str(env["cardio_dept"].id),
            "title": "Cross-dept incident attempt",
            "description": "Department-scoped nurse must be blocked on cardio dept.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"xdept-inc-{uuid.uuid4()}",
    )
    assert xdept_inc.status_code == 403, _err_ctx(xdept_inc)

    # Merged patient rejected (409)
    p2.identity_status = IdentityStatus.MERGED
    p2.save(update_fields=["identity_status"])
    mrg_resp = nur1.post(
        "/api/v1/quality/incidents/",
        {
            "category_config_id": str(inc_cat.id),
            "occurred_at": timezone.now().isoformat(),
            "patient_id": str(p2.id),
            "title": "Merged test",
            "description": "Should reject merged patient.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mrg-{uuid.uuid4()}",
    )
    assert mrg_resp.status_code == 409, _err_ctx(mrg_resp)


@pytest.mark.django_db(transaction=True)
def test_qlt_idempotency_concurrency_and_transaction_rollback():
    env = _setup_qlt_env()
    wait_cat = QualityCategoryConfig.objects.get(
        hospital=env["hospital"], category_code="WAIT_TIME_DELAY"
    )
    idem_key = f"conc-grv-{uuid.uuid4()}"
    subj = f"Concurrent Complaint {uuid.uuid4().hex[:6]}"

    def _submit_grv():
        try:
            cli = APIClient()
            _attach_session(cli, env["pat_user"], env["pat_grant"])
            resp = cli.post(
                "/api/v1/quality/grievances/",
                {
                    "category_config_id": str(wait_cat.id),
                    "subject": subj,
                    "description": "Concurrent submission test.",
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=idem_key,
            )
            return resp.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(lambda _: _submit_grv(), range(4)))
    assert statuses.count(201) == 1, statuses
    assert statuses.count(200) == 3, statuses
    assert QualityGrievance.objects.filter(subject=subj).count() == 1

    # Payload mismatch with same Idempotency-Key -> 409
    mismatch = env["pat1_client"].post(
        "/api/v1/quality/grievances/",
        {
            "category_config_id": str(wait_cat.id),
            "subject": f"{subj}-MUTATED",
            "description": "Concurrent submission test.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=idem_key,
    )
    assert mismatch.status_code == 409, _err_ctx(mismatch)

    # Atomic rollback verification when outbox write fails + clean retry after fix
    rb_key = f"rb-inc-{uuid.uuid4()}"
    inc_cat = QualityCategoryConfig.objects.get(
        hospital=env["hospital"], category_code="PATIENT_FALL"
    )
    inc_payload = {
        "category_config_id": str(inc_cat.id),
        "occurred_at": timezone.now().isoformat(),
        "title": "Rollback Verification Incident",
        "description": "Verifies full rollback on outbox exception.",
    }
    with patch(
        "apps.quality.services.IntegrationOutbox.objects.create",
        side_effect=RuntimeError("Outbox DB fault"),
    ) as mock_outbox:
        rb_resp = env["nur1_client"].post(
            "/api/v1/quality/incidents/",
            inc_payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=rb_key,
        )
    assert rb_resp.status_code == 500, _err_ctx(rb_resp)
    assert mock_outbox.called
    assert not QualityIncident.objects.filter(title="Rollback Verification Incident").exists()

    ok_retry = env["nur1_client"].post(
        "/api/v1/quality/incidents/",
        inc_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=rb_key,
    )
    assert ok_retry.status_code == 201, _err_ctx(ok_retry)


@override_settings(DEBUG=True)
@pytest.mark.django_db
def test_qlt_seed_demo_idempotency():
    call_command("seed_demo")
    first_cat_count = QualityCategoryConfig.objects.count()
    first_tpl_count = QualityAuditTemplate.objects.count()
    first_perm_count = Permission.objects.filter(module_code="FR-QLT").count()
    call_command("seed_demo")

    assert Workspace.objects.count() == len(V4_PORTALS)
    # Other modules may have provisioned additional permissions before this test.
    assert first_perm_count >= 22
    assert Permission.objects.filter(module_code="FR-QLT").count() == first_perm_count
    assert first_cat_count > 0
    assert first_cat_count == QualityCategoryConfig.objects.count()
    assert first_tpl_count == QualityAuditTemplate.objects.count()
    # Seeded baseline templates must never claim hospital approval by default
    assert not QualityCategoryConfig.objects.filter(is_hospital_approved=True).exists()
    assert not QualityAuditTemplate.objects.filter(is_hospital_approved=True).exists()
    assert DocumentNumberSequence.objects.filter(
        document_type__in=[
            "QLT_GRIEVANCE",
            "QLT_INCIDENT",
            "QLT_INFECTION",
            "QLT_CAPA",
            "QLT_AUDIT_RUN",
        ]
    ).count() == 5



@pytest.mark.django_db
def test_qlt_audit_template_retire_and_activate():
    env = _setup_qlt_env()
    admin = env["admin_client"]
    tpl = _data(
        admin.post(
            "/api/v1/quality/checklists/templates/",
            {
                "checklist_code": "QLT_RETIRE_TEST",
                "title": "Template Retirement Test",
                "audit_domain": "patient_safety",
                "items": [{"item_code": "PS-01", "question": "Bed rails up", "weight": 100, "is_critical": True}],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"qlt-tpl-ret-{uuid.uuid4()}",
        )
    )
    ret = admin.post(f"/api/v1/quality/checklists/templates/{tpl['id']}/retire/", {}, format="json")
    assert ret.status_code == 200
    assert _data(ret)["is_active"] is False
    act = admin.post(f"/api/v1/quality/checklists/templates/{tpl['id']}/activate/", {}, format="json")
    assert act.status_code == 200
    assert _data(act)["is_active"] is True
