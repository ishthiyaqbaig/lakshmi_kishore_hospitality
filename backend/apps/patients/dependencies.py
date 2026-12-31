import uuid
from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module
from typing import Any, Protocol

# pyrefly: ignore[missing-import]
from django.db import transaction
# pyrefly: ignore[missing-import]
from django.db.models import Q
# pyrefly: ignore[missing-import]
from django.utils import timezone

from apps.administration.models import HospitalProfile, SystemConfiguration
from apps.administration.services import allocate_uhid
from apps.audit.models import AuditEvent, AuditOutcome
from apps.common.audit import client_ip_from_request
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    acquire_idempotency_lease,
    complete_idempotency_lease,
    release_failed_idempotency_lease,
    validate_idempotency_key,
)
from apps.iam.models import User
from apps.integration.models import IntegrationOutbox


class IdempotencyConflictError(NextCareApiError):
    """Raised on 409 idempotency payload conflict, lease loss, or active in-progress lease."""

    def __init__(self, code: str, message: str, *, retryable: bool = False):
        super().__init__(
            code=code,
            message=message,
            status_code=409,
            retryable=retryable,
            headers={"Retry-After": "1"} if retryable else None,
        )


@dataclass(frozen=True)
class IdempotencyClaim:
    record_id: str | None
    lease_token: str | None
    replayed: bool
    response_status: int | None = None
    response_body: dict[str, Any] | None = None


class UhidAllocator(Protocol):
    def allocate_uhid(self, *, hospital: HospitalProfile) -> str: ...


class IdempotencyCoordinator(Protocol):
    def acquire_or_replay(
        self,
        *,
        scope: str,
        actor_user_id,
        idempotency_key: str,
        request_sha256: str,
    ) -> IdempotencyClaim: ...

    def complete_in_tx(
        self,
        *,
        claim: IdempotencyClaim,
        response_status: int,
        response_body: dict[str, Any],
    ) -> None: ...

    def release_on_failure(self, *, claim: IdempotencyClaim) -> None: ...


def validate_idempotency_key_header(raw_header: str | None) -> str:
    """Validate mandatory Idempotency-Key header via shared `apps.common.idempotency`."""
    return validate_idempotency_key(raw_header)


def _resolve_optional_attr(module_path: str, attr_name: str):
    try:
        mod = import_module(module_path)
    except ModuleNotFoundError:
        return None
    return getattr(mod, attr_name, None)


def shared_dependency_status() -> dict[str, bool]:
    """Report availability of Developer A P01-A-CP01 shared runtime interfaces."""
    return {
        "administration_allocate_uhid": callable(
            _resolve_optional_attr("apps.administration.services", "allocate_uhid")
        ),
        "common_request_idempotency": callable(
            _resolve_optional_attr("apps.common.idempotency", "acquire_idempotency_lease")
        )
        and callable(
            _resolve_optional_attr("apps.common.idempotency", "complete_idempotency_lease")
        ),
        "iam_portal_permission": _resolve_optional_attr(
            "apps.iam.permissions", "PortalPermission"
        )
        is not None,
    }


class SharedAdminUhidAllocator:
    """Consumes Developer A's shared FR-ADM `allocate_uhid()` sequence service."""

    def allocate_uhid(self, *, hospital: HospitalProfile) -> str:
        return allocate_uhid()


class SharedRequestIdempotencyCoordinator:
    """Consumes Developer A's shared `common.RequestIdempotency` two-phase lease service."""

    uses_shared_idempotency = True

    def acquire_or_replay(
        self,
        *,
        scope: str,
        actor_user_id,
        idempotency_key: str,
        request_sha256: str,
        actor_user=None,
        pre_replay_check: Callable[[], None] | None = None,
    ) -> IdempotencyClaim:
        resolved_actor = actor_user or User.objects.get(id=actor_user_id)
        lease = acquire_idempotency_lease(
            scope=scope,
            actor_user=resolved_actor,
            idempotency_key=idempotency_key,
            request_sha256=request_sha256,
            pre_replay_check=pre_replay_check,
        )
        return IdempotencyClaim(
            record_id=str(lease.lease_id),
            lease_token=str(lease.lease_token),
            replayed=(lease.outcome == "replay"),
            response_status=lease.cached_status,
            response_body=lease.cached_body,
        )

    def complete_in_tx(
        self,
        *,
        claim: IdempotencyClaim,
        response_status: int,
        response_body: dict[str, Any],
    ) -> None:
        if not claim.record_id or not claim.lease_token:
            raise ValueError("Cannot complete idempotency lease without record_id and lease_token.")
        complete_idempotency_lease(
            lease_id=uuid.UUID(str(claim.record_id)),
            lease_token=uuid.UUID(str(claim.lease_token)),
            response_status=response_status,
            response_body=response_body,
        )

    def release_on_failure(
        self,
        *,
        claim: IdempotencyClaim,
        error_code: str = "EXECUTION_FAILED",
    ) -> None:
        if claim.replayed or not claim.record_id or not claim.lease_token:
            return
        release_failed_idempotency_lease(
            lease_id=uuid.UUID(str(claim.record_id)),
            lease_token=uuid.UUID(str(claim.lease_token)),
            error_code=error_code,
        )


def record_patient_audit(
    request,
    *,
    actor_user=None,
    actor_role_code: str = "",
    action: str,
    resource_type: str,
    resource_id=None,
    patient_id=None,
    outcome: str = AuditOutcome.SUCCESS,
    reason: str = "",
    before_snapshot=None,
    after_snapshot=None,
    correlation_id=None,
) -> AuditEvent:
    """Append an immutable FR-PAT audit event using shared `audit.AuditEvent`."""
    from apps.common.audit import audit_scope
    hospital_id, department_id = audit_scope(request, actor_user)
    request_id = getattr(request, "request_id", None) if request is not None else None
    return AuditEvent.objects.create(
        hospital_id=hospital_id, department_id=department_id,
        actor_user=actor_user,
        actor_role_code=actor_role_code,
        action=action,
        module_code="FR-PAT",
        resource_type=resource_type,
        resource_id=resource_id,
        patient_id=patient_id,
        outcome=outcome,
        reason=reason,
        ip_address=client_ip_from_request(request),
        user_agent=(request.META.get("HTTP_USER_AGENT", "")[:500] if request else ""),
        request_id=request_id,
        correlation_id=correlation_id or request_id,
        before_snapshot=before_snapshot,
        after_snapshot=after_snapshot,
    )


def maybe_enqueue_registration_fee_outbox(
    *,
    patient,
    actor_user_id,
    correlation_id,
    occurred_at,
) -> IntegrationOutbox | None:
    """Emit optional INT-01 `billing.charge_requested.v1` inside caller tx ONLY if enabled."""
    now = timezone.now()
    cfg = (
        SystemConfiguration.objects.filter(
            config_key="billing.registration_fee_enabled",
            is_active=True,
            effective_from__lte=now,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=now))
        .order_by("-effective_from")
        .first()
    )
    if cfg is None or not isinstance(cfg.config_value, dict):
        return None
    if not bool(cfg.config_value.get("enabled", False)):
        return None

    service_code = str(cfg.config_value.get("service_code") or "REG-OPD-CARD").strip()[:60]
    event_id = uuid.uuid4()
    corr_uuid = correlation_id or uuid.uuid4()
    payload = {
        "event_id": str(event_id),
        "source_module": "FR-PAT",
        "source_record_id": str(patient.id),
        "charge_key": "reg-card",
        "patient_id": str(patient.id),
        "encounter_id": None,
        "admission_id": None,
        "service_code": service_code,
        "description": "Patient registration card fee",
        "quantity": "1.000",
        "unit_price": None,
        "discount_amount": "0.00",
        "tax_code": None,
        "performed_at": occurred_at.isoformat(),
        "ordered_by_user_id": str(actor_user_id),
        "approved_by_user_id": None,
        "idempotency_key": f"pat-reg-{patient.id}",
        "correlation_id": str(corr_uuid),
    }
    outbox = IntegrationOutbox.objects.create(
        event_id=event_id,
        event_type="billing.charge_requested.v1",
        schema_version=1,
        aggregate_type="Patient",
        aggregate_id=patient.id,
        payload=payload,
        occurred_at=occurred_at,
        available_at=occurred_at,
        correlation_id=corr_uuid,
    )

    dispatcher = _resolve_optional_attr("apps.integration.services", "schedule_outbox_dispatch")
    if dispatcher is not None:
        transaction.on_commit(lambda outbox_id=outbox.id: dispatcher(outbox_id))
    return outbox
