"""Recoverable FR-COM delivery worker. Network I/O occurs outside transactions."""
from datetime import datetime, timedelta

from celery import shared_task
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.common.exceptions import NextCareApiError

from .com_services import (
    _attempt_external_delivery,
    _is_suppressed_by_preference,
    _resolve_recipient_and_preferences,
)
from .models import (
    CommunicationAttempt,
    CommunicationChannel,
    CommunicationDispatch,
    DeliveryStatus,
)


@shared_task(name="apps.notifications.tasks.process_pending_deliveries", ignore_result=True)
def process_pending_deliveries(limit=50):
    now = timezone.now()
    # An interrupted submission has an unknown outcome. Do not automatically resend it.
    stale = CommunicationDispatch.objects.filter(status=DeliveryStatus.PROCESSING,
        attempts__started_at__lt=now - timedelta(minutes=10), attempts__finished_at__isnull=True).distinct()
    for pk in stale.values_list("pk", flat=True)[:limit]:
        with transaction.atomic():
            row = CommunicationDispatch.objects.select_for_update().get(pk=pk)
            if row.status != DeliveryStatus.PROCESSING:
                continue
            row.status = DeliveryStatus.FAILED
            row.last_error_code = "SUBMISSION_UNKNOWN"
            row.last_error_message = "Submission outcome unknown; reconcile with provider before retry."
            row.next_retry_at = None
            row.save()
            row.attempts.filter(finished_at__isnull=True).update(finished_at=now, outcome="unknown", error_code="SUBMISSION_UNKNOWN")
    candidates = CommunicationDispatch.objects.exclude(channel=CommunicationChannel.IN_APP).filter(
        Q(status=DeliveryStatus.SCHEDULED, scheduled_at__lte=now) |
        Q(status=DeliveryStatus.PENDING, next_retry_at__isnull=True) |
        Q(status=DeliveryStatus.PENDING, next_retry_at__lte=now) | Q(status=DeliveryStatus.FAILED, next_retry_at__lte=now)
    ).order_by("created_at").values_list("pk", flat=True)[:limit]
    for pk in list(candidates):
        with transaction.atomic():
            row = CommunicationDispatch.objects.select_for_update(of=("self",)).select_related("template", "recipient_user", "hospital").get(pk=pk)
            due_schedule = row.status == DeliveryStatus.SCHEDULED and row.scheduled_at and row.scheduled_at <= now
            due_retry = row.status == DeliveryStatus.FAILED and row.next_retry_at and row.next_retry_at <= now
            if row.status != DeliveryStatus.PENDING and not due_schedule and not due_retry:
                continue
            from .models import NotificationPreference
            pref = NotificationPreference.objects.filter(user_id=row.recipient_user_id).first()
            if pref and pref.quiet_hours_start and pref.quiet_hours_end:
                local = timezone.localtime(now)
                start, end = pref.quiet_hours_start, pref.quiet_hours_end
                current = local.time().replace(tzinfo=None)
                quiet = (start <= current < end) if start < end else (current >= start or current < end) if start != end else False
                if quiet:
                    day = local.date() + timedelta(days=1 if start > end and current >= start else 0)
                    row.status = DeliveryStatus.PENDING
                    row.next_retry_at = timezone.make_aware(datetime.combine(day, end), timezone.get_current_timezone())
                    row.save(update_fields=["status", "next_retry_at", "updated_at"])
                    continue
            number = max(row.attempts.count() + 1, row.retry_count + 1)
            if number > row.max_retries + 1:
                row.next_retry_at = None
                row.save(update_fields=["next_retry_at", "updated_at"])
                continue
            row.status = DeliveryStatus.PROCESSING
            row.next_retry_at = None
            row.retry_count = number - 1
            row.save()
            attempt = CommunicationAttempt.objects.create(dispatch=row, number=number, started_at=timezone.now())
        try:
            _, _, pref, _, dest = _resolve_recipient_and_preferences(hospital=row.hospital,
                recipient_user_id=row.recipient_user_id, recipient_patient_id=row.recipient_patient_id,
                requested_language=row.language, channel=row.channel)
            if _is_suppressed_by_preference(pref=pref, channel=row.channel, event_type=row.event_type):
                row.status = DeliveryStatus.SUPPRESSED_BY_PREFERENCE
            elif not dest:
                row.status = DeliveryStatus.FAILED
                row.last_error_code = "DESTINATION_MISSING"
            else:
                _attempt_external_delivery(dispatch=row, raw_destination=dest, correlation_id=row.id)
                # Only explicit provider rejections with a safe retry time are retried.
        except NextCareApiError as exc:
            row.status = DeliveryStatus.FAILED
            row.last_error_code = exc.code[:80]
            row.next_retry_at = None
        with transaction.atomic():
            locked = CommunicationDispatch.objects.select_for_update().get(pk=pk)
            if locked.status != DeliveryStatus.PROCESSING:
                continue
            for field in ("status", "provider_key", "provider_message_id", "dispatched_at", "delivered_at",
                          "last_error_code", "last_error_message", "next_retry_at"):
                setattr(locked, field, getattr(row, field))
            locked.save()
            attempt.finished_at = timezone.now()
            attempt.outcome = row.status
            attempt.error_code = row.last_error_code
            attempt.save()


@shared_task(name="apps.notifications.tasks.process_reminders", ignore_result=True)
def process_reminders():
    from apps.administration.models import HospitalProfile

    from .reminder_config import reminder_settings
    for hospital in HospitalProfile.objects.filter(is_active=True).iterator():
        cfg = reminder_settings(hospital.id)
        _process_reminders_for_hospital(hospital.id, cfg["appointment_minutes"], cfg["followup_days"], cfg["maintenance_days"])


def _process_reminders_for_hospital(hospital_id, offsets, followup_days, maintenance_days):
    import uuid

    from apps.appointments.models import Appointment, AppointmentStatus
    from apps.appointments.services import _emit_appointment_notification_outbox
    from apps.assets.models import AssetStatus, MaintenancePlan
    from apps.integration.models import IntegrationOutbox
    from apps.opd.models import FollowUpPlanStatus, OpdFollowUpPlan

    from .services import create_notifications_for_users, resolve_scoped_recipients

    now = timezone.now()
    today = timezone.localdate()
    for minutes in offsets:
        ids = Appointment.objects.filter(department__hospital_id=hospital_id, status=AppointmentStatus.CONFIRMED,
            start_at__gt=now, start_at__lte=now + timedelta(minutes=minutes)).values_list("pk", flat=True)
        for pk in list(ids):
            with transaction.atomic():
                appt = Appointment.objects.select_for_update(skip_locked=True).filter(pk=pk,
                    status=AppointmentStatus.CONFIRMED, start_at__gt=now).first()
                if not appt:
                    continue
                key = f"scheduled-v{appt.version}-m{minutes}"
                if IntegrationOutbox.objects.filter(aggregate_id=pk, event_type="communications.notification_requested.v1",
                        payload__reminder_key=key).exists():
                    continue
                _emit_appointment_notification_outbox(appointment=appt, template_code="apt_reminder",
                    correlation_id=uuid.uuid4(), occurred_at=now, reminder_key=key)
    days = followup_days
    if days >= 0:
        ids = OpdFollowUpPlan.objects.filter(department__hospital_id=hospital_id, status=FollowUpPlanStatus.SCHEDULED,
            follow_up_date__gte=today, follow_up_date__lte=today + timedelta(days=days)).values_list("pk", flat=True)
        for pk in list(ids):
            with transaction.atomic():
                plan = OpdFollowUpPlan.objects.select_for_update(skip_locked=True).select_related("patient", "department").filter(
                    pk=pk, status=FollowUpPlanStatus.SCHEDULED, follow_up_date__gte=today).first()
                if not plan or not plan.patient.portal_user_id:
                    continue
                create_notifications_for_users(recipient_users=[plan.patient.portal_user],
                    event_type="opd.followup_reminder", event_key="opd-followup-" + str(pk) + "-" + str(plan.follow_up_date),
                    title="Follow-up visit reminder", message="A follow-up visit is scheduled for " + str(plan.follow_up_date) + ". Sign in to view details.",
                    resource_type="OpdFollowUpPlan", resource_id=pk, module_code="FR-POR",
                    workspace_slug="patient", department_id=plan.department_id, action_path="/portal/patient")
    days = maintenance_days
    if days >= 0:
        ids = MaintenancePlan.objects.filter(asset__current_department__hospital_id=hospital_id, next_due_date__lte=today + timedelta(days=days),
            asset__current_department__isnull=False).exclude(asset__operational_status__in=[
                AssetStatus.RETIRED, AssetStatus.DISPOSED]).values_list("pk", flat=True)
        for pk in list(ids):
            with transaction.atomic():
                plan = MaintenancePlan.objects.select_for_update(skip_locked=True).select_related("asset__current_department").filter(pk=pk).first()
                if not plan or plan.asset.operational_status in (AssetStatus.RETIRED, AssetStatus.DISPOSED):
                    continue
                dept = plan.asset.current_department
                if not dept:
                    continue
                users = resolve_scoped_recipients(workspace_slug="facilities", department_id=dept.id,
                    hospital_id=dept.hospital_id, required_permission=("FR-AST", "maintenance", "view"))
                if plan.assigned_technician_id and plan.assigned_technician.user_id:
                    users = [u for u in users if u.id == plan.assigned_technician.user_id]
                phase = "overdue" if plan.next_due_date < today else "due"
                create_notifications_for_users(recipient_users=users, event_type="ast.maintenance_alert",
                    event_key="ast-plan-" + str(pk) + "-" + str(plan.next_due_date) + "-" + phase,
                    title="Maintenance " + phase, message="Maintenance for asset " + plan.asset.asset_code + " is " + phase + ".",
                    resource_type="MaintenancePlan", resource_id=pk, module_code="FR-AST",
                    workspace_slug="facilities", department_id=dept.id, action_path="/portal/facilities")


    if days >= 0:
        from django.db.models import Exists, OuterRef

        from apps.assets.models import (
            CalibrationRecord,
            MaintenanceWorkOrder,
            WorkOrderStatus,
        )

        from .services import notify_asset_alert
        newer = CalibrationRecord.objects.filter(asset_id=OuterRef("asset_id"), calibration_date__gt=OuterRef("calibration_date"))
        calibrations = CalibrationRecord.objects.annotate(has_newer=Exists(newer)).filter(
            asset__current_department__hospital_id=hospital_id, has_newer=False, due_date__lte=today + timedelta(days=days), asset__current_department__isnull=False
        ).exclude(asset__operational_status__in=[AssetStatus.RETIRED, AssetStatus.DISPOSED]).select_related("asset__current_department")
        for cal in calibrations:
            phase = "overdue" if cal.due_date < today else "due"
            notify_asset_alert(department=cal.asset.current_department, event_key=f"ast-cal-{cal.id}-{phase}",
                resource_id=cal.id, resource_type="CalibrationRecord",
                message="Calibration for asset " + cal.asset.asset_code + " is " + phase + ".")
        orders = MaintenanceWorkOrder.objects.filter(asset__current_department__hospital_id=hospital_id, status__in=[WorkOrderStatus.OPEN, WorkOrderStatus.IN_PROGRESS,
            WorkOrderStatus.AWAITING_PARTS], assigned_technician__user__isnull=False,
            asset__current_department__isnull=False).exclude(asset__operational_status__in=[AssetStatus.RETIRED, AssetStatus.DISPOSED]
            ).select_related("asset__current_department", "assigned_technician")
        for order in orders:
            notify_asset_alert(department=order.asset.current_department, event_key=f"ast-assigned-{order.id}-{order.assigned_technician_id}",
                resource_id=order.id, resource_type="MaintenanceWorkOrder", assigned_user_id=order.assigned_technician.user_id,
                message="Maintenance work order " + order.work_order_number + " has been assigned.")


@shared_task(name="apps.notifications.tasks.process_announcements", ignore_result=True)
def process_announcements():
    import logging
    import uuid
    from types import SimpleNamespace

    from apps.audit.models import AuditOutcome
    from apps.common.audit import record_audit_event
    from apps.iam.services import active_grants_for_user

    from .announcement_services import transition
    from .models import AnnouncementStatus, HospitalAnnouncement
    now = timezone.now()
    for pk in list(HospitalAnnouncement.objects.filter(status=AnnouncementStatus.PUBLISHED,
            expires_at__lte=now).values_list("pk", flat=True)):
        with transaction.atomic():
            row = HospitalAnnouncement.objects.select_for_update(skip_locked=True).filter(pk=pk,
                status=AnnouncementStatus.PUBLISHED, expires_at__lte=now).first()
            if row:
                row.status = AnnouncementStatus.EXPIRED
                row.save(update_fields=["status"])
                record_audit_event(action="com.announcement.expired", module_code="FR-COM",
                    resource_type="HospitalAnnouncement", resource_id=row.id, outcome=AuditOutcome.SUCCESS)
    for pk in list(HospitalAnnouncement.objects.filter(status=AnnouncementStatus.SCHEDULED,
            scheduled_for__lte=now).values_list("pk", flat=True)):
        try:
            with transaction.atomic():
                row = HospitalAnnouncement.objects.select_for_update(skip_locked=True).filter(pk=pk,
                    status=AnnouncementStatus.SCHEDULED, scheduled_for__lte=now).first()
                if not row:
                    continue
                from apps.iam.models import WorkspaceGrant
                grant = WorkspaceGrant.objects.select_related("user_role__user").filter(pk=row.scheduled_grant_id).first()
                if not grant or not active_grants_for_user(grant.user_role.user).filter(pk=grant.pk).exists():
                    continue
                request = SimpleNamespace(user=grant.user_role.user, active_grant=grant, auth=None,
                    META={}, headers={"Idempotency-Key": "scheduled-announcement-" + str(pk)}, request_id=uuid.uuid4())
                transition(request, pk, "publish", staff=grant.workspace.slug == "hrms")
        except Exception:
            logging.getLogger("nextcare.notifications").exception("Scheduled announcement publication failed")
