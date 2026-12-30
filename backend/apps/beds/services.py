import logging
import uuid
from dataclasses import dataclass
from typing import Any

from django.apps import apps as django_apps
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q
from django.utils import timezone
from redis.exceptions import RedisError
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.administration.models import Department, HospitalProfile, ServiceCatalog
from apps.administration.services import allocate_sequence_number
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    acquire_idempotency_lease,
    complete_idempotency_lease,
    compute_request_sha256,
    release_failed_idempotency_lease,
    validate_idempotency_key,
)
from apps.common.realtime import emit_workspace_event, validate_realtime_envelope
from apps.iam.models import PermissionAction, ScopeType, WorkspaceGrant
from apps.iam.services import active_grants_for_user, has_scoped_permission
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch
from apps.opd.models import (
    AdmissionRecommendationStatus,
    Encounter,
    OpdAdmissionRecommendation,
)
from apps.patients.models import IdentityStatus, Patient

from .models import (
    ACTIVE_RESERVATION_OR_ALLOCATION_STATUSES,
    AllocationSourceContext,
    Bed,
    BedAllocation,
    BedAllocationStatus,
    BedEventType,
    BedStatus,
    BedTransferHistory,
    Room,
    Ward,
)
from .serializers import (
    BedAllocationSerializer,
    BedSerializer,
    RoomSerializer,
    WardSerializer,
)

logger = logging.getLogger("nextcare.beds")

HOSPITAL_SCOPED_BED_ROLES = frozenset({"R-01", "R-02", "R-05"})


@dataclass(frozen=True)
class BedActorContext:
    user: Any
    grant: WorkspaceGrant
    role_code: str
    hospital: HospitalProfile
    department_id: uuid.UUID | None
    is_hospital_scoped: bool


def _parse_uuid_or_404(raw_id: Any, label: str = "Resource") -> uuid.UUID:
    if isinstance(raw_id, uuid.UUID):
        return raw_id
    try:
        return uuid.UUID(str(raw_id))
    except (TypeError, ValueError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message=f"{label} was not found.",
            status_code=404,
        ) from exc


def resolve_bed_actor_context(
    request,
    *,
    required_permissions: list[tuple[str, str, str]] | None = None,
    target_department_id: uuid.UUID | None = None,
    audit_resource_type: str = "Bed",
    audit_resource_id: uuid.UUID | None = None,
) -> BedActorContext:
    user = getattr(request, "user", None)
    grant = getattr(request, "active_grant", None)
    if grant is None and user is not None and getattr(user, "is_authenticated", False):
        session = getattr(request, "auth", None)
        if session is not None:
            grant = (
                active_grants_for_user(user)
                .select_related(
                    "workspace",
                    "user_role__role",
                    "user_role__department",
                    "user_role__department__hospital",
                )
                .filter(id=session.active_grant_id)
                .first()
            )
    if grant is None:
        raise PermissionDenied("Active workspace grant is required.")

    role_code = grant.user_role.role.code
    dept = grant.user_role.department
    hospital = (
        dept.hospital
        if dept is not None
        else HospitalProfile.objects.filter(is_active=True).order_by("created_at").first()
    )
    if hospital is None:
        raise NextCareApiError(
            code="HOSPITAL_NOT_CONFIGURED",
            message="No active HospitalProfile is configured.",
            status_code=409,
        )

    is_hospital_scoped = role_code in HOSPITAL_SCOPED_BED_ROLES
    if required_permissions:
        authorized = any(
            has_scoped_permission(
                user,
                grant,
                module_code=mod,
                resource_code=res,
                action=act,
                department_id=target_department_id,
            )
            for mod, res, act in required_permissions
        )
        if not authorized:
            record_audit_event(
                request=request,
                actor_user=user,
                actor_role_code=role_code,
                action="auth.permission_denied",
                module_code="FR-BED",
                resource_type=audit_resource_type,
                resource_id=audit_resource_id,
                outcome=AuditOutcome.DENIED,
                reason="missing_bed_scope_or_permission",
            )
            raise PermissionDenied("Required FR-BED permission or department scope is not granted.")

    if (
        not is_hospital_scoped
        and target_department_id is not None
        and grant.user_role.department_id != target_department_id
    ):
        has_hosp_perm = any(
            has_scoped_permission(
                user,
                grant,
                module_code=mod,
                resource_code=res,
                action=act,
                department_id=None,
            )
            for mod, res, act in (required_permissions or ())
        )
        # Verify caller isn't department-bound into a different department
        if not has_hosp_perm or grant.user_role.department_id is not None:
            from apps.iam.models import RolePermission

            has_explicit_hospital_binding = RolePermission.objects.filter(
                role_id=grant.user_role.role_id,
                scope_type=ScopeType.HOSPITAL,
                permission__module_code="FR-BED",
            ).exists()
            if not has_explicit_hospital_binding:
                record_audit_event(
                    request=request,
                    actor_user=user,
                    actor_role_code=role_code,
                    action="auth.permission_denied",
                    module_code="FR-BED",
                    resource_type=audit_resource_type,
                    resource_id=audit_resource_id,
                    outcome=AuditOutcome.DENIED,
                    reason=f"cross_department_bed_access:{target_department_id}",
                )
                raise PermissionDenied("Cross-department ward/bed access is not permitted.")

    return BedActorContext(
        user=user,
        grant=grant,
        role_code=role_code,
        hospital=hospital,
        department_id=grant.user_role.department_id,
        is_hospital_scoped=is_hospital_scoped,
    )


def _safe_emit_bed_realtime(
    *,
    workspace_slug: str,
    event_type: str,
    resource_type: str,
    resource_id: uuid.UUID,
    version: int,
    status_value: str,
    department_id: uuid.UUID | None,
    correlation_id: uuid.UUID,
    occurred_at,
) -> None:
    try:
        envelope = validate_realtime_envelope(
            {
                "event_id": str(uuid.uuid4()),
                "event_type": event_type,
                "schema_version": 1,
                "resource_type": resource_type,
                "resource_id": str(resource_id),
                "version": version,
                "status": status_value,
                "department_id": str(department_id) if department_id else None,
                "occurred_at": occurred_at.isoformat(),
                "correlation_id": str(correlation_id),
            }
        )
        emit_workspace_event(f"workspace_{workspace_slug}", envelope)
    except (RedisError, Exception):
        logger.warning(
            "Bed realtime dispatch skipped after non-fatal error",
            extra={"event_type": event_type, "resource_id": str(resource_id)},
            exc_info=True,
        )


def _emit_bed_outbox_cleaning_requested(
    *,
    bed: Bed,
    trigger_reason: str,
    reason_notes: str,
    actor_user_id: uuid.UUID,
    correlation_id: uuid.UUID,
    occurred_at,
) -> None:
    event_id = uuid.uuid4()
    bed.cleaning_request_event_id = event_id
    bed.save(update_fields=["cleaning_request_event_id", "updated_at"])
    idem_key = f"bed-clean-req-{bed.id}-v{bed.version}-{event_id.hex[:8]}"
    outbox = IntegrationOutbox.objects.create(
        event_id=event_id,
        event_type="bed.cleaning_requested.v1",
        aggregate_type="Bed",
        aggregate_id=str(bed.id),
        payload={
            "event_id": str(event_id),
            "cleaning_request_event_id": str(event_id),
            "source_module": "FR-BED",
            "bed_id": str(bed.id),
            "bed_code": bed.bed_code,
            "ward_id": str(bed.ward_id),
            "ward_code": bed.ward.code,
            "room_id": str(bed.room_id),
            "room_number": bed.room.room_number,
            "department_id": str(bed.ward.department_id),
            "is_isolation_cleaning": bool(bed.is_isolation_bed),
            "trigger_reason": trigger_reason,
            "reason_notes": (reason_notes or "")[:300],
            "occurred_at": occurred_at.isoformat(),
            "requested_by_user_id": str(actor_user_id),
            "idempotency_key": idem_key,
            "correlation_id": str(correlation_id),
        },
        occurred_at=occurred_at,
        available_at=occurred_at,
        correlation_id=correlation_id,
    )
    transaction.on_commit(lambda oid=outbox.id: schedule_outbox_dispatch(oid))


def _emit_bed_outbox_allocation_changed(
    *,
    event_action: str,
    allocation: BedAllocation,
    bed: Bed,
    from_bed_id: uuid.UUID | None,
    actor_user_id: uuid.UUID,
    correlation_id: uuid.UUID,
    occurred_at,
) -> None:
    event_id = uuid.uuid4()
    outbox = IntegrationOutbox.objects.create(
        event_id=event_id,
        event_type="bed.allocation_changed.v1",
        aggregate_type="BedAllocation",
        aggregate_id=str(allocation.id),
        payload={
            "event_id": str(event_id),
            "source_module": "FR-BED",
            "event_action": event_action,
            "allocation_id": str(allocation.id),
            "allocation_number": allocation.allocation_number,
            "bed_id": str(bed.id),
            "bed_code": bed.bed_code,
            "ward_id": str(bed.ward_id),
            "department_id": str(bed.ward.department_id),
            "patient_id": str(allocation.patient_id),
            "admission_id": str(allocation.admission_id) if allocation.admission_id else None,
            "encounter_id": str(allocation.encounter_id) if allocation.encounter_id else None,
            "from_bed_id": str(from_bed_id) if from_bed_id else None,
            "daily_charge_service_code": (
                bed.daily_charge_service.service_code if bed.daily_charge_service_id else None
            ),
            "isolation_precaution": bool(allocation.isolation_precaution),
            "source_context": allocation.source_context,
            "occurred_at": occurred_at.isoformat(),
            "actor_user_id": str(actor_user_id),
            "correlation_id": str(correlation_id),
        },
        occurred_at=occurred_at,
        available_at=occurred_at,
        correlation_id=correlation_id,
    )
    transaction.on_commit(lambda oid=outbox.id: schedule_outbox_dispatch(oid))


def _try_notify_bed_event(
    *,
    workspace_slug: str,
    event_type: str,
    event_key: str,
    title: str,
    message: str,
    resource_type: str,
    resource_id: uuid.UUID,
    department_id: uuid.UUID,
    correlation_id: uuid.UUID,
    created_by,
) -> None:
    if not django_apps.is_installed("apps.notifications"):
        return
    from apps.notifications.services import try_notify_scoped_recipients

    try_notify_scoped_recipients(
        workspace_slug=workspace_slug,
        event_type=event_type,
        event_key=event_key,
        title=title,
        message=message,
        resource_type=resource_type,
        resource_id=resource_id,
        module_code="FR-BED",
        department_id=department_id,
        action_path=f"/portal/{workspace_slug}",
        correlation_id=correlation_id,
        created_by=created_by,
    )


def _bed_prefetched_qs(hospital_id: uuid.UUID):
    active_alloc_qs = BedAllocation.objects.select_related("patient").filter(
        allocation_status__in=list(ACTIVE_RESERVATION_OR_ALLOCATION_STATUSES)
    )
    return (
        Bed.objects.filter(hospital_id=hospital_id)
        .select_related(
            "ward",
            "ward__department",
            "room",
            "daily_charge_service",
            "last_cleaned_by",
        )
        .prefetch_related(
            Prefetch(
                "allocations",
                queryset=active_alloc_qs,
                to_attr="_prefetched_active_allocations",
            )
        )
    )


def get_occupancy_board(
    request,
    *,
    ward_id_raw: str | None = None,
    status_filter: str | None = None,
    isolation_only: bool = False,
    clean_only: bool = False,
    search: str | None = None,
) -> dict[str, Any]:
    ward_uuid: uuid.UUID | None = None
    target_ward: Ward | None = None
    if ward_id_raw:
        ward_uuid = _parse_uuid_or_404(ward_id_raw, "Ward")
        target_ward = Ward.objects.filter(id=ward_uuid).first()

    ctx = resolve_bed_actor_context(
        request,
        required_permissions=[("FR-BED", "bed", PermissionAction.VIEW)],
        target_department_id=target_ward.department_id if target_ward else None,
        audit_resource_type="Ward" if target_ward else "Bed",
        audit_resource_id=target_ward.id if target_ward else None,
    )

    ward_qs = Ward.objects.filter(hospital=ctx.hospital).select_related("department")
    room_qs = Room.objects.filter(hospital=ctx.hospital).select_related("ward")
    bed_qs = _bed_prefetched_qs(ctx.hospital.id)

    if not ctx.is_hospital_scoped and ctx.department_id is not None:
        ward_qs = ward_qs.filter(department_id=ctx.department_id)
        room_qs = room_qs.filter(ward__department_id=ctx.department_id)
        bed_qs = bed_qs.filter(ward__department_id=ctx.department_id)

    if ward_uuid is not None:
        ward_qs = ward_qs.filter(id=ward_uuid)
        room_qs = room_qs.filter(ward_id=ward_uuid)
        bed_qs = bed_qs.filter(ward_id=ward_uuid)

    all_active_beds = list(bed_qs.filter(is_active=True))
    counts = {s: 0 for s in BedStatus.values}
    for b in all_active_beds:
        counts[b.status] = counts.get(b.status, 0) + 1
    total_active = len(all_active_beds)
    occ_pct = round((counts[BedStatus.OCCUPIED] / total_active) * 100.0, 1) if total_active else 0.0

    filtered_beds = bed_qs
    if status_filter:
        filtered_beds = filtered_beds.filter(status=status_filter)
    if isolation_only:
        filtered_beds = filtered_beds.filter(
            Q(is_isolation_bed=True) | Q(room__is_isolation_room=True)
        )
    if clean_only:
        filtered_beds = filtered_beds.filter(is_clean=True, status=BedStatus.AVAILABLE)
    if search and search.strip():
        q = search.strip()
        filtered_beds = filtered_beds.filter(
            Q(bed_code__icontains=q)
            | Q(bed_label__icontains=q)
            | Q(ward__name__icontains=q)
            | Q(room__room_number__icontains=q)
        )

    return {
        "summary": {
            "total_beds": total_active,
            "available": counts[BedStatus.AVAILABLE],
            "reserved": counts[BedStatus.RESERVED],
            "occupied": counts[BedStatus.OCCUPIED],
            "cleaning_required": counts[BedStatus.CLEANING_REQUIRED],
            "cleaning_in_progress": counts[BedStatus.CLEANING_IN_PROGRESS],
            "isolation_blocked": counts[BedStatus.ISOLATION_BLOCKED],
            "out_of_service": counts[BedStatus.OUT_OF_SERVICE],
            "occupancy_percent": occ_pct,
            "valid_statuses": list(BedStatus.values),
        },
        "wards": list(ward_qs.order_by("name", "code")),
        "rooms": list(room_qs.order_by("ward__name", "room_number")),
        "beds": list(filtered_beds.order_by("ward__name", "room__room_number", "bed_code")),
    }


def list_wards(request):
    ctx = resolve_bed_actor_context(request, audit_resource_type="Ward")
    qs = Ward.objects.filter(hospital=ctx.hospital).select_related("department")
    if not ctx.is_hospital_scoped and ctx.department_id is not None:
        qs = qs.filter(department_id=ctx.department_id)
    return qs.order_by("name", "code")


def create_ward(request, validated_data: dict[str, Any]) -> Ward:
    ctx = resolve_bed_actor_context(request, audit_resource_type="Ward")
    dept = Department.objects.filter(
        id=validated_data["department_id"], hospital=ctx.hospital, is_active=True
    ).first()
    if dept is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Active department in caller hospital was not found.",
            status_code=404,
        )
    try:
        with transaction.atomic():
            ward = Ward.objects.create(
                hospital=ctx.hospital,
                department=dept,
                code=validated_data["code"].strip().upper(),
                name=validated_data["name"].strip(),
                ward_type=validated_data["ward_type"],
                floor_label=validated_data.get("floor_label", ""),
                gender_policy=validated_data["gender_policy"],
                is_active=validated_data.get("is_active", True),
                created_by=ctx.user,
            )
            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="bed.ward.created",
                module_code="FR-BED",
                resource_type="Ward",
                resource_id=ward.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={"code": ward.code, "name": ward.name, "ward_type": ward.ward_type},
            )
    except IntegrityError as exc:
        raise NextCareApiError(
            code="DUPLICATE_WARD_CODE",
            message="A ward with this code already exists in the hospital.",
            status_code=409,
        ) from exc
    return Ward.objects.select_related("department").get(id=ward.id)


def update_ward(request, ward_id_raw: str, validated_data: dict[str, Any]) -> Ward:
    ctx = resolve_bed_actor_context(request, audit_resource_type="Ward")
    ward_uuid = _parse_uuid_or_404(ward_id_raw, "Ward")
    with transaction.atomic():
        ward = Ward.objects.select_for_update().filter(id=ward_uuid, hospital=ctx.hospital).first()
        if ward is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Ward was not found.", status_code=404
            )
        if validated_data.get("is_active") is False and (
            Bed.objects.filter(
                ward=ward, status__in=[BedStatus.RESERVED, BedStatus.OCCUPIED]
            ).exists()
        ):
            raise NextCareApiError(
                code="WARD_HAS_ACTIVE_BEDS",
                message="Cannot deactivate a ward with reserved or occupied beds.",
                status_code=409,
            )
        for field in ("name", "ward_type", "floor_label", "gender_policy", "is_active"):
            if field in validated_data:
                setattr(ward, field, validated_data[field])
        ward.updated_by = ctx.user
        ward.save()
        record_audit_event(
            request=request,
            actor_user=ctx.user,
            actor_role_code=ctx.role_code,
            action="bed.ward.updated",
            module_code="FR-BED",
            resource_type="Ward",
            resource_id=ward.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot=WardSerializer(ward).data,
        )
    return Ward.objects.select_related("department").get(id=ward.id)


def list_rooms(request, *, ward_id_raw: str | None = None):
    ctx = resolve_bed_actor_context(request, audit_resource_type="Room")
    qs = Room.objects.filter(hospital=ctx.hospital).select_related("ward")
    if not ctx.is_hospital_scoped and ctx.department_id is not None:
        qs = qs.filter(ward__department_id=ctx.department_id)
    if ward_id_raw:
        qs = qs.filter(ward_id=_parse_uuid_or_404(ward_id_raw, "Ward"))
    return qs.order_by("ward__name", "room_number")


def create_room(request, validated_data: dict[str, Any]) -> Room:
    ctx = resolve_bed_actor_context(request, audit_resource_type="Room")
    ward = Ward.objects.filter(id=validated_data["ward_id"], hospital=ctx.hospital).first()
    if ward is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Ward was not found.", status_code=404
        )
    try:
        with transaction.atomic():
            ward = Ward.objects.select_for_update().get(id=ward.id, hospital=ctx.hospital)
            if not ward.is_active:
                raise NextCareApiError(code="INACTIVE_ROOM_OR_WARD", message="Cannot configure rooms in an inactive ward.", status_code=409)
            room = Room.objects.create(
                hospital=ctx.hospital,
                ward=ward,
                room_number=validated_data["room_number"].strip(),
                room_type=validated_data["room_type"],
                floor_label=validated_data.get("floor_label", "") or ward.floor_label,
                bed_capacity=validated_data["bed_capacity"],
                is_isolation_room=validated_data.get("is_isolation_room", False),
                is_active=validated_data.get("is_active", True),
                created_by=ctx.user,
            )
            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="bed.room.created",
                module_code="FR-BED",
                resource_type="Room",
                resource_id=room.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot=RoomSerializer(room).data,
            )
    except IntegrityError as exc:
        raise NextCareApiError(
            code="DUPLICATE_ROOM_NUMBER",
            message="Room number already exists in this ward.",
            status_code=409,
        ) from exc
    return Room.objects.select_related("ward").get(id=room.id)


def update_room(request, room_id_raw: str, validated_data: dict[str, Any]) -> Room:
    ctx = resolve_bed_actor_context(request, audit_resource_type="Room")
    room_uuid = _parse_uuid_or_404(room_id_raw, "Room")
    with transaction.atomic():
        room = Room.objects.select_for_update().filter(id=room_uuid, hospital=ctx.hospital).first()
        if room is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Room was not found.", status_code=404
            )
        if validated_data.get("is_active") is False and Bed.objects.filter(
            room=room, status__in=[BedStatus.RESERVED, BedStatus.OCCUPIED]
        ).exists():
            raise NextCareApiError(code="ROOM_ACTIVE_OCCUPANCY",
                message="Cannot deactivate a room with reserved or occupied beds.", status_code=409)
        if "bed_capacity" in validated_data:
            existing_active_beds = Bed.objects.filter(room=room, is_active=True).count()
            if validated_data["bed_capacity"] < existing_active_beds:
                raise ValidationError(
                    {
                        "bed_capacity": [
                            f"Capacity cannot be lower than active beds count ({existing_active_beds})."
                        ]
                    }
                )
        for field in ("room_type", "floor_label", "bed_capacity", "is_isolation_room", "is_active"):
            if field in validated_data:
                setattr(room, field, validated_data[field])
        room.updated_by = ctx.user
        room.save()
        record_audit_event(
            request=request,
            actor_user=ctx.user,
            actor_role_code=ctx.role_code,
            action="bed.room.updated",
            module_code="FR-BED",
            resource_type="Room",
            resource_id=room.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot=RoomSerializer(room).data,
        )
    return Room.objects.select_related("ward").get(id=room.id)


def create_bed(request, validated_data: dict[str, Any]) -> Bed:
    ctx = resolve_bed_actor_context(request, audit_resource_type="Bed")
    room = (
        Room.objects.select_related("ward")
        .filter(id=validated_data["room_id"], hospital=ctx.hospital)
        .first()
    )
    if room is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Room was not found.", status_code=404
        )
    if not room.is_active or not room.ward.is_active:
        raise NextCareApiError(
            code="INACTIVE_ROOM_OR_WARD",
            message="Cannot configure beds in an inactive room or ward.",
            status_code=409,
        )

    service = None
    svc_id = validated_data.get("daily_charge_service_id")
    if svc_id is not None:
        service = ServiceCatalog.objects.filter(id=svc_id, is_active=True).first()
        if service is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Daily bed charge service was not found or is inactive.",
                status_code=404,
            )

    try:
        with transaction.atomic():
            ward = Ward.objects.select_for_update().get(id=room.ward_id, hospital=ctx.hospital)
            room = Room.objects.select_for_update().get(id=room.id, hospital=ctx.hospital)
            if not room.is_active or not ward.is_active:
                raise NextCareApiError(code="INACTIVE_ROOM_OR_WARD",
                    message="Cannot configure beds in an inactive room or ward.", status_code=409)
            active_in_room = Bed.objects.filter(room=room, is_active=True).count()
            if validated_data.get("is_active", True) and active_in_room >= room.bed_capacity:
                raise NextCareApiError(
                    code="ROOM_CAPACITY_EXCEEDED",
                    message=f"Room {room.room_number} already has {active_in_room}/{room.bed_capacity} active beds.",
                    status_code=409,
                )
            bed = Bed.objects.create(
                hospital=ctx.hospital,
                ward=room.ward,
                room=room,
                bed_code=validated_data["bed_code"].strip().upper(),
                bed_label=validated_data["bed_label"].strip(),
                bed_type=validated_data["bed_type"],
                status=BedStatus.AVAILABLE,
                is_clean=True,
                is_isolation_bed=validated_data.get("is_isolation_bed", False)
                or room.is_isolation_room,
                daily_charge_service=service,
                is_active=validated_data.get("is_active", True),
                created_by=ctx.user,
            )
            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="bed.created",
                module_code="FR-BED",
                resource_type="Bed",
                resource_id=bed.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={"bed_code": bed.bed_code, "ward_id": str(bed.ward_id)},
            )
    except IntegrityError as exc:
        raise NextCareApiError(
            code="DUPLICATE_BED_CODE",
            message="A bed with this bed_code already exists in the hospital.",
            status_code=409,
        ) from exc
    return _bed_prefetched_qs(ctx.hospital.id).get(id=bed.id)


def update_bed(request, bed_id_raw: str, validated_data: dict[str, Any]) -> Bed:
    ctx = resolve_bed_actor_context(request, audit_resource_type="Bed")
    bed_uuid = _parse_uuid_or_404(bed_id_raw, "Bed")
    with transaction.atomic():
        bed = (
            Bed.objects.select_for_update()
            .filter(id=bed_uuid, hospital=ctx.hospital)
            .first()
        )
        if bed is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Bed was not found.", status_code=404
            )
        if validated_data.get("is_active") is False and bed.status in (
            BedStatus.RESERVED,
            BedStatus.OCCUPIED,
        ):
            raise NextCareApiError(
                code="BED_ACTIVE_OCCUPANCY",
                message="Cannot deactivate a bed that is reserved or occupied.",
                status_code=409,
            )
        if "daily_charge_service_id" in validated_data:
            svc_id = validated_data["daily_charge_service_id"]
            if svc_id is None:
                bed.daily_charge_service = None
            else:
                svc = ServiceCatalog.objects.filter(id=svc_id, is_active=True).first()
                if svc is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Daily charge service was not found or is inactive.",
                        status_code=404,
                    )
                bed.daily_charge_service = svc
        for field in ("bed_label", "bed_type", "is_isolation_bed", "is_active"):
            if field in validated_data:
                setattr(bed, field, validated_data[field])
        bed.version += 1
        bed.updated_by = ctx.user
        bed.save()
        record_audit_event(
            request=request,
            actor_user=ctx.user,
            actor_role_code=ctx.role_code,
            action="bed.updated",
            module_code="FR-BED",
            resource_type="Bed",
            resource_id=bed.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"bed_code": bed.bed_code, "is_active": bed.is_active},
        )
    return _bed_prefetched_qs(ctx.hospital.id).get(id=bed.id)


def _validate_patient_for_bed_assignment(
    hospital_id: uuid.UUID, patient_id: uuid.UUID
) -> Patient:
    patient = Patient.objects.filter(id=patient_id, hospital_id=hospital_id).first()
    if patient is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Patient was not found in this hospital.",
            status_code=404,
        )
    if patient.identity_status == IdentityStatus.MERGED or patient.merged_into_patient_id is not None:
        raise NextCareApiError(
            code="PATIENT_MERGED",
            message="Cannot allocate or reserve a bed for a merged patient record.",
            status_code=409,
        )
    return patient


def _resolve_linked_context(
    hospital_id: uuid.UUID,
    patient: Patient,
    *,
    encounter_id: uuid.UUID | None,
    admission_recommendation_id: uuid.UUID | None,
) -> tuple[Encounter | None, OpdAdmissionRecommendation | None]:
    enc = None
    if encounter_id is not None:
        enc = Encounter.objects.filter(id=encounter_id, patient_id=patient.id).first()
        if enc is None:
            raise NextCareApiError(
                code="INVALID_ENCOUNTER",
                message="Encounter does not belong to the selected patient.",
                status_code=400,
            )
    adm_rec = None
    if admission_recommendation_id is not None:
        adm_rec = OpdAdmissionRecommendation.objects.filter(
            id=admission_recommendation_id, patient_id=patient.id
        ).first()
        if adm_rec is None or adm_rec.status == AdmissionRecommendationStatus.CANCELLED:
            raise NextCareApiError(
                code="INVALID_ADMISSION_RECOMMENDATION",
                message="Active OPD admission recommendation for patient was not found.",
                status_code=400,
            )
    return enc, adm_rec


def _lock_bed_parents(hospital, bed_ids):
    """Serialize allocation against ward/room deactivation, in a stable lock order."""
    parents = list(Bed.objects.filter(hospital=hospital, id__in=bed_ids).values_list("ward_id", "room_id"))
    list(Ward.objects.select_for_update().filter(hospital=hospital, id__in={w for w, _ in parents}).order_by("id"))
    list(Room.objects.select_for_update().filter(hospital=hospital, id__in={r for _, r in parents}).order_by("id"))


def _assert_bed_allocatable_clean(bed: Bed) -> None:
    if not bed.is_active or not bed.room.is_active or not bed.ward.is_active:
        raise NextCareApiError(
            code="BED_INACTIVE",
            message="Bed, room, or ward is inactive and cannot be allocated.",
            status_code=409,
        )
    if not bed.is_clean or bed.status in (
        BedStatus.CLEANING_REQUIRED,
        BedStatus.CLEANING_IN_PROGRESS,
    ):
        raise NextCareApiError(
            code="BED_UNCLEAN",
            message=f"Bed {bed.bed_code} requires completed cleaning before allocation.",
            status_code=409,
        )
    if bed.status in (BedStatus.ISOLATION_BLOCKED, BedStatus.OUT_OF_SERVICE, BedStatus.OCCUPIED):
        raise NextCareApiError(
            code="BED_NOT_ALLOCATABLE",
            message=f"Bed {bed.bed_code} is unavailable (status '{bed.status}').",
            status_code=409,
        )


def _require_independent_allocation(allocation: BedAllocation) -> None:
    from apps.emergency.models import EmergencyVisit
    from apps.ipd.models import ACTIVE_ADMISSION_STATUSES, Admission
    from apps.maternity.models import NewbornRecord

    if (
        allocation.admission_id
        or Admission.objects.filter(
            active_bed_allocation=allocation, status__in=ACTIVE_ADMISSION_STATUSES
        ).exists()
        or EmergencyVisit.objects.filter(observation_bed_allocation=allocation).exists()
        or NewbornRecord.objects.filter(crib_allocation=allocation).exists()
    ):
        raise NextCareApiError(
            code="CLINICAL_BED_LINKED",
            message="Use the owning clinical workflow to change this allocation.",
            status_code=409,
        )


def reserve_or_allocate_bed(
    request,
    bed_id_raw: str,
    validated_data: dict[str, Any],
    *,
    mode: str,
    raw_idempotency_key: str | None,
) -> tuple[int, dict[str, Any]]:
    """Atomically reserve ('reserved') or allocate ('active') a clean available bed."""
    assert mode in ("reserve", "allocate")
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    bed_uuid = _parse_uuid_or_404(bed_id_raw, "Bed")

    # Pre-authorization before lease acquisition
    preview = (
        Bed.objects.select_related("ward")
        .filter(id=bed_uuid)
        .first()
    )
    ctx = resolve_bed_actor_context(
        request,
        target_department_id=preview.ward.department_id if preview else None,
        audit_resource_type="Bed",
        audit_resource_id=bed_uuid,
    )

    lease = acquire_idempotency_lease(
        scope=f"FR-BED:{mode}:{bed_uuid}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "mode": mode,
                "bed_id": str(bed_uuid),
                "patient_id": str(validated_data["patient_id"]),
                "admission_id": (
                    str(validated_data["admission_id"])
                    if validated_data.get("admission_id")
                    else None
                ),
                "encounter_id": (
                    str(validated_data["encounter_id"])
                    if validated_data.get("encounter_id")
                    else None
                ),
                "admission_recommendation_id": (
                    str(validated_data["admission_recommendation_id"])
                    if validated_data.get("admission_recommendation_id")
                    else None
                ),
                "source_context": validated_data["source_context"],
                "isolation_precaution": bool(validated_data.get("isolation_precaution", False)),
            }
        ),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    try:
        with transaction.atomic():
            _lock_bed_parents(ctx.hospital, [bed_uuid])
            bed = (
                Bed.objects.select_for_update(of=("self",))
                .select_related("ward", "ward__department", "room", "daily_charge_service")
                .filter(id=bed_uuid, hospital=ctx.hospital)
                .first()
            )
            if bed is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Bed was not found.", status_code=404
                )

            if validated_data.get("admission_id") is not None:
                raise NextCareApiError(
                    code="CLINICAL_BED_LINKED",
                    message="Allocate admission beds through the admission workflow.",
                    status_code=409,
                )
            patient = _validate_patient_for_bed_assignment(
                ctx.hospital.id, validated_data["patient_id"]
            )
            enc, adm_rec = _resolve_linked_context(
                ctx.hospital.id,
                patient,
                encounter_id=validated_data.get("encounter_id"),
                admission_recommendation_id=validated_data.get("admission_recommendation_id"),
            )

            now = timezone.now()
            existing_for_pat_qs = BedAllocation.objects.select_for_update(of=("self",)).filter(
                patient=patient,
                allocation_status__in=list(ACTIVE_RESERVATION_OR_ALLOCATION_STATUSES),
            )
            if mode == "allocate":
                existing_for_pat_qs = existing_for_pat_qs.exclude(
                    bed=bed, allocation_status=BedAllocationStatus.RESERVED
                )
            existing_active_for_pat = existing_for_pat_qs.first()
            if existing_active_for_pat is not None:
                raise NextCareApiError(
                    code="PATIENT_ALREADY_ALLOCATED",
                    message=f"Patient already holds bed {existing_active_for_pat.bed.bed_code}. Transfer or release it first.",
                    status_code=409,
                )

            existing_on_bed = (
                BedAllocation.objects.select_for_update(of=("self",))
                .filter(
                    bed=bed,
                    allocation_status__in=list(ACTIVE_RESERVATION_OR_ALLOCATION_STATUSES),
                )
                .first()
            )

            if mode == "reserve":
                _assert_bed_allocatable_clean(bed)
                if bed.status != BedStatus.AVAILABLE or existing_on_bed is not None:
                    raise NextCareApiError(
                        code="BED_ALREADY_RESERVED_OR_OCCUPIED",
                        message=f"Bed {bed.bed_code} is not available for reservation.",
                        status_code=409,
                    )
                alloc_num, _, _ = allocate_sequence_number(
                    "BED_ALLOCATION", default_prefix="BED", default_padding=6
                )
                trf_num, _, _ = allocate_sequence_number(
                    "BED_TRANSFER", default_prefix="TRF", default_padding=6
                )
                alloc = BedAllocation.objects.create(
                    allocation_number=alloc_num,
                    hospital=ctx.hospital,
                    bed=bed,
                    patient=patient,
                    admission_id=validated_data.get("admission_id"),
                    admission_recommendation=adm_rec,
                    encounter=enc,
                    source_context=validated_data["source_context"],
                    allocation_status=BedAllocationStatus.RESERVED,
                    reserved_at=now,
                    expected_discharge_at=validated_data.get("expected_discharge_at"),
                    isolation_precaution=bool(validated_data.get("isolation_precaution", False)),
                    notes=validated_data.get("notes", ""),
                    allocated_by=ctx.user,
                    created_by=ctx.user,
                )
                prev_status = bed.status
                bed.status = BedStatus.RESERVED
                bed.version += 1
                bed.updated_by = ctx.user
                bed.save(update_fields=["status", "version", "updated_by", "updated_at"])
                event_type = BedEventType.RESERVED
                event_action = "reserved"
            else:
                # mode == "allocate": allow fresh AVAILABLE bed, OR confirm existing RESERVED for same patient
                if existing_on_bed is not None:
                    if (
                        existing_on_bed.allocation_status == BedAllocationStatus.RESERVED
                        and existing_on_bed.patient_id == patient.id
                        and bed.is_clean
                    ):
                        _require_independent_allocation(existing_on_bed)
                        alloc = existing_on_bed
                        prev_status = bed.status
                        alloc.allocation_status = BedAllocationStatus.ACTIVE
                        alloc.allocated_at = now
                        alloc.admission_id = validated_data.get("admission_id") or alloc.admission_id
                        alloc.encounter = enc or alloc.encounter
                        alloc.admission_recommendation = adm_rec or alloc.admission_recommendation
                        alloc.isolation_precaution = bool(
                            validated_data.get("isolation_precaution", alloc.isolation_precaution)
                        )
                        if validated_data.get("notes"):
                            alloc.notes = validated_data["notes"]
                        alloc.allocated_by = ctx.user
                        alloc.save()
                    else:
                        raise NextCareApiError(
                            code="BED_ALREADY_ALLOCATED",
                            message=f"Bed {bed.bed_code} already has an active allocation or reservation for another patient.",
                            status_code=409,
                        )
                else:
                    _assert_bed_allocatable_clean(bed)
                    if bed.status != BedStatus.AVAILABLE:
                        raise NextCareApiError(
                            code="BED_NOT_ALLOCATABLE",
                            message=f"Bed {bed.bed_code} is unavailable (status '{bed.status}').",
                            status_code=409,
                        )
                    alloc_num, _, _ = allocate_sequence_number(
                        "BED_ALLOCATION", default_prefix="BED", default_padding=6
                    )
                    alloc = BedAllocation.objects.create(
                        allocation_number=alloc_num,
                        hospital=ctx.hospital,
                        bed=bed,
                        patient=patient,
                        admission_id=validated_data.get("admission_id"),
                        admission_recommendation=adm_rec,
                        encounter=enc,
                        source_context=validated_data["source_context"],
                        allocation_status=BedAllocationStatus.ACTIVE,
                        allocated_at=now,
                        expected_discharge_at=validated_data.get("expected_discharge_at"),
                        isolation_precaution=bool(validated_data.get("isolation_precaution", False)),
                        notes=validated_data.get("notes", ""),
                        allocated_by=ctx.user,
                        created_by=ctx.user,
                    )
                    prev_status = bed.status

                trf_num, _, _ = allocate_sequence_number(
                    "BED_TRANSFER", default_prefix="TRF", default_padding=6
                )
                bed.status = BedStatus.OCCUPIED
                bed.version += 1
                bed.updated_by = ctx.user
                bed.save(update_fields=["status", "version", "updated_by", "updated_at"])
                event_type = BedEventType.ALLOCATED
                event_action = "allocated"

            BedTransferHistory.objects.create(
                transfer_number=trf_num,
                hospital=ctx.hospital,
                patient=patient,
                admission_id=alloc.admission_id,
                to_allocation=alloc,
                to_bed=bed,
                event_type=event_type,
                from_status=prev_status,
                to_status=bed.status,
                reason=validated_data.get("notes", "") or f"Bed {event_action}",
                performed_by=ctx.user,
                occurred_at=now,
            )

            _emit_bed_outbox_allocation_changed(
                event_action=event_action,
                allocation=alloc,
                bed=bed,
                from_bed_id=None,
                actor_user_id=ctx.user.id,
                correlation_id=corr_id,
                occurred_at=now,
            )

            for target_ws in ("ipd", "nursing"):
                _try_notify_bed_event(
                    workspace_slug=target_ws,
                    event_type="bed.allocated",
                    event_key=f"bed-{event_action}-{alloc.id}-v{bed.version}-{target_ws}",
                    title=f"Bed {bed.bed_code} {event_action}",
                    message=f"Bed {bed.bed_code} in {bed.ward.name} is now {bed.status}.",
                    resource_type="bed_allocation",
                    resource_id=alloc.id,
                    department_id=bed.ward.department_id,
                    correlation_id=corr_id,
                    created_by=ctx.user,
                )

            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action=f"bed.{event_action}",
                module_code="FR-BED",
                resource_type="BedAllocation",
                resource_id=alloc.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "allocation_number": alloc.allocation_number,
                    "bed_code": bed.bed_code,
                    "patient_id": str(patient.id),
                    "status": alloc.allocation_status,
                },
            )

            transaction.on_commit(
                lambda b_id=bed.id, b_ver=bed.version, b_st=bed.status, d_id=bed.ward.department_id: (
                    _safe_emit_bed_realtime(
                        workspace_slug="ipd",
                        event_type="bed.status_changed",
                        resource_type="bed",
                        resource_id=b_id,
                        version=b_ver,
                        status_value=b_st,
                        department_id=d_id,
                        correlation_id=corr_id,
                        occurred_at=now,
                    )
                )
            )

            loaded_alloc = BedAllocation.objects.select_related(
                "bed", "bed__ward", "bed__room", "patient", "allocated_by", "released_by"
            ).get(id=alloc.id)
            body = BedAllocationSerializer(loaded_alloc).data
            status_code = 200 if mode == "allocate" and prev_status == BedStatus.RESERVED else 201
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=status_code,
                response_body=body,
            )
            return status_code, body
    except IntegrityError as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code="BED_CONCURRENCY_CONFLICT",
        )
        raise NextCareApiError(
            code="BED_CONCURRENCY_CONFLICT",
            message="Concurrent bed allocation detected; the bed or patient already has an active allocation.",
            status_code=409,
        ) from exc
    except Exception as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(getattr(exc, "code", None) or exc.__class__.__name__),
        )
        raise


def cancel_bed_reservation(
    request,
    bed_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> tuple[int, dict[str, Any]]:
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    bed_uuid = _parse_uuid_or_404(bed_id_raw, "Bed")
    preview = Bed.objects.select_related("ward").filter(id=bed_uuid).first()
    ctx = resolve_bed_actor_context(
        request,
        target_department_id=preview.ward.department_id if preview else None,
        audit_resource_type="Bed",
        audit_resource_id=bed_uuid,
    )
    reason = validated_data["reason"].strip()

    lease = acquire_idempotency_lease(
        scope=f"FR-BED:cancel_reservation:{bed_uuid}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256({"bed_id": str(bed_uuid), "reason": reason}),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    try:
        with transaction.atomic():
            bed = (
                Bed.objects.select_for_update(of=("self",))
                .select_related("ward", "ward__department", "room", "daily_charge_service")
                .filter(id=bed_uuid, hospital=ctx.hospital)
                .first()
            )
            if bed is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Bed was not found.", status_code=404
                )
            alloc = (
                BedAllocation.objects.select_for_update(of=("self",))
                .filter(bed=bed, allocation_status=BedAllocationStatus.RESERVED)
                .first()
            )
            if alloc is None or bed.status != BedStatus.RESERVED:
                raise NextCareApiError(
                    code="NO_ACTIVE_RESERVATION",
                    message="Bed does not have an active reservation to cancel.",
                    status_code=409,
                )

            now = timezone.now()
            _require_independent_allocation(alloc)
            alloc.allocation_status = BedAllocationStatus.CANCELLED
            alloc.cancel_reason = reason
            alloc.released_by = ctx.user
            alloc.released_at = now
            alloc.save()

            prev_status = bed.status
            bed.status = BedStatus.AVAILABLE
            bed.is_clean = True
            bed.version += 1
            bed.updated_by = ctx.user
            bed.save(update_fields=["status", "is_clean", "version", "updated_by", "updated_at"])

            trf_num, _, _ = allocate_sequence_number(
                "BED_TRANSFER", default_prefix="TRF", default_padding=6
            )
            BedTransferHistory.objects.create(
                transfer_number=trf_num,
                hospital=ctx.hospital,
                patient=alloc.patient,
                admission_id=alloc.admission_id,
                from_allocation=alloc,
                from_bed=bed,
                event_type=BedEventType.RESERVATION_CANCELLED,
                from_status=prev_status,
                to_status=bed.status,
                reason=reason,
                performed_by=ctx.user,
                occurred_at=now,
            )

            _emit_bed_outbox_allocation_changed(
                event_action="reservation_cancelled",
                allocation=alloc,
                bed=bed,
                from_bed_id=bed.id,
                actor_user_id=ctx.user.id,
                correlation_id=corr_id,
                occurred_at=now,
            )
            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="bed.reservation_cancelled",
                module_code="FR-BED",
                resource_type="BedAllocation",
                resource_id=alloc.id,
                outcome=AuditOutcome.SUCCESS,
                reason=reason,
                after_snapshot={"bed_code": bed.bed_code, "status": bed.status},
            )
            loaded_bed = _bed_prefetched_qs(ctx.hospital.id).get(id=bed.id)
            body = BedSerializer(loaded_bed).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=body,
            )
            return 200, body
    except Exception as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(getattr(exc, "code", None) or exc.__class__.__name__),
        )
        raise


def transfer_bed(
    request,
    from_bed_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> tuple[int, dict[str, Any]]:
    """Atomically transfer an active patient allocation from one bed to another clean available bed."""
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    from_uuid = _parse_uuid_or_404(from_bed_id_raw, "Source Bed")
    to_uuid = validated_data["to_bed_id"]
    if from_uuid == to_uuid:
        raise ValidationError({"to_bed_id": ["Destination bed must be different from source bed."]})

    preview_from = Bed.objects.select_related("ward").filter(id=from_uuid).first()
    ctx = resolve_bed_actor_context(
        request,
        target_department_id=preview_from.ward.department_id if preview_from else None,
        audit_resource_type="Bed",
        audit_resource_id=from_uuid,
    )

    reason = validated_data["reason"].strip()
    lease = acquire_idempotency_lease(
        scope=f"FR-BED:transfer:{from_uuid}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "from_bed_id": str(from_uuid),
                "to_bed_id": str(to_uuid),
                "reason": reason,
            }
        ),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    try:
        with transaction.atomic():
            # Deterministic UUID-ordered lock prevents AB/BA deadlocks on concurrent bidirectional transfers
            lock_ids = sorted([from_uuid, to_uuid])
            _lock_bed_parents(ctx.hospital, lock_ids)
            locked = {
                b.id: b
                for b in Bed.objects.select_for_update(of=("self",))
                .select_related("ward", "ward__department", "room", "daily_charge_service")
                .filter(id__in=lock_ids, hospital=ctx.hospital)
                .order_by("id")
            }
            from_bed = locked.get(from_uuid)
            to_bed = locked.get(to_uuid)
            if from_bed is None or to_bed is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Source or destination bed was not found in this hospital.",
                    status_code=404,
                )

            if (
                not ctx.is_hospital_scoped
                and ctx.department_id is not None
                and (
                    from_bed.ward.department_id != ctx.department_id
                    or to_bed.ward.department_id != ctx.department_id
                )
            ):
                raise PermissionDenied("Department-scoped role cannot transfer beds across departments.")

            active_from = (
                BedAllocation.objects.select_for_update(of=("self",))
                .select_related("patient", "encounter", "admission_recommendation")
                .filter(bed=from_bed, allocation_status=BedAllocationStatus.ACTIVE)
                .first()
            )
            if active_from is None or from_bed.status != BedStatus.OCCUPIED:
                raise NextCareApiError(
                    code="SOURCE_BED_NOT_OCCUPIED",
                    message=f"Bed {from_bed.bed_code} has no active patient allocation to transfer.",
                    status_code=409,
                )

            _assert_bed_allocatable_clean(to_bed)
            existing_to = (
                BedAllocation.objects.select_for_update(of=("self",))
                .filter(
                    bed=to_bed,
                    allocation_status__in=list(ACTIVE_RESERVATION_OR_ALLOCATION_STATUSES),
                )
                .first()
            )
            if to_bed.status != BedStatus.AVAILABLE or existing_to is not None:
                raise NextCareApiError(
                    code="TARGET_BED_NOT_AVAILABLE",
                    message=f"Destination bed {to_bed.bed_code} is unavailable (status '{to_bed.status}').",
                    status_code=409,
                )

            now = timezone.now()
            _require_independent_allocation(active_from)
            active_from.allocation_status = BedAllocationStatus.TRANSFERRED_OUT
            active_from.released_at = now
            active_from.release_reason = f"Transferred to {to_bed.bed_code}: {reason}"
            active_from.released_by = ctx.user
            active_from.save()

            # Old bed MUST enter cleaning_required (is_clean=False) before reuse
            from_bed.status = BedStatus.CLEANING_REQUIRED
            from_bed.is_clean = False
            from_bed.status_reason = f"Cleaning required after transfer of {active_from.patient.uhid}"
            from_bed.version += 1
            from_bed.updated_by = ctx.user
            from_bed.save(
                update_fields=["status", "is_clean", "status_reason", "version", "updated_by", "updated_at"]
            )

            alloc_num, _, _ = allocate_sequence_number(
                "BED_ALLOCATION", default_prefix="BED", default_padding=6
            )
            trf_num, _, _ = allocate_sequence_number(
                "BED_TRANSFER", default_prefix="TRF", default_padding=6
            )

            iso_prec = (
                validated_data["isolation_precaution"]
                if validated_data.get("isolation_precaution") is not None
                else active_from.isolation_precaution
            )
            new_alloc = BedAllocation.objects.create(
                allocation_number=alloc_num,
                hospital=ctx.hospital,
                bed=to_bed,
                patient=active_from.patient,
                admission_id=active_from.admission_id,
                admission_recommendation=active_from.admission_recommendation,
                encounter=active_from.encounter,
                source_context=AllocationSourceContext.DIRECT_TRANSFER,
                allocation_status=BedAllocationStatus.ACTIVE,
                allocated_at=now,
                expected_discharge_at=active_from.expected_discharge_at,
                isolation_precaution=bool(iso_prec),
                notes=validated_data.get("notes") or active_from.notes,
                allocated_by=ctx.user,
                created_by=ctx.user,
            )

            to_bed.status = BedStatus.OCCUPIED
            to_bed.is_clean = True
            to_bed.status_reason = ""
            to_bed.version += 1
            to_bed.updated_by = ctx.user
            to_bed.save(
                update_fields=["status", "is_clean", "status_reason", "version", "updated_by", "updated_at"]
            )

            BedTransferHistory.objects.create(
                transfer_number=trf_num,
                hospital=ctx.hospital,
                patient=active_from.patient,
                admission_id=active_from.admission_id,
                from_allocation=active_from,
                to_allocation=new_alloc,
                from_bed=from_bed,
                to_bed=to_bed,
                event_type=BedEventType.TRANSFERRED,
                from_status=BedStatus.OCCUPIED,
                to_status=BedStatus.OCCUPIED,
                reason=reason,
                performed_by=ctx.user,
                occurred_at=now,
            )

            _emit_bed_outbox_allocation_changed(
                event_action="transferred",
                allocation=new_alloc,
                bed=to_bed,
                from_bed_id=from_bed.id,
                actor_user_id=ctx.user.id,
                correlation_id=corr_id,
                occurred_at=now,
            )
            _emit_bed_outbox_cleaning_requested(
                bed=from_bed,
                trigger_reason="transfer",
                reason_notes=f"Transferred out: {reason}",
                actor_user_id=ctx.user.id,
                correlation_id=corr_id,
                occurred_at=now,
            )

            for target_ws in ("ipd", "nursing"):
                _try_notify_bed_event(
                    workspace_slug=target_ws,
                    event_type="bed.cleaning_requested",
                    event_key=f"bed-trf-clean-{from_bed.id}-v{from_bed.version}-{target_ws}",
                    title=f"Cleaning required for {from_bed.bed_code}",
                    message=f"Patient transferred from {from_bed.bed_code} to {to_bed.bed_code}; cleaning required before reuse.",
                    resource_type="bed",
                    resource_id=from_bed.id,
                    department_id=from_bed.ward.department_id,
                    correlation_id=corr_id,
                    created_by=ctx.user,
                )

            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="bed.transferred",
                module_code="FR-BED",
                resource_type="BedAllocation",
                resource_id=new_alloc.id,
                outcome=AuditOutcome.SUCCESS,
                reason=reason,
                after_snapshot={
                    "from_bed_code": from_bed.bed_code,
                    "to_bed_code": to_bed.bed_code,
                    "patient_id": str(active_from.patient_id),
                    "transfer_number": trf_num,
                },
            )

            loaded_alloc = BedAllocation.objects.select_related(
                "bed", "bed__ward", "bed__room", "patient", "allocated_by", "released_by"
            ).get(id=new_alloc.id)
            body = BedAllocationSerializer(loaded_alloc).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=body,
            )
            return 200, body
    except IntegrityError as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code="BED_TRANSFER_CONFLICT",
        )
        raise NextCareApiError(
            code="BED_TRANSFER_CONFLICT",
            message="Concurrent bed transfer or destination bed contention occurred.",
            status_code=409,
        ) from exc
    except Exception as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(getattr(exc, "code", None) or exc.__class__.__name__),
        )
        raise


def release_bed(
    request,
    bed_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> tuple[int, dict[str, Any]]:
    """Release an occupied bed (discharge/release) and automatically mark it cleaning_required (unclean)."""
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    bed_uuid = _parse_uuid_or_404(bed_id_raw, "Bed")
    preview = Bed.objects.select_related("ward").filter(id=bed_uuid).first()
    ctx = resolve_bed_actor_context(
        request,
        target_department_id=preview.ward.department_id if preview else None,
        audit_resource_type="Bed",
        audit_resource_id=bed_uuid,
    )
    reason = validated_data["reason"].strip()

    lease = acquire_idempotency_lease(
        scope=f"FR-BED:release:{bed_uuid}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256({"bed_id": str(bed_uuid), "reason": reason}),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    try:
        with transaction.atomic():
            bed = (
                Bed.objects.select_for_update(of=("self",))
                .select_related("ward", "ward__department", "room", "daily_charge_service")
                .filter(id=bed_uuid, hospital=ctx.hospital)
                .first()
            )
            if bed is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Bed was not found.", status_code=404
                )
            active_alloc = (
                BedAllocation.objects.select_for_update(of=("self",))
                .select_related("patient")
                .filter(bed=bed, allocation_status=BedAllocationStatus.ACTIVE)
                .first()
            )
            if active_alloc is None or bed.status != BedStatus.OCCUPIED:
                raise NextCareApiError(
                    code="BED_NOT_OCCUPIED",
                    message=f"Bed {bed.bed_code} does not have an active occupied allocation to release.",
                    status_code=409,
                )

            now = timezone.now()
            _require_independent_allocation(active_alloc)
            active_alloc.allocation_status = BedAllocationStatus.RELEASED
            active_alloc.released_at = now
            active_alloc.release_reason = reason
            active_alloc.released_by = ctx.user
            active_alloc.save()

            prev_status = bed.status
            bed.status = BedStatus.CLEANING_REQUIRED
            bed.is_clean = False
            bed.status_reason = reason
            bed.version += 1
            bed.updated_by = ctx.user
            bed.save(
                update_fields=["status", "is_clean", "status_reason", "version", "updated_by", "updated_at"]
            )

            trf_num, _, _ = allocate_sequence_number(
                "BED_TRANSFER", default_prefix="TRF", default_padding=6
            )
            BedTransferHistory.objects.create(
                transfer_number=trf_num,
                hospital=ctx.hospital,
                patient=active_alloc.patient,
                admission_id=active_alloc.admission_id,
                from_allocation=active_alloc,
                from_bed=bed,
                event_type=BedEventType.RELEASED,
                from_status=prev_status,
                to_status=bed.status,
                reason=reason,
                performed_by=ctx.user,
                occurred_at=now,
            )

            _emit_bed_outbox_allocation_changed(
                event_action="released",
                allocation=active_alloc,
                bed=bed,
                from_bed_id=bed.id,
                actor_user_id=ctx.user.id,
                correlation_id=corr_id,
                occurred_at=now,
            )
            _emit_bed_outbox_cleaning_requested(
                bed=bed,
                trigger_reason="release",
                reason_notes=reason,
                actor_user_id=ctx.user.id,
                correlation_id=corr_id,
                occurred_at=now,
            )
            for target_ws in ("ipd", "nursing"):
                _try_notify_bed_event(
                    workspace_slug=target_ws,
                    event_type="bed.released",
                    event_key=f"bed-rel-{active_alloc.id}-v{bed.version}-{target_ws}",
                    title=f"Bed {bed.bed_code} released",
                    message=f"Bed {bed.bed_code} has been released.",
                    resource_type="bed",
                    resource_id=bed.id,
                    department_id=bed.ward.department_id,
                    correlation_id=corr_id,
                    created_by=ctx.user,
                )
                _try_notify_bed_event(
                    workspace_slug=target_ws,
                    event_type="bed.cleaning_requested",
                    event_key=f"bed-rel-clean-{active_alloc.id}-v{bed.version}-{target_ws}",
                    title=f"Cleaning required for {bed.bed_code}",
                    message=f"Bed {bed.bed_code} was released and marked cleaning_required.",
                    resource_type="bed",
                    resource_id=bed.id,
                    department_id=bed.ward.department_id,
                    correlation_id=corr_id,
                    created_by=ctx.user,
                )

            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="bed.released",
                module_code="FR-BED",
                resource_type="BedAllocation",
                resource_id=active_alloc.id,
                outcome=AuditOutcome.SUCCESS,
                reason=reason,
                after_snapshot={
                    "bed_code": bed.bed_code,
                    "new_bed_status": bed.status,
                    "is_clean": bed.is_clean,
                },
            )
            loaded_bed = _bed_prefetched_qs(ctx.hospital.id).get(id=bed.id)
            body = BedSerializer(loaded_bed).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=body,
            )
            return 200, body
    except Exception as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(getattr(exc, "code", None) or exc.__class__.__name__),
        )
        raise


def transition_bed_status(
    request,
    bed_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> tuple[int, dict[str, Any]]:
    """Apply controlled cleaning, isolation, or maintenance status transitions cleanly."""
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    bed_uuid = _parse_uuid_or_404(bed_id_raw, "Bed")
    preview = Bed.objects.select_related("ward").filter(id=bed_uuid).first()
    ctx = resolve_bed_actor_context(
        request,
        target_department_id=preview.ward.department_id if preview else None,
        audit_resource_type="Bed",
        audit_resource_id=bed_uuid,
    )
    action = validated_data["action"]
    reason = (validated_data.get("reason") or "").strip()
    expected_version = validated_data.get("expected_version")

    lease = acquire_idempotency_lease(
        scope=f"FR-BED:status:{bed_uuid}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "bed_id": str(bed_uuid),
                "action": action,
                "reason": reason,
                "expected_version": expected_version,
            }
        ),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    try:
        with transaction.atomic():
            bed = (
                Bed.objects.select_for_update(of=("self",))
                .select_related("ward", "ward__department", "room", "daily_charge_service")
                .filter(id=bed_uuid, hospital=ctx.hospital)
                .first()
            )
            if bed is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Bed was not found.", status_code=404
                )
            if expected_version is not None and bed.version != expected_version:
                raise NextCareApiError(
                    code="VERSION_CONFLICT",
                    message="Bed state changed concurrently; refresh before retrying.",
                    status_code=409,
                )
            if bed.status in (BedStatus.OCCUPIED, BedStatus.RESERVED):
                raise NextCareApiError(
                    code="BED_ACTIVE_OCCUPANCY",
                    message=f"Bed {bed.bed_code} is {bed.status}; release or cancel reservation before changing operational state.",
                    status_code=409,
                )

            now = timezone.now()
            prev_status = bed.status
            emit_cleaning_req = False
            clean_trigger = "manual"

            if action == "request_cleaning":
                if bed.status != BedStatus.AVAILABLE:
                    raise NextCareApiError(
                        code="INVALID_BED_TRANSITION",
                        message="Cleaning can be requested manually only from available state.",
                        status_code=409,
                    )
                bed.status = BedStatus.CLEANING_REQUIRED
                bed.is_clean = False
                bed.status_reason = reason or "Manual cleaning requested"
                hist_event = BedEventType.CLEANING_REQUESTED
                emit_cleaning_req = True
            elif action == "start_cleaning":
                if bed.status != BedStatus.CLEANING_REQUIRED:
                    raise NextCareApiError(
                        code="INVALID_BED_TRANSITION",
                        message="Bed must be in cleaning_required state to start cleaning.",
                        status_code=409,
                    )
                bed.status = BedStatus.CLEANING_IN_PROGRESS
                bed.is_clean = False
                bed.status_reason = reason or "Sanitization in progress"
                hist_event = BedEventType.CLEANING_STARTED
            elif action == "complete_cleaning":
                if bed.status not in (
                    BedStatus.CLEANING_REQUIRED,
                    BedStatus.CLEANING_IN_PROGRESS,
                ):
                    raise NextCareApiError(
                        code="INVALID_BED_TRANSITION",
                        message="Only beds in cleaning_required or cleaning_in_progress can complete cleaning.",
                        status_code=409,
                    )
                bed.status = BedStatus.AVAILABLE
                bed.is_clean = True
                bed.last_cleaned_at = now
                bed.last_cleaned_by = ctx.user
                bed.status_reason = ""
                hist_event = BedEventType.CLEANING_COMPLETED
            elif action == "set_isolation":
                if not reason:
                    raise ValidationError({"reason": ["Isolation reason is required."]})
                bed.status = BedStatus.ISOLATION_BLOCKED
                bed.is_clean = False
                bed.status_reason = reason
                hist_event = BedEventType.ISOLATION_SET
            elif action == "clear_isolation":
                if bed.status != BedStatus.ISOLATION_BLOCKED:
                    raise NextCareApiError(
                        code="INVALID_BED_TRANSITION",
                        message="Bed is not currently in isolation_blocked state.",
                        status_code=409,
                    )
                # Infection control invariant: clearing isolation ALWAYS requires cleaning before routine allocation
                bed.status = BedStatus.CLEANING_REQUIRED
                bed.is_clean = False
                bed.status_reason = reason or "Terminal cleaning required after isolation hold clearance"
                hist_event = BedEventType.ISOLATION_CLEARED
                emit_cleaning_req = True
                clean_trigger = "isolation_clearance"
            elif action == "set_maintenance":
                if not reason:
                    raise ValidationError({"reason": ["Maintenance reason is required."]})
                bed.status = BedStatus.OUT_OF_SERVICE
                bed.status_reason = reason
                hist_event = BedEventType.MAINTENANCE_SET
            elif action == "clear_maintenance":
                if bed.status != BedStatus.OUT_OF_SERVICE:
                    raise NextCareApiError(
                        code="INVALID_BED_TRANSITION",
                        message="Bed is not currently out_of_service.",
                        status_code=409,
                    )
                # Preserve cleanliness flag across maintenance
                bed.status = BedStatus.AVAILABLE if bed.is_clean else BedStatus.CLEANING_REQUIRED
                bed.status_reason = "" if bed.is_clean else "Cleaning required after maintenance"
                hist_event = BedEventType.MAINTENANCE_CLEARED
            else:
                raise ValidationError({"action": ["Unsupported bed status transition."]})

            bed.version += 1
            bed.updated_by = ctx.user
            bed.save()

            trf_num, _, _ = allocate_sequence_number(
                "BED_TRANSFER", default_prefix="TRF", default_padding=6
            )
            BedTransferHistory.objects.create(
                transfer_number=trf_num,
                hospital=ctx.hospital,
                event_type=hist_event,
                from_bed=bed,
                to_bed=bed,
                from_status=prev_status,
                to_status=bed.status,
                reason=reason or hist_event,
                performed_by=ctx.user,
                occurred_at=now,
            )

            if emit_cleaning_req:
                _emit_bed_outbox_cleaning_requested(
                    bed=bed,
                    trigger_reason=clean_trigger,
                    reason_notes=bed.status_reason,
                    actor_user_id=ctx.user.id,
                    correlation_id=corr_id,
                    occurred_at=now,
                )
                for target_ws in ("ipd", "nursing"):
                    _try_notify_bed_event(
                        workspace_slug=target_ws,
                        event_type="bed.cleaning_requested",
                        event_key=f"bed-stat-clean-{bed.id}-v{bed.version}-{target_ws}",
                        title=f"Cleaning required for {bed.bed_code}",
                        message=f"Bed {bed.bed_code} requires cleaning before reuse.",
                        resource_type="bed",
                        resource_id=bed.id,
                        department_id=bed.ward.department_id,
                        correlation_id=corr_id,
                        created_by=ctx.user,
                    )

            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action=f"bed.{hist_event}",
                module_code="FR-BED",
                resource_type="Bed",
                resource_id=bed.id,
                outcome=AuditOutcome.SUCCESS,
                reason=reason,
                before_snapshot={"status": prev_status},
                after_snapshot={"status": bed.status, "is_clean": bed.is_clean},
            )

            loaded_bed = _bed_prefetched_qs(ctx.hospital.id).get(id=bed.id)
            body = BedSerializer(loaded_bed).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=body,
            )
            return 200, body
    except Exception as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(getattr(exc, "code", None) or exc.__class__.__name__),
        )
        raise


def list_bed_history(
    request,
    *,
    bed_id_raw: str | None = None,
    patient_id_raw: str | None = None,
):
    ctx = resolve_bed_actor_context(request, audit_resource_type="BedTransferHistory")
    qs = BedTransferHistory.objects.filter(hospital=ctx.hospital).select_related(
        "patient", "from_bed", "to_bed", "performed_by"
    )
    if not ctx.is_hospital_scoped and ctx.department_id is not None:
        qs = qs.filter(
            Q(from_bed__ward__department_id=ctx.department_id)
            | Q(to_bed__ward__department_id=ctx.department_id)
        )
    if bed_id_raw:
        bed_uuid = _parse_uuid_or_404(bed_id_raw, "Bed")
        qs = qs.filter(Q(from_bed_id=bed_uuid) | Q(to_bed_id=bed_uuid))
    if patient_id_raw:
        qs = qs.filter(patient_id=_parse_uuid_or_404(patient_id_raw, "Patient"))
    return qs.order_by("-occurred_at", "-id")


def list_pending_admission_handoffs(request) -> list[dict[str, Any]]:
    """Return active OPD admission recommendations awaiting bed reservation/allocation."""
    ctx = resolve_bed_actor_context(request, audit_resource_type="Bed")
    qs = (
        OpdAdmissionRecommendation.objects.select_related(
            "patient",
            "encounter",
            "recommended_department",
            "recommended_by_doctor",
            "recommended_by_doctor__user",
        )
        .filter(
            patient__hospital_id=ctx.hospital.id,
            status=AdmissionRecommendationStatus.RECOMMENDED,
        )
        .exclude(
            bed_allocations__allocation_status__in=list(ACTIVE_RESERVATION_OR_ALLOCATION_STATUSES)
        )
    )
    if not ctx.is_hospital_scoped and ctx.department_id is not None:
        qs = qs.filter(recommended_department_id=ctx.department_id)
    return [
        {
            "id": str(rec.id),
            "recommendation_number": rec.recommendation_number,
            "encounter_id": str(rec.encounter_id),
            "encounter_number": rec.encounter.encounter_number,
            "patient_id": str(rec.patient_id),
            "patient_uhid": rec.patient.uhid,
            "patient_name": rec.patient.full_name,
            "recommended_department_id": str(rec.recommended_department_id),
            "recommended_department_name": rec.recommended_department.name,
            "admission_type": rec.admission_type,
            "preferred_ward_type": rec.preferred_ward_type,
            "provisional_diagnosis": rec.provisional_diagnosis,
            "isolation_required": rec.isolation_required,
            "recommended_by_doctor_name": rec.recommended_by_doctor.display_name,
            "created_at": rec.created_at.isoformat(),
        }
        for rec in qs.order_by("-created_at")[:50]
    ]
