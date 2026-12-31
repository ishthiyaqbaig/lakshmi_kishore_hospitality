"""Permission-checked announcement lifecycle."""
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.administration.models import Department
from apps.administration.services import allocate_sequence_number
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.iam.models import PermissionAction, Role, Workspace

from .com_services import (
    publish_hospital_announcement,
    resolve_com_actor_context,
    validate_external_message_privacy,
)
from .models import AnnouncementStatus, HospitalAnnouncement


def actor_for(request, action, *, staff=False):
    return resolve_com_actor_context(request, required_permissions=[("FR-COM", "staff_announcement" if staff else "announcement", action)],
                                     audit_resource_type="HospitalAnnouncement")


def scoped_row(actor, pk, lock=False):
    qs = HospitalAnnouncement.objects.select_for_update() if lock else HospitalAnnouncement.objects.all()
    row = get_object_or_404(qs, pk=pk, hospital=actor.hospital)
    if not actor.is_hospital_scoped and row.target_department_id != actor.department_id:
        raise PermissionDenied()
    return row


def audit(request, actor, row, action):
    record_audit_event(request=request, actor_user=actor.user, actor_role_code=actor.role_code,
        action="com.announcement." + action, module_code="FR-COM", resource_type="HospitalAnnouncement",
        resource_id=row.id, outcome=AuditOutcome.SUCCESS, after_snapshot={"status": row.status})


def save_draft(request, data, pk=None, *, staff=False):
    actor = actor_for(request, PermissionAction.UPDATE if pk else PermissionAction.CREATE, staff=staff)
    title, message = validate_external_message_privacy(subject=data["title"], body=data["message"])
    dept_id = data.get("target_department_id")
    dept = get_object_or_404(Department, pk=dept_id, hospital=actor.hospital, is_active=True) if dept_id else None
    if not actor.is_hospital_scoped and (not dept or dept.id != actor.department_id):
        raise PermissionDenied()
    ws = data.get("target_workspace_slug", "")
    if staff and (actor.workspace_slug != "hrms" or ws != "hrms" or data.get("target_role_codes")):
        raise PermissionDenied()
    if ws and not Workspace.objects.filter(slug=ws, is_enabled=True).exists():
        raise ValidationError("Unknown workspace.")
    roles = data.get("target_role_codes", [])
    if set(roles) - set(Role.objects.filter(code__in=roles).values_list("code", flat=True)):
        raise ValidationError("Unknown role.")
    if data.get("publish_externally"):
        raise ValidationError("External announcement delivery requires a separately configured workflow.")
    with transaction.atomic():
        if pk:
            row = scoped_row(actor, pk, True)
            if row.status not in (AnnouncementStatus.DRAFT, AnnouncementStatus.SCHEDULED):
                raise ValidationError("Only drafts and scheduled announcements can be edited.")
            row.status = AnnouncementStatus.DRAFT
            row.scheduled_for = row.scheduled_grant_id = None
        else:
            number, _, _ = allocate_sequence_number("COM_ANNOUNCEMENT", default_prefix="ANN", default_padding=6)
            row = HospitalAnnouncement(announcement_number=number, hospital=actor.hospital, created_by=actor.user,
                                       status=AnnouncementStatus.DRAFT)
        row.title, row.message, row.language = title, message, data["language"]
        row.target_department, row.target_workspace_slug, row.target_role_codes = dept, ws, roles
        row.priority = data["priority"]
        row.expires_at = data.get("expires_at")
        row.save()
        audit(request, actor, row, "draft_saved")
    return row


def announcement_payload(row):
    return {"title": row.title, "message": row.message, "language": row.language,
            "target_department_id": row.target_department_id, "target_workspace_slug": row.target_workspace_slug,
            "target_role_codes": row.target_role_codes, "priority": row.priority, "publish_externally": False}


def transition(request, pk, action, when=None, *, staff=False):
    actor = actor_for(request, PermissionAction.CREATE if action == "publish" else PermissionAction.UPDATE, staff=staff)
    with transaction.atomic():
        row = scoped_row(actor, pk, True)
        if staff and (actor.workspace_slug != "hrms" or row.target_workspace_slug != "hrms"):
            raise PermissionDenied()
        now = timezone.now()
        if action == "publish":
            return publish_hospital_announcement(request, announcement_payload(row), existing_id=row.id, staff=staff)[0]
        if action == "schedule" and row.status == AnnouncementStatus.DRAFT:
            if not when or when <= now or (row.expires_at and row.expires_at <= when):
                raise ValidationError("Choose a future publication time before expiry.")
            row.status, row.scheduled_for, row.scheduled_grant_id = AnnouncementStatus.SCHEDULED, when, actor.grant.id
        elif action == "withdraw" and row.status in (AnnouncementStatus.SCHEDULED, AnnouncementStatus.PUBLISHED):
            row.status = AnnouncementStatus.WITHDRAWN
        elif action == "archive" and row.status in (AnnouncementStatus.WITHDRAWN, AnnouncementStatus.EXPIRED, AnnouncementStatus.DRAFT):
            row.status = AnnouncementStatus.ARCHIVED
        else:
            raise ValidationError("Invalid announcement transition.")
        row.save()
        audit(request, actor, row, action)
    return row
