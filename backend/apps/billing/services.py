import hashlib
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from django.apps import apps as django_apps
from django.db import IntegrityError, OperationalError, connection, transaction
from django.db.models import Exists, Max, OuterRef, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from redis.exceptions import RedisError

from apps.administration.models import Department, HospitalProfile
from apps.administration.services import (
    allocate_sequence_number,
    resolve_active_tariff,
)
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.realtime import emit_workspace_event
from apps.iam.models import PermissionAction
from apps.integration.models import InboxStatus, IntegrationInbox, IntegrationOutbox
from apps.patients.models import Patient

from .models import (
    BillingAdjustmentNote,
    BillingAdjustmentNoteStatus,
    BillingAdjustmentNoteType,
    BillingChargeRequest,
    BillingChargeStatus,
    BillingPackage,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    InvoiceType,
    OutpatientPayerSelection,
)

logger = logging.getLogger("nextcare.billing")


@transaction.atomic
def configure_outpatient_payer_selection(*, hospital_id, encounter_id, actor_user, self_pay=False, insurance_policy_id=None):
    """Persist an explicit outpatient payer choice against canonical encounter/policy masters."""
    from apps.insurance.models import PatientInsurancePolicy, PolicyStatus
    from apps.opd.models import Encounter

    encounter = Encounter.objects.select_for_update().select_related("patient", "department").filter(id=encounter_id, department__hospital_id=hospital_id).first()
    if encounter is None:
        raise NextCareApiError(code="ENCOUNTER_NOT_FOUND", message="Encounter was not found.", status_code=404)
    if bool(self_pay) == bool(insurance_policy_id):
        raise NextCareApiError(code="PAYER_SELECTION_INVALID", message="Choose exactly one explicit self-pay selection or active insurance policy.", status_code=400)
    policy = None
    if insurance_policy_id:
        policy = PatientInsurancePolicy.objects.select_for_update().select_related("insurer").filter(
            id=insurance_policy_id, patient_id=encounter.patient_id,
            hospital_id=encounter.department.hospital_id, status=PolicyStatus.ACTIVE,
            valid_from__lte=timezone.localdate(), valid_to__gte=timezone.localdate(),
            insurer__is_active=True,
        ).first()
        if policy is None:
            raise NextCareApiError(code="PAYER_POLICY_UNAVAILABLE", message="An active, in-date policy for this patient and hospital is required.", status_code=422)
        category = policy.insurer.payer_category.strip().upper()
    else:
        category = "SELF_PAY"
    selection, _ = OutpatientPayerSelection.objects.update_or_create(
        encounter=encounter,
        defaults={"patient_id": encounter.patient_id, "hospital_id": encounter.department.hospital_id,
            "payer_category": category, "insurance_policy": policy, "selected_by": actor_user},
    )
    record_audit_event(
        actor_user=actor_user, action="billing.outpatient_payer.selected", module_code="FR-BIL",
        resource_type="OutpatientPayerSelection", resource_id=selection.id,
        after_snapshot={"encounter_id": str(encounter.id), "payer_category": category,
            "insurance_policy_id": str(policy.id) if policy else None},
    )
    return selection

STRICT_CHARGE_KEY_RE = re.compile(r"\A[a-z0-9][a-z0-9._:-]*\Z")
QUANTITY_STR_RE = re.compile(r"\A[0-9]+(\.[0-9]{1,3})?\Z")
MONEY_STR_RE = re.compile(r"\A[0-9]+(\.[0-9]{1,2})?\Z")
MAX_CHARGE_AMOUNT = Decimal("999999999999.99")

BILLING_CONSUMER_NAME = "FR-BIL"
TRANSIENT_PG_SQLSTATES = frozenset({"40001", "40P01"})
MAX_SERIALIZATION_RETRIES = 3
MAX_INBOX_ACQUIRE_ATTEMPTS = 3
INBOX_RACE_CONSTRAINT_NAMES = frozenset(
    {
        "uq_inbox_consumer_event",
        "uq_inbox_consumer_active_idempotency",
    }
)

# Explicitly inactive legacy charge_key fallback policy:
# Zero legacy billing producers exist before Sprint 1; missing charge_key NEVER
# infers legacy status and legacy compatibility stays disabled.
LEGACY_CHARGE_KEY_COMPATIBILITY = {
    "enabled": False,
    "allowed_legacy_producers": frozenset(),
}

BILLING_EVENT_ALLOWED_KEYS = frozenset(
    {
        "event_id",
        "source_module",
        "source_record_id",
        "charge_key",
        "patient_id",
        "encounter_id",
        "admission_id",
        "payer_category",
        "service_code",
        "description",
        "quantity",
        "unit_price",
        "discount_amount",
        "tax_code",
        "performed_at",
        "ordered_by_user_id",
        "approved_by_user_id",
        "idempotency_key",
        "correlation_id",
    }
)

BILLING_EVENT_REQUIRED_KEYS = (
    "event_id",
    "source_module",
    "source_record_id",
    "charge_key",
    "patient_id",
    "service_code",
    "description",
    "quantity",
    "discount_amount",
    "performed_at",
    "ordered_by_user_id",
    "idempotency_key",
    "correlation_id",
)

_MISSING = object()


class ConsumerRejectionError(Exception):
    """Permanent business/schema/tariff rejection routed to IntegrationInbox(rejected)."""

    def __init__(
        self,
        *,
        reason_code: str,
        message: str,
        http_status: int = 422,
        field_errors: dict[str, list[str]] | None = None,
    ):
        self.reason_code = reason_code
        self.message = message
        self.http_status = http_status
        self.field_errors = field_errors or {}
        super().__init__(f"{reason_code}: {message}")


@dataclass(frozen=True)
class ChargeConsumeResult:
    """Structured result returned by consume_billing_charge_requested_event."""

    status: str  # "processed" | "idempotent" | "rejected"
    inbox: IntegrationInbox
    charge_request: BillingChargeRequest | None = None
    reason_code: str = ""
    failure_reason: str = ""
    deduplicated_by: str = ""


def _pgcode_from_exc(exc: BaseException) -> str | None:
    cause = getattr(exc, "__cause__", None) or exc
    return getattr(cause, "pgcode", None)


def _is_transient_pg_error(exc: OperationalError) -> bool:
    return _pgcode_from_exc(exc) in TRANSIENT_PG_SQLSTATES


def _canonical_json_default(value: Any) -> Any:
    if isinstance(value, (Decimal, uuid.UUID, datetime)):
        return str(value)
    return str(value)


def compute_charge_event_sha256(payload: Any) -> str:
    """Hash semantic charge event fields while excluding volatile transport event_id."""
    if isinstance(payload, dict):
        semantic = {k: v for k, v in payload.items() if k != "event_id"}
    else:
        semantic = payload
    encoded = json.dumps(
        semantic,
        sort_keys=True,
        separators=(",", ":"),
        default=_canonical_json_default,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def validate_canonical_charge_key(raw_value: Any) -> str:
    """Strictly validate canonical charge_key without silent repair or defaults."""
    if raw_value is _MISSING:
        raise ConsumerRejectionError(
            reason_code="INVALID_CHARGE_KEY",
            message="charge_key is required and cannot be omitted.",
            http_status=400,
            field_errors={"charge_key": ["charge_key is required."]},
        )
    if raw_value is None or not isinstance(raw_value, str):
        raise ConsumerRejectionError(
            reason_code="INVALID_CHARGE_KEY",
            message="charge_key must be a non-null canonical ASCII string.",
            http_status=400,
            field_errors={"charge_key": ["charge_key must be a non-null string."]},
        )
    if not raw_value or len(raw_value) > 80 or not STRICT_CHARGE_KEY_RE.fullmatch(raw_value):
        raise ConsumerRejectionError(
            reason_code="INVALID_CHARGE_KEY",
            message=(
                "charge_key must match ^[a-z0-9][a-z0-9._:-]*$ (1..80 lowercase chars, "
                "no whitespace or silent normalization)."
            ),
            http_status=400,
            field_errors={
                "charge_key": [
                    "Must be 1..80 chars matching ^[a-z0-9][a-z0-9._:-]*$ without spaces or uppercase."
                ]
            },
        )
    return raw_value


def _parse_uuid_str(value: Any, *, field_name: str, required: bool = True) -> uuid.UUID | None:
    if value is None:
        if required:
            raise ConsumerRejectionError(
                reason_code="VALIDATION_ERROR",
                message=f"{field_name} is required and must be a UUID.",
                http_status=400,
                field_errors={field_name: ["Must be a valid UUID."]},
            )
        return None
    if isinstance(value, uuid.UUID):
        return value
    if not isinstance(value, str):
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message=f"{field_name} must be a UUID string.",
            http_status=400,
            field_errors={field_name: ["Must be a UUID string."]},
        )
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message=f"{field_name} is not a valid UUID.",
            http_status=400,
            field_errors={field_name: ["Invalid UUID."]},
        ) from exc


def _parse_money_str(
    value: Any,
    *,
    field_name: str,
    required: bool = True,
    allow_none: bool = False,
    max_integer_digits: int | None = None,
) -> Decimal | None:
    if value is None:
        if allow_none and not required:
            return None
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message=f"{field_name} must be a decimal string.",
            http_status=400,
            field_errors={field_name: ["Must be a valid non-negative decimal string."]},
        )
    if not isinstance(value, str) or not MONEY_STR_RE.fullmatch(value):
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message=f"{field_name} must match decimal format ^[0-9]+(\\.[0-9]{{1,2}})?$.",
            http_status=400,
            field_errors={field_name: ["Invalid monetary string format."]},
        )
    integer_part = value.partition(".")[0].lstrip("0")
    if max_integer_digits is not None and len(integer_part) > max_integer_digits:
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message=f"{field_name} exceeds the supported monetary precision.",
            http_status=400,
            field_errors={field_name: ["Exceeds the supported monetary precision."]},
        )
    # Decimal(string) preserves exact input without applying the process-wide
    # decimal context. The producer unit_price is informational and is ignored.
    return Decimal(value)


def _parse_iso_datetime(value: Any, *, field_name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message=f"{field_name} must be an ISO-8601 datetime string.",
            http_status=400,
            field_errors={field_name: ["Must be an ISO-8601 datetime string."]},
        )
    parsed = parse_datetime(value)
    if parsed is None:
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message=f"{field_name} is not a valid ISO-8601 datetime.",
            http_status=400,
            field_errors={field_name: ["Invalid ISO-8601 datetime."]},
        )
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.utc)
    return parsed


def validate_charge_requested_payload(payload: Any) -> dict[str, Any]:
    """Validate incoming billing.charge_requested.v1 payload against schema contract."""
    if not isinstance(payload, dict):
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message="Event payload must be a JSON object.",
            http_status=400,
        )

    unknown_keys = sorted(set(payload.keys()) - BILLING_EVENT_ALLOWED_KEYS)
    if unknown_keys:
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message=f"Unexpected payload properties: {', '.join(unknown_keys)}.",
            http_status=400,
            field_errors={k: ["Additional property is not permitted."] for k in unknown_keys},
        )

    # Validate strict charge_key first (missing, null, blank, whitespace, uppercase, >80, bad chars)
    charge_key = validate_canonical_charge_key(payload.get("charge_key", _MISSING))

    missing_required = [
        key for key in BILLING_EVENT_REQUIRED_KEYS if key not in payload
    ]
    if missing_required:
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message=f"Missing required properties: {', '.join(missing_required)}.",
            http_status=400,
            field_errors={k: ["This field is required."] for k in missing_required},
        )

    source_module = payload["source_module"]
    if not isinstance(source_module, str) or not source_module.strip() or len(source_module) > 40:
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message="source_module must be a non-empty string (1..40 chars).",
            http_status=400,
            field_errors={"source_module": ["Must be 1..40 chars."]},
        )
    source_module_clean = source_module.strip()

    raw_service_code = payload["service_code"]
    if raw_service_code is None:
        if source_module_clean != "FR-OPD":
            raise ConsumerRejectionError(
                reason_code="VALIDATION_ERROR",
                message="service_code cannot be null for this source_module.",
                http_status=400,
                field_errors={
                    "service_code": [
                        "Null service_code is permitted only for FR-OPD unresolved consultation events."
                    ]
                },
            )
    elif (
        not isinstance(raw_service_code, str)
        or not raw_service_code.strip()
        or len(raw_service_code) > 60
    ):
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message="service_code must be a non-empty string (1..60 chars).",
            http_status=400,
            field_errors={"service_code": ["Must be 1..60 chars."]},
        )

    description = payload["description"]
    if not isinstance(description, str) or not description.strip() or len(description) > 240:
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message="description must be a non-empty string (1..240 chars).",
            http_status=400,
            field_errors={"description": ["Must be 1..240 chars."]},
        )

    raw_qty = payload["quantity"]
    if not isinstance(raw_qty, str) or not QUANTITY_STR_RE.fullmatch(raw_qty):
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message="quantity must match decimal string format ^[0-9]+(\\.[0-9]{1,3})?$.",
            http_status=400,
            field_errors={"quantity": ["Invalid decimal string format."]},
        )
    quantity_integer = raw_qty.partition(".")[0].lstrip("0")
    if len(quantity_integer) > 9:
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message="quantity exceeds the supported billing precision.",
            http_status=400,
            field_errors={"quantity": ["Exceeds the supported billing precision."]},
        )
    quantity = Decimal(raw_qty).quantize(Decimal("0.001"))
    if quantity <= Decimal("0.000"):
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message="quantity must be greater than zero.",
            http_status=400,
            field_errors={"quantity": ["Must be greater than 0."]},
        )

    # Producer unit_price is optional/nullable and strictly ignored for authoritative pricing;
    # still enforce schema syntax so malformed types fail cleanly.
    if "unit_price" in payload:
        _parse_money_str(
            payload["unit_price"],
            field_name="unit_price",
            required=False,
            allow_none=True,
        )

    discount_amount = _parse_money_str(
        payload["discount_amount"],
        field_name="discount_amount",
        required=True,
        allow_none=False,
        max_integer_digits=12,
    )

    tax_code = payload.get("tax_code")
    if tax_code is not None and (not isinstance(tax_code, str) or len(tax_code) > 40):
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message="tax_code must be null or a string <= 40 chars.",
            http_status=400,
            field_errors={"tax_code": ["Must be null or string <= 40 chars."]},
        )

    raw_idempotency_key = payload["idempotency_key"]
    if not isinstance(raw_idempotency_key, str):
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message="idempotency_key must be a non-empty string <= 120 chars.",
            http_status=400,
            field_errors={"idempotency_key": ["Must be a non-empty string."]},
        )
    normalized_idem = IntegrationInbox.normalize_idempotency_key(raw_idempotency_key)
    if not normalized_idem or len(normalized_idem) > 120:
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message="idempotency_key must be non-blank and <= 120 chars.",
            http_status=400,
            field_errors={"idempotency_key": ["Must be 1..120 non-blank characters."]},
        )

    event_uuid = _parse_uuid_str(payload["event_id"], field_name="event_id")
    source_record_uuid = _parse_uuid_str(
        payload["source_record_id"], field_name="source_record_id"
    )
    patient_uuid = _parse_uuid_str(payload["patient_id"], field_name="patient_id")
    encounter_uuid = _parse_uuid_str(
        payload.get("encounter_id"), field_name="encounter_id", required=False
    )
    admission_uuid = _parse_uuid_str(
        payload.get("admission_id"), field_name="admission_id", required=False
    )
    payer_category = payload.get("payer_category")
    if payer_category is not None and (
        not isinstance(payer_category, str)
        or not payer_category.strip()
        or len(payer_category.strip()) > 40
        or not re.fullmatch(r"[A-Za-z0-9_-]+", payer_category.strip())
    ):
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message="payer_category must be a non-empty code of at most 40 characters.",
            http_status=400,
            field_errors={"payer_category": ["Use a valid payer category code."]},
        )
    performed_dt = _parse_iso_datetime(
        payload["performed_at"], field_name="performed_at"
    )
    ordered_by_uuid = _parse_uuid_str(
        payload["ordered_by_user_id"], field_name="ordered_by_user_id"
    )
    approved_by_uuid = _parse_uuid_str(
        payload.get("approved_by_user_id"),
        field_name="approved_by_user_id",
        required=False,
    )
    correlation_uuid = _parse_uuid_str(
        payload["correlation_id"], field_name="correlation_id"
    )

    if raw_service_code is None:
        if charge_key != "opd-consult":
            raise ConsumerRejectionError(
                reason_code="VALIDATION_ERROR",
                message="FR-OPD null service_code requires charge_key 'opd-consult'.",
                http_status=400,
                field_errors={
                    "charge_key": [
                        "Unresolved null service_code is allowed only for charge_key 'opd-consult'."
                    ]
                },
            )
        if encounter_uuid is None or encounter_uuid != source_record_uuid:
            raise ConsumerRejectionError(
                reason_code="VALIDATION_ERROR",
                message="FR-OPD null service_code requires non-null encounter_id matching source_record_id.",
                http_status=400,
                field_errors={
                    "encounter_id": [
                        "Must match source_record_id UUID for FR-OPD unresolved consultation."
                    ]
                },
            )
        expected_opd_idem = f"opd-enc-{encounter_uuid}"
        if normalized_idem != expected_opd_idem:
            raise ConsumerRejectionError(
                reason_code="VALIDATION_ERROR",
                message=f"FR-OPD null service_code requires stable idempotency_key '{expected_opd_idem}'.",
                http_status=400,
                field_errors={
                    "idempotency_key": [
                        f"Must equal '{expected_opd_idem}' for FR-OPD unresolved consultation."
                    ]
                },
            )
        raise ConsumerRejectionError(
            reason_code="SERVICE_NOT_CONFIGURED",
            message="FR-OPD consultation completed without a configured service_code; supply an active override_service_code to replay.",
            http_status=422,
            field_errors={
                "service_code": [
                    "Service code is null; configure or supply an active override_service_code to replay."
                ]
            },
        )

    return {
        "event_id": event_uuid,
        "source_module": source_module_clean,
        "source_record_id": source_record_uuid,
        "charge_key": charge_key,
        "patient_id": patient_uuid,
        "encounter_id": encounter_uuid,
        "admission_id": admission_uuid,
        "payer_category": payer_category.strip().upper() if payer_category else None,
        "service_code": raw_service_code.strip(),
        "description": description.strip(),
        "quantity": quantity,
        "discount_amount": discount_amount,
        "tax_code": (tax_code or "").strip(),
        "performed_at": performed_dt,
        "ordered_by_user_id": ordered_by_uuid,
        "approved_by_user_id": approved_by_uuid,
        "idempotency_key": normalized_idem,
        "correlation_id": correlation_uuid,
    }


def _resolve_billing_department_id(hospital_id=None) -> str | None:
    if hospital_id is None:
        return None
    departments = Department.objects.filter(code="BIL", is_active=True)
    departments = departments.filter(hospital_id=hospital_id)
    dept = (
        departments.values_list("id", flat=True)
        .first()
    )
    return str(dept) if dept else None


def _hospital_for_charge_patient(*, patient_id, service) -> HospitalProfile:
    """Resolve tenant from authoritative patient/service records, failing closed."""
    patient_hospital_id = (
        Patient.objects.filter(id=patient_id).values_list("hospital_id", flat=True).first()
    )
    service_hospital_id = (
        service.department.hospital_id if service.department_id is not None else None
    )
    if (
        patient_hospital_id is not None
        and service_hospital_id is not None
        and patient_hospital_id != service_hospital_id
    ):
        raise NextCareApiError(
            code="HOSPITAL_SCOPE_MISMATCH",
            message="The patient and billable service belong to different hospitals.",
            status_code=422,
        )

    hospital_id = patient_hospital_id or service_hospital_id
    if hospital_id is None:
        active_ids = list(
            HospitalProfile.objects.filter(is_active=True).values_list("id", flat=True)[:2]
        )
        if len(active_ids) != 1:
            raise NextCareApiError(
                code="HOSPITAL_SCOPE_UNRESOLVED",
                message="The charge hospital could not be resolved safely.",
                status_code=422,
            )
        hospital_id = active_ids[0]
    return HospitalProfile.objects.get(id=hospital_id)


def _validate_patient_hospital(*, patient_id, hospital_id) -> None:
    patient_hospital_id = (
        Patient.objects.filter(id=patient_id).values_list("hospital_id", flat=True).first()
    )
    if patient_hospital_id is not None and patient_hospital_id != hospital_id:
        raise NextCareApiError(
            code="HOSPITAL_SCOPE_MISMATCH",
            message="The patient does not belong to the active hospital.",
            status_code=404,
        )


def _safe_emit_billing_realtime(
    *,
    event_type: str,
    resource_id: str,
    status: str,
    resource_type: str = "billing_charge_request",
    version: int = 1,
    correlation_id: str | None = None,
    hospital_id=None,
) -> None:
    """Emit zero-PHI billing notification after commit via approved Channels group.

    Catches genuine Redis/transport failures cleanly so committed REST/DB work
    never fails due to broker downtime, while leaving programming or contract
    validation defects unmasked.
    """
    dept_id = _resolve_billing_department_id(hospital_id)
    if dept_id is None:
        return
    payload: dict[str, Any] = {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "schema_version": 1,
        "resource_type": resource_type,
        "resource_id": str(resource_id),
        "version": max(int(version), 1),
        "occurred_at": timezone.now().astimezone(UTC).isoformat(),
        "correlation_id": str(correlation_id or uuid.uuid4()),
        "status": status,
    }
    if dept_id is not None:
        payload["department_id"] = dept_id

    try:
        emit_workspace_event("workspace_billing", payload)
    except (OSError, ConnectionError, TimeoutError, RedisError):
        logger.warning(
            "Unable to dispatch realtime billing notification due to transport failure",
            extra={"event_type": event_type, "resource_id": resource_id},
            exc_info=True,
        )


def _extract_envelope_metadata(payload: Any) -> tuple[uuid.UUID, str | None, uuid.UUID | None]:
    raw_event_id = payload.get("event_id") if isinstance(payload, dict) else None
    try:
        event_id = (
            raw_event_id
            if isinstance(raw_event_id, uuid.UUID)
            else uuid.UUID(str(raw_event_id))
        )
    except (TypeError, ValueError):
        event_id = uuid.uuid4()

    raw_corr = payload.get("correlation_id") if isinstance(payload, dict) else None
    try:
        correlation_id = (
            raw_corr
            if isinstance(raw_corr, uuid.UUID)
            else (uuid.UUID(str(raw_corr)) if raw_corr is not None else None)
        )
    except (TypeError, ValueError):
        correlation_id = None

    raw_idem = payload.get("idempotency_key") if isinstance(payload, dict) else None
    normalized_idem = (
        IntegrationInbox.normalize_idempotency_key(raw_idem)
        if isinstance(raw_idem, str)
        else None
    )
    if normalized_idem and len(normalized_idem) > 120:
        normalized_idem = normalized_idem[:120]

    return event_id, normalized_idem, correlation_id


def _event_payer_category(*, cleaned: dict[str, Any]) -> str:
    """Resolve payer identity from the linked admission, never from producer price data."""
    from apps.ipd.models import Admission

    admission = None
    if cleaned["admission_id"] is not None:
        admission = (
            Admission.objects.select_for_update()
            .filter(id=cleaned["admission_id"], patient_id=cleaned["patient_id"])
            .first()
        )
        if admission is None:
            raise ConsumerRejectionError(
                reason_code="PAYER_CONTEXT_INVALID",
                message="The event admission does not belong to the billed patient.",
                http_status=422,
            )
        if cleaned["encounter_id"] and admission.encounter_id != cleaned["encounter_id"]:
            raise ConsumerRejectionError(
                reason_code="PAYER_CONTEXT_INVALID",
                message="The event encounter does not match its admission.",
                http_status=422,
            )
    elif cleaned["encounter_id"] is not None:
        admission = (
            Admission.objects.select_for_update()
            .filter(
                encounter_id=cleaned["encounter_id"],
                patient_id=cleaned["patient_id"],
            )
            .order_by("-created_at", "-id")
            .first()
        )
        if admission is not None:
            cleaned["admission_id"] = admission.id

    outpatient_selection = None
    if (
        admission is None
        and cleaned["encounter_id"] is not None
    ):
        outpatient_selection = OutpatientPayerSelection.objects.select_for_update(
            of=("self",)
        ).filter(
            encounter_id=cleaned["encounter_id"], patient_id=cleaned["patient_id"]
        ).first()
        if outpatient_selection is None:
            raise ConsumerRejectionError(
                reason_code="PAYER_CONTEXT_REQUIRED",
                message="An authorized outpatient payer selection is required before billing.",
                http_status=422,
            )
        if outpatient_selection.insurance_policy_id:
            from apps.insurance.models import InsurerMaster, PatientInsurancePolicy

            policy = PatientInsurancePolicy.objects.select_for_update(of=("self",)).get(
                id=outpatient_selection.insurance_policy_id
            )
            insurer = InsurerMaster.objects.select_for_update(of=("self",)).get(
                id=policy.insurer_id
            )
            if (
                policy.status != "active"
                or policy.valid_from > timezone.localdate()
                or policy.valid_to < timezone.localdate()
                or not insurer.is_active
                or policy.hospital_id != outpatient_selection.hospital_id
            ):
                raise ConsumerRejectionError(
                    reason_code="PAYER_CONTEXT_INVALID",
                    message="The selected outpatient insurance policy is no longer active.",
                    http_status=422,
                )

    canonical = (
        (admission.insurance_payer_category or "SELF_PAY").strip().upper()
        if admission is not None
        else outpatient_selection.payer_category.strip().upper()
        if outpatient_selection is not None
        else "SELF_PAY"
    )
    requested = cleaned["payer_category"]
    if requested is not None and requested != canonical:
        raise ConsumerRejectionError(
            reason_code="PAYER_CONTEXT_MISMATCH",
            message="Event payer category does not match the linked admission.",
            http_status=422,
        )
    return canonical


def _resolve_authoritative_tariff(*, service_code: str, payer_category: str, at: datetime):
    try:
        tariff = resolve_active_tariff(
            service_code=service_code,
            payer_category=payer_category,
            at=at,
        )
    except NextCareApiError as exc:
        if exc.code == "INVALID_TARIFF_CONFIG":
            raise ConsumerRejectionError(
                reason_code="INVALID_TARIFF_CONFIG",
                message=exc.message,
                http_status=422,
                field_errors={"service_code": [exc.message]},
            ) from exc
        raise ConsumerRejectionError(
            reason_code="TARIFF_NOT_CONFIGURED",
            message=exc.message,
            http_status=422,
            field_errors={"service_code": [exc.message]},
        ) from exc

    if tariff.unit_price is None or tariff.unit_price < Decimal("0.00"):
        raise ConsumerRejectionError(
            reason_code="INVALID_TARIFF_CONFIG",
            message="Resolved tariff has an invalid negative or missing unit_price.",
            http_status=422,
        )
    return tariff


def _compute_amounts(
    *, quantity: Decimal, unit_price: Decimal, discount_amount: Decimal
) -> tuple[Decimal, Decimal]:
    gross = (quantity * unit_price).quantize(Decimal("0.01"))
    if gross > MAX_CHARGE_AMOUNT:
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message="Calculated charge exceeds the supported billing precision.",
            http_status=400,
            field_errors={
                "quantity": [
                    "Calculated charge exceeds the supported billing precision."
                ]
            },
        )
    if discount_amount > gross:
        raise ConsumerRejectionError(
            reason_code="VALIDATION_ERROR",
            message="discount_amount cannot exceed gross charge amount.",
            http_status=400,
            field_errors={
                "discount_amount": ["Discount cannot exceed quantity * tariff unit_price."]
            },
        )
    net = (gross - discount_amount).quantize(Decimal("0.01"))
    return gross, net


def _pg_constraint_name_from_exc(exc: BaseException) -> str | None:
    cause = getattr(exc, "__cause__", None) or exc
    diag = getattr(cause, "diag", None)
    return getattr(diag, "constraint_name", None) if diag is not None else None


def _is_expected_inbox_unique_race(exc: IntegrityError) -> bool:
    """Return True only for expected inbox uniqueness races (or mocks without pgcode)."""
    pgcode = _pgcode_from_exc(exc)
    if pgcode is not None:
        if pgcode != "23505":
            return False
        constraint_name = _pg_constraint_name_from_exc(exc)
        if constraint_name is not None:
            return constraint_name in INBOX_RACE_CONSTRAINT_NAMES
        return True
    return True


def _acquire_inbox_row(
    *,
    consumer_name: str,
    event_id: uuid.UUID,
    event_type: str,
    idempotency_key: str | None,
    payload_sha256: str,
    raw_payload: Any,
    correlation_id: uuid.UUID | None,
    replayed_from_inbox: IntegrationInbox | None,
) -> tuple[IntegrationInbox, str | None]:
    """Acquire or deduplicate an IntegrationInbox row under bounded retry and PG locks."""
    now = timezone.now()

    for attempt in range(1, MAX_INBOX_ACQUIRE_ATTEMPTS + 1):
        existing_by_event = (
            IntegrationInbox.objects.select_for_update()
            .filter(consumer_name=consumer_name, event_id=event_id)
            .first()
        )
        if existing_by_event is not None:
            if (
                existing_by_event.payload_sha256
                and existing_by_event.payload_sha256 != payload_sha256
            ):
                existing_by_event.attempt_count += 1
                existing_by_event.last_attempt_at = now
                existing_by_event.status = InboxStatus.REJECTED
                existing_by_event.reason_code = "IDEMPOTENCY_PAYLOAD_CONFLICT"
                existing_by_event.failure_reason = (
                    "Event replay has conflicting payload for existing event_id."
                )
                existing_by_event.processed_at = None
                existing_by_event.save(
                    update_fields=[
                        "attempt_count",
                        "last_attempt_at",
                        "status",
                        "reason_code",
                        "failure_reason",
                        "processed_at",
                    ]
                )
                return existing_by_event, "payload_conflict"

            existing_by_event.attempt_count += 1
            existing_by_event.last_attempt_at = now
            existing_by_event.save(update_fields=["attempt_count", "last_attempt_at"])
            if existing_by_event.status == InboxStatus.PROCESSED:
                return existing_by_event, "event_id"
            if existing_by_event.status == InboxStatus.REJECTED:
                return existing_by_event, "already_rejected"
            return existing_by_event, None

        if idempotency_key is not None:
            active_by_key = (
                IntegrationInbox.objects.select_for_update()
                .filter(consumer_name=consumer_name, idempotency_key=idempotency_key)
                .exclude(status=InboxStatus.REJECTED)
                .first()
            )
            if active_by_key is not None:
                if (
                    active_by_key.payload_sha256
                    and active_by_key.payload_sha256 != payload_sha256
                ):
                    # Partial unique index allows rejected rows sharing idempotency_key.
                    conflict_inbox = IntegrationInbox.objects.create(
                        consumer_name=consumer_name,
                        event_id=event_id,
                        event_type=event_type,
                        idempotency_key=idempotency_key,
                        payload_sha256=payload_sha256,
                        payload=(
                            raw_payload
                            if isinstance(raw_payload, dict)
                            else {"raw": raw_payload}
                        ),
                        replayed_from_inbox=replayed_from_inbox,
                        attempt_count=1,
                        last_attempt_at=now,
                        status=InboxStatus.REJECTED,
                        reason_code="IDEMPOTENCY_PAYLOAD_CONFLICT",
                        failure_reason=(
                            "Active idempotency_key already exists with conflicting payload."
                        ),
                        correlation_id=correlation_id,
                    )
                    return conflict_inbox, "payload_conflict"

                active_by_key.attempt_count += 1
                active_by_key.last_attempt_at = now
                active_by_key.save(update_fields=["attempt_count", "last_attempt_at"])
                if active_by_key.status == InboxStatus.PROCESSED:
                    return active_by_key, "idempotency_key"
                return active_by_key, None

        try:
            with transaction.atomic():
                created = IntegrationInbox.objects.create(
                    consumer_name=consumer_name,
                    event_id=event_id,
                    event_type=event_type,
                    idempotency_key=idempotency_key,
                    payload_sha256=payload_sha256,
                    payload=(
                        raw_payload
                        if isinstance(raw_payload, dict)
                        else {"raw": raw_payload}
                    ),
                    replayed_from_inbox=replayed_from_inbox,
                    attempt_count=1,
                    last_attempt_at=now,
                    status=InboxStatus.RECEIVED,
                    correlation_id=correlation_id,
                )
                return created, None
        except IntegrityError as exc:
            if not _is_expected_inbox_unique_race(exc) or attempt >= MAX_INBOX_ACQUIRE_ATTEMPTS:
                raise
            # Expected concurrent insert race won; loop up to bound to lock committed row.

    raise RuntimeError("Exceeded bounded attempts acquiring IntegrationInbox row.")


def consume_billing_charge_requested_event(
    payload: Any,
    *,
    consumer_name: str = BILLING_CONSUMER_NAME,
    event_type: str = "billing.charge_requested.v1",
    replayed_from_inbox: IntegrationInbox | None = None,
    simulated_transient_hook=None,
) -> ChargeConsumeResult:
    """Consume billing.charge_requested.v1 with SCH-01 deduplication and ACID savepoints."""
    payload_sha256 = compute_charge_event_sha256(payload)
    event_id, idempotency_key, correlation_id = _extract_envelope_metadata(payload)

    for attempt in range(1, MAX_SERIALIZATION_RETRIES + 1):
        try:
            with transaction.atomic():
                inbox, dedup_reason = _acquire_inbox_row(
                    consumer_name=consumer_name,
                    event_id=event_id,
                    event_type=event_type,
                    idempotency_key=idempotency_key,
                    payload_sha256=payload_sha256,
                    raw_payload=payload,
                    correlation_id=correlation_id,
                    replayed_from_inbox=replayed_from_inbox,
                )

                if dedup_reason in ("event_id", "idempotency_key"):
                    existing_charge = BillingChargeRequest.objects.filter(
                        inbox_record=inbox
                    ).first()
                    return ChargeConsumeResult(
                        status="idempotent",
                        inbox=inbox,
                        charge_request=existing_charge,
                        deduplicated_by=dedup_reason,
                    )

                if dedup_reason == "payload_conflict":
                    return ChargeConsumeResult(
                        status="rejected",
                        inbox=inbox,
                        reason_code="IDEMPOTENCY_PAYLOAD_CONFLICT",
                        failure_reason=inbox.failure_reason,
                    )

                if dedup_reason == "already_rejected":
                    return ChargeConsumeResult(
                        status="rejected",
                        inbox=inbox,
                        reason_code=inbox.reason_code or "REJECTED",
                        failure_reason=inbox.failure_reason,
                    )

                pending_transient_exc: Exception | None = None
                try:
                    with transaction.atomic():
                        cleaned = validate_charge_requested_payload(payload)
                        payer_category = _event_payer_category(cleaned=cleaned)
                        tariff = _resolve_authoritative_tariff(
                            service_code=cleaned["service_code"],
                            payer_category=payer_category,
                            at=cleaned["performed_at"],
                        )
                        _, net_amount = _compute_amounts(
                            quantity=cleaned["quantity"],
                            unit_price=tariff.unit_price,
                            discount_amount=cleaned["discount_amount"],
                        )
                        try:
                            from .policy import tariff_snapshot

                            charge_hospital = _hospital_for_charge_patient(
                                patient_id=cleaned["patient_id"], service=tariff.service
                            )
                            snapshot = tariff_snapshot(
                                tariff, charge_hospital.pk, cleaned["performed_at"], cleaned["encounter_id"],
                                cleaned["admission_id"], cleaned["source_record_id"],
                                cleaned["tax_code"] or tariff.service.tax_code,
                            )
                        except NextCareApiError as exc:
                            raise ConsumerRejectionError(
                                reason_code=exc.code,
                                message=exc.message,
                                http_status=exc.status_code,
                            ) from exc

                        from .source_validation import source_valid

                        source = BillingChargeRequest(
                            hospital=charge_hospital, patient_id=cleaned["patient_id"],
                            source_module=cleaned["source_module"], source_record_id=cleaned["source_record_id"],
                            encounter_id=cleaned["encounter_id"], admission_id=cleaned["admission_id"],
                            charge_key=cleaned["charge_key"], quantity=cleaned["quantity"],
                            service_id=tariff.service_id,
                        )
                        if not source_valid(source):
                            raise ConsumerRejectionError(
                                reason_code="CLINICAL_SOURCE_INVALID",
                                message="Clinical source unavailable, cancelled or inconsistent with this charge.",
                            )

                        try:
                            with transaction.atomic():
                                charge_tax = _resolve_charge_tax_amount(
                                    hospital_id=charge_hospital.pk,
                                    tax_code=cleaned["tax_code"] or tariff.service.tax_code,
                                    taxable_amount=net_amount,
                                )
                                charge = BillingChargeRequest.objects.create(
                                    patient_id=cleaned["patient_id"],
                                    hospital=charge_hospital,
                                    encounter_id=cleaned["encounter_id"],
                                    admission_id=cleaned["admission_id"],
                                    source_module=cleaned["source_module"],
                                    source_record_id=cleaned["source_record_id"],
                                    charge_key=cleaned["charge_key"],
                                    service=tariff.service,
                                    service_code=tariff.service.service_code,
                                    tariff=tariff, tariff_snapshot=snapshot,
                                    inbox_record=inbox,
                                    payer_category=tariff.payer_category,
                                    description=cleaned["description"],
                                    quantity=cleaned["quantity"],
                                    unit_price=tariff.unit_price,
                                    discount_amount=cleaned["discount_amount"],
                                    tax_code=cleaned["tax_code"] or tariff.service.tax_code,
                                    tax_amount=charge_tax,
                                    net_amount=(net_amount + charge_tax).quantize(Decimal("0.01")),
                                    currency="INR",
                                    status=BillingChargeStatus.PENDING,
                                    performed_at=cleaned["performed_at"],
                                    ordered_by_user_id=cleaned["ordered_by_user_id"],
                                    approved_by_user_id=cleaned["approved_by_user_id"],
                                    correlation_id=cleaned["correlation_id"],
                                    is_reversed=False,
                                )
                        except IntegrityError as exc:
                            raise ConsumerRejectionError(
                                reason_code="DUPLICATE_SOURCE_CHARGE",
                                message=(
                                    f"Active charge already exists for ({cleaned['source_module']}, "
                                    f"{cleaned['source_record_id']}, {cleaned['charge_key']})."
                                ),
                                http_status=409,
                            ) from exc

                        if callable(simulated_transient_hook):
                            simulated_transient_hook(inbox, charge)

                        inbox.status = InboxStatus.PROCESSED
                        inbox.processed_at = timezone.now()
                        inbox.reason_code = ""
                        inbox.failure_reason = ""
                        inbox.save(
                            update_fields=[
                                "status",
                                "processed_at",
                                "reason_code",
                                "failure_reason",
                            ]
                        )

                        record_audit_event(
                            actor_user=None,
                            action="billing.charge.accepted",
                            module_code="FR-BIL",
                            resource_type="BillingChargeRequest",
                            resource_id=charge.id,
                            outcome=AuditOutcome.SUCCESS,
                            after_snapshot={
                                "event_id": str(inbox.event_id),
                                "source_module": charge.source_module,
                                "source_record_id": str(charge.source_record_id),
                                "charge_key": charge.charge_key,
                                "service_code": charge.service_code,
                                "tariff_id": str(charge.tariff_id),
                                "quantity": str(charge.quantity),
                                "unit_price": str(charge.unit_price),
                                "discount_amount": str(charge.discount_amount),
                                "tax_amount": str(charge.tax_amount),
                                "net_amount": str(charge.net_amount),
                            },
                        )

                        transaction.on_commit(
                            lambda ch=charge, cid=str(cleaned["correlation_id"]): _safe_emit_billing_realtime(
                                event_type="billing.charge.accepted",
                                resource_id=str(ch.id),
                                status=ch.status,
                                correlation_id=cid,
                                hospital_id=ch.hospital_id,
                            )
                        )
                        dept_id = _resolve_billing_department_id(charge.hospital_id)
                        if dept_id is not None and django_apps.is_installed(
                            "apps.notifications"
                        ):
                            from apps.notifications.services import (
                                try_notify_scoped_recipients,
                            )

                            try_notify_scoped_recipients(
                                workspace_slug="billing",
                                department_id=dept_id,
                                required_permission=("FR-BIL", "invoice", PermissionAction.VIEW),
                                event_type="bil.charge_ready",
                                event_key=f"bil-chg-ready-{charge.id}",
                                title="New billable charge ready",
                                message="A charge request was accepted and is ready for invoice assembly.",
                                resource_type="billing_charge_request",
                                resource_id=charge.id,
                                module_code="FR-BIL",
                                action_path="/portal/billing",
                                correlation_id=str(cleaned["correlation_id"]),
                                created_by=None,
                            )
                        return ChargeConsumeResult(
                            status="processed",
                            inbox=inbox,
                            charge_request=charge,
                        )
                except ConsumerRejectionError as exc:
                    rejected_hospital_id = None
                    if isinstance(payload, dict):
                        try:
                            rejected_patient_id = uuid.UUID(str(payload.get("patient_id")))
                        except (TypeError, ValueError):
                            rejected_patient_id = None
                        if rejected_patient_id is not None:
                            rejected_hospital_id = (
                                Patient.objects.filter(id=rejected_patient_id)
                                .values_list("hospital_id", flat=True)
                                .first()
                            )
                    if rejected_hospital_id is None and isinstance(payload, dict):
                        service_code = payload.get("service_code")
                        if isinstance(service_code, str) and service_code.strip():
                            rejected_hospital_id = (
                                Department.objects.filter(
                                    services__service_code=service_code.strip()
                                )
                                .values_list("hospital_id", flat=True)
                                .first()
                            )
                    if rejected_hospital_id is None:
                        active_hospitals = list(
                            HospitalProfile.objects.filter(is_active=True).values_list(
                                "id", flat=True
                            )[:2]
                        )
                        if len(active_hospitals) == 1:
                            rejected_hospital_id = active_hospitals[0]
                    inbox.status = InboxStatus.REJECTED
                    inbox.processed_at = None
                    inbox.reason_code = exc.reason_code
                    inbox.failure_reason = exc.message
                    inbox.last_attempt_at = timezone.now()
                    inbox.save(
                        update_fields=[
                            "status",
                            "processed_at",
                            "reason_code",
                            "failure_reason",
                            "last_attempt_at",
                        ]
                    )
                    transaction.on_commit(
                        lambda iid=str(inbox.id), ver=inbox.attempt_count, cid=(
                            str(inbox.correlation_id) if inbox.correlation_id else None
                        ), hid=rejected_hospital_id: _safe_emit_billing_realtime(
                            event_type="billing.charge.reconciliation_required",
                            resource_id=iid,
                            status=BillingChargeStatus.ON_HOLD_TARIFF,
                            version=ver,
                            correlation_id=cid,
                            hospital_id=hid,
                        )
                    )
                    dept_id = _resolve_billing_department_id(rejected_hospital_id)
                    if dept_id is not None and django_apps.is_installed(
                        "apps.notifications"
                    ):
                        from apps.notifications.services import (
                            try_notify_scoped_recipients,
                        )

                        try_notify_scoped_recipients(
                            workspace_slug="billing",
                            department_id=dept_id,
                            required_permission=(
                                "FR-BIL",
                                "reconciliation",
                                PermissionAction.UPDATE,
                            ),
                            event_type="bil.charge_reconciliation_required",
                            event_key=f"bil-recon-req-{inbox.id}-{inbox.attempt_count}",
                            title="Charge requires tariff reconciliation",
                            message="An incoming charge could not resolve an active tariff and is queued for reconciliation.",
                            resource_type="billing_charge_request",
                            resource_id=inbox.id,
                            module_code="FR-BIL",
                            priority="high",
                            action_path="/portal/billing",
                            correlation_id=str(inbox.correlation_id) if inbox.correlation_id else None,
                            created_by=None,
                        )
                    return ChargeConsumeResult(
                        status="rejected",
                        inbox=inbox,
                        reason_code=exc.reason_code,
                        failure_reason=exc.message,
                    )
                except Exception as exc:
                    if isinstance(exc, OperationalError) and _is_transient_pg_error(exc):
                        raise
                    inbox.status = InboxStatus.RECEIVED
                    inbox.failure_reason = f"TRANSIENT_FAILURE: {exc}"
                    inbox.last_attempt_at = timezone.now()
                    inbox.save(
                        update_fields=["status", "failure_reason", "last_attempt_at"]
                    )
                    pending_transient_exc = exc

            if pending_transient_exc is not None:
                raise pending_transient_exc
        except OperationalError as exc:
            if _is_transient_pg_error(exc) and attempt < MAX_SERIALIZATION_RETRIES:
                time.sleep(0.02 * attempt)
                continue
            raise

    raise RuntimeError("Exceeded bounded retries consuming billing charge event.")


def create_manual_charge(
    *,
    validated_data: dict[str, Any],
    actor_user,
    hospital_id,
    request=None,
) -> BillingChargeRequest:
    """Create a BillingChargeRequest via direct R-10 API using authoritative FR-ADM tariff."""
    if validated_data["source_module"].strip() != "FR-BIL":
        raise NextCareApiError(
            code="BILLING_SOURCE_REQUIRED", status_code=422,
            message="Import clinical charges through the originating module.",
        )
    raw_charge_key = validated_data.get("charge_key", _MISSING)
    try:
        charge_key = validate_canonical_charge_key(raw_charge_key)
    except ConsumerRejectionError as exc:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=exc.message,
            status_code=400,
            details={"reason_code": exc.reason_code},
            field_errors=exc.field_errors,
        ) from exc

    from .policy import tariff_snapshot

    performed_at = validated_data["performed_at"]
    service_code = validated_data["service_code"].strip()
    quantity = validated_data["quantity"]
    discount_amount = validated_data.get("discount_amount", Decimal("0.00"))
    if discount_amount:
        raise NextCareApiError(
            code="BILLING_DISCOUNT_APPROVAL_REQUIRED",
            message="Apply an approved concession to the assembled invoice.",
            status_code=422,
        )
    payer_category = validated_data.get("payer_category", "SELF_PAY") or "SELF_PAY"

    tariff = resolve_active_tariff(
        service_code=service_code,
        payer_category=payer_category,
        at=performed_at,
    )
    if tariff.unit_price < Decimal("0.00"):
        raise NextCareApiError(
            code="INVALID_TARIFF_CONFIG",
            message="Tariff unit_price cannot be negative.",
            status_code=422,
        )
    _validate_patient_hospital(
        patient_id=validated_data["patient_id"], hospital_id=hospital_id
    )
    if (
        tariff.service.department_id is not None
        and tariff.service.department.hospital_id != hospital_id
    ):
        raise NextCareApiError(
            code="HOSPITAL_SCOPE_MISMATCH",
            message="The billable service does not belong to the active hospital.",
            status_code=404,
        )

    try:
        _, net_amount = _compute_amounts(
            quantity=quantity,
            unit_price=tariff.unit_price,
            discount_amount=discount_amount,
        )
    except ConsumerRejectionError as exc:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=exc.message,
            status_code=400,
            field_errors=exc.field_errors,
        ) from exc

    description = (validated_data.get("description") or tariff.service.name)[:240]
    correlation_id = getattr(request, "request_id", None) or uuid.uuid4()

    try:
        with transaction.atomic():
            charge_tax = _resolve_charge_tax_amount(
                hospital_id=hospital_id,
                tax_code=tariff.service.tax_code,
                taxable_amount=net_amount,
            )
            charge = BillingChargeRequest.objects.create(
                patient_id=validated_data["patient_id"],
                hospital_id=hospital_id,
                encounter_id=validated_data.get("encounter_id"),
                admission_id=validated_data.get("admission_id"),
                source_module=validated_data["source_module"].strip(),
                source_record_id=validated_data["source_record_id"],
                charge_key=charge_key,
                service=tariff.service,
                service_code=tariff.service.service_code,
                tariff=tariff,
                tariff_snapshot=tariff_snapshot(
                    tariff, hospital_id, performed_at, validated_data.get("encounter_id"),
                    validated_data.get("admission_id"), validated_data["source_record_id"], tariff.service.tax_code,
                ),
                payer_category=tariff.payer_category,
                description=description,
                quantity=quantity,
                unit_price=tariff.unit_price,
                discount_amount=discount_amount,
                tax_code=tariff.service.tax_code,
                tax_amount=charge_tax,
                net_amount=(net_amount + charge_tax).quantize(Decimal("0.01")),
                currency="INR",
                status=BillingChargeStatus.PENDING,
                performed_at=performed_at,
                ordered_by_user_id=actor_user.id,
                approved_by_user_id=None,
                correlation_id=correlation_id,
                is_reversed=False,
            )
            record_audit_event(
                request=request,
                actor_user=actor_user,
                action="billing.charge.created",
                module_code="FR-BIL",
                resource_type="BillingChargeRequest",
                resource_id=charge.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "source_module": charge.source_module,
                    "source_record_id": str(charge.source_record_id),
                    "charge_key": charge.charge_key,
                    "service_code": charge.service_code,
                    "unit_price": str(charge.unit_price),
                    "net_amount": str(charge.net_amount),
                },
            )
            transaction.on_commit(
                lambda ch=charge, cid=str(correlation_id): _safe_emit_billing_realtime(
                    event_type="billing.charge.accepted",
                    resource_id=str(ch.id),
                    status=ch.status,
                    correlation_id=cid,
                    hospital_id=ch.hospital_id,
                )
            )
            return charge
    except IntegrityError as exc:
        raise NextCareApiError(
            code="DUPLICATE_SOURCE_CHARGE",
            message=(
                f"Active charge already exists for ({validated_data['source_module']}, "
                f"{validated_data['source_record_id']}, {charge_key})."
            ),
            status_code=409,
        ) from exc


def _resolved_lineage_inbox_ids() -> set[uuid.UUID]:
    """Return all inbox IDs in any replay lineage tree that contains a PROCESSED node."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            WITH RECURSIVE ancestors AS (
                SELECT id, replayed_from_inbox_id
                FROM integration_inbox
                WHERE status = %s AND replayed_from_inbox_id IS NOT NULL
                UNION
                SELECT parent.id, parent.replayed_from_inbox_id
                FROM integration_inbox parent
                JOIN ancestors child ON child.replayed_from_inbox_id = parent.id
            ),
            roots AS (
                SELECT id
                FROM ancestors
                WHERE replayed_from_inbox_id IS NULL
            ),
            lineage AS (
                SELECT id FROM roots
                UNION
                SELECT child.id
                FROM integration_inbox child
                JOIN lineage parent ON child.replayed_from_inbox_id = parent.id
            )
            SELECT id FROM lineage
            """,
            [InboxStatus.PROCESSED],
        )
        return {
            row[0] if isinstance(row[0], uuid.UUID) else uuid.UUID(str(row[0]))
            for row in cursor.fetchall()
        }


def get_unresolved_rejected_inbox_queryset():
    """Return historical REJECTED inbox rows not yet resolved by replay or idempotency."""
    resolved_lineage_ids = _resolved_lineage_inbox_ids()
    resolved_same_key = IntegrationInbox.objects.filter(
        consumer_name=OuterRef("consumer_name"),
        idempotency_key=OuterRef("idempotency_key"),
        payload_sha256=OuterRef("payload_sha256"),
        status=InboxStatus.PROCESSED,
    )
    qs = IntegrationInbox.objects.filter(status=InboxStatus.REJECTED)
    if resolved_lineage_ids:
        qs = qs.exclude(id__in=resolved_lineage_ids)
    return qs.exclude(
        ~Q(reason_code="IDEMPOTENCY_PAYLOAD_CONFLICT")
        & Q(idempotency_key__isnull=False)
        & Q(payload_sha256__isnull=False)
        & Exists(resolved_same_key)
    )


def _is_inbox_row_resolved(inbox_row: IntegrationInbox) -> bool:
    """Return True if an inbox row is resolved via replay lineage or same-payload delivery."""
    if inbox_row.id in _resolved_lineage_inbox_ids():
        return True
    if (
        inbox_row.reason_code != "IDEMPOTENCY_PAYLOAD_CONFLICT"
        and inbox_row.idempotency_key is not None
        and inbox_row.payload_sha256 is not None
    ):
        return IntegrationInbox.objects.filter(
            consumer_name=inbox_row.consumer_name,
            idempotency_key=inbox_row.idempotency_key,
            payload_sha256=inbox_row.payload_sha256,
            status=InboxStatus.PROCESSED,
        ).exists()
    return False


def replay_rejected_inbox_item(
    *,
    inbox_id: uuid.UUID,
    override_service_code: str | None,
    actor_user,
    request=None,
) -> dict[str, Any]:
    """Authorized replay of a rejected IntegrationInbox row under row lock (RC-05)."""
    for attempt in range(1, MAX_SERIALIZATION_RETRIES + 1):
        try:
            with transaction.atomic():
                original = (
                    IntegrationInbox.objects.select_for_update()
                    .filter(id=inbox_id)
                    .first()
                )
                if original is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Inbox reconciliation record was not found.",
                        status_code=404,
                    )
                if original.status != InboxStatus.REJECTED:
                    raise NextCareApiError(
                        code="INVALID_REPLAY_STATE",
                        message=(
                            f"Inbox row '{original.id}' has status '{original.status}' "
                            "and cannot be replayed."
                        ),
                        status_code=409,
                    )
                if _is_inbox_row_resolved(original):
                    raise NextCareApiError(
                        code="INVALID_REPLAY_STATE",
                        message=(
                            f"Inbox row '{original.id}' was already successfully replayed."
                        ),
                        status_code=409,
                    )
                if not isinstance(original.payload, dict):
                    raise NextCareApiError(
                        code="INVALID_REPLAY_STATE",
                        message="Inbox row has no replayable event payload.",
                        status_code=409,
                    )

                new_event_id = uuid.uuid4()
                replay_payload = dict(original.payload)
                replay_payload["event_id"] = str(new_event_id)
                if override_service_code is not None:
                    cleaned_override = override_service_code.strip()
                    if not cleaned_override:
                        raise NextCareApiError(
                            code="VALIDATION_ERROR",
                            message="override_service_code cannot be blank.",
                            status_code=400,
                            field_errors={
                                "override_service_code": [
                                    "Specify a non-blank active service code or omit override_service_code."
                                ]
                            },
                        )
                    replay_payload["service_code"] = cleaned_override

                result = consume_billing_charge_requested_event(
                    replay_payload,
                    consumer_name=original.consumer_name,
                    event_type=original.event_type,
                    replayed_from_inbox=original,
                )

                if result.status == "rejected":
                    if result.reason_code == "DUPLICATE_SOURCE_CHARGE":
                        raise NextCareApiError(
                            code="DUPLICATE_SOURCE_CHARGE",
                            message=result.failure_reason,
                            status_code=409,
                        )
                    if result.reason_code == "SERVICE_NOT_CONFIGURED":
                        raise NextCareApiError(
                            code="SERVICE_NOT_CONFIGURED",
                            message=result.failure_reason,
                            status_code=422,
                        )
                    if result.reason_code == "INVALID_TARIFF_CONFIG":
                        raise NextCareApiError(
                            code="INVALID_TARIFF_CONFIG",
                            message=result.failure_reason,
                            status_code=422,
                        )
                    if result.reason_code == "TARIFF_NOT_CONFIGURED":
                        raise NextCareApiError(
                            code="TARIFF_NOT_CONFIGURED",
                            message=result.failure_reason,
                            status_code=422,
                        )
                    raise NextCareApiError(
                        code="VALIDATION_ERROR",
                        message=result.failure_reason or "Replay validation failed.",
                        status_code=400,
                        details={"reason_code": result.reason_code},
                    )

                record_audit_event(
                    request=request,
                    actor_user=actor_user,
                    action="billing.reconciliation.replayed",
                    module_code="FR-BIL",
                    resource_type="IntegrationInbox",
                    resource_id=result.inbox.id,
                    outcome=AuditOutcome.SUCCESS,
                    before_snapshot={
                        "original_inbox_id": str(original.id),
                        "original_status": original.status,
                        "original_reason_code": original.reason_code,
                    },
                    after_snapshot={
                        "replayed_inbox_id": str(result.inbox.id),
                        "new_event_id": str(new_event_id),
                        "replayed_from_inbox_id": str(original.id),
                        "charge_request_id": (
                            str(result.charge_request.id) if result.charge_request else None
                        ),
                    },
                )

                return {
                    "replayed_inbox_id": result.inbox.id,
                    "new_event_id": new_event_id,
                    "replayed_from_inbox_id": original.id,
                    "charge_request": result.charge_request,
                }
        except OperationalError as exc:
            if _is_transient_pg_error(exc) and attempt < MAX_SERIALIZATION_RETRIES:
                time.sleep(0.02 * attempt)
                continue
            raise

    raise RuntimeError("Exceeded bounded retries during inbox replay.")


def create_draft_invoice(
    *,
    patient_id: uuid.UUID,
    invoice_type: str,
    charge_request_ids: list[uuid.UUID],
    consolidation_reason="",
    actor_user,
    hospital_id,
    encounter_id: uuid.UUID | None = None,
    admission_id: uuid.UUID | None = None,
    request=None,
) -> Invoice:
    """Assemble selected pending BillingChargeRequest rows into a draft Invoice."""
    if len(set(charge_request_ids)) != len(charge_request_ids):
        raise NextCareApiError(code="DUPLICATE_CHARGE", message="Duplicate charge selection.", status_code=409)
    ordered_unique_ids = sorted(dict.fromkeys(charge_request_ids), key=lambda x: str(x))
    if not ordered_unique_ids:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="At least one charge_request_id is required.",
            status_code=400,
            field_errors={"charge_request_ids": ["Must select at least 1 charge."]},
        )
    _validate_patient_hospital(patient_id=patient_id, hospital_id=hospital_id)

    with transaction.atomic():
        locked_charges = list(
            BillingChargeRequest.objects.select_for_update(of=("self",))
            .select_related("service", "inbox_record")
            .filter(id__in=ordered_unique_ids, hospital_id=hospital_id)
            .order_by("id")
        )
        found_ids = {c.id for c in locked_charges}
        missing = [str(cid) for cid in ordered_unique_ids if cid not in found_ids]
        if missing:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="One or more requested charge records do not exist.",
                status_code=404,
                details={"missing_charge_request_ids": missing},
            )

        # Resolve the invoice clinical context from authoritative records instead
        # of accepting caller-supplied UUIDs or silently consolidating charges
        # across unrelated encounters/admissions.
        from apps.ipd.models import Admission
        from apps.opd.models import Encounter

        charge_encounter_ids = {
            charge.encounter_id
            for charge in locked_charges
            if charge.encounter_id is not None
        }
        valid_encounter_ids = set(
            Encounter.objects.filter(
                id__in=charge_encounter_ids,
                patient_id=patient_id,
                department__hospital_id=hospital_id,
            ).values_list("id", flat=True)
        )
        if valid_encounter_ids != charge_encounter_ids:
            raise NextCareApiError(
                code="BILLING_CONTEXT_INVALID",
                message="A selected charge references an encounter outside this patient or hospital.",
                status_code=404,
            )

        charge_admission_ids = {
            charge.admission_id
            for charge in locked_charges
            if charge.admission_id is not None
        }
        admission_rows = dict(
            Admission.objects.filter(
                id__in=charge_admission_ids,
                patient_id=patient_id,
                hospital_id=hospital_id,
            ).values_list("id", "encounter_id")
        )
        if len(admission_rows) != len(charge_admission_ids):
            raise NextCareApiError(
                code="BILLING_CONTEXT_INVALID",
                message="A selected charge references an admission outside this patient or hospital.",
                status_code=404,
            )

        from .consolidation import authorize, context, eligible, totals, trace

        if invoice_type == InvoiceType.IPD and not (admission_id or charge_admission_ids):
            raise NextCareApiError(code="BILLING_CONTEXT_INVALID", status_code=422,
                                   message="Inpatient billing requires a linked admission.")
        if invoice_type == InvoiceType.ER:
            from .source_validation import source_valid

            emergency = [c for c in locked_charges if c.source_module == "FR-ER"]
            if not emergency or not all(c.encounter_id and source_valid(c, lock=True) for c in emergency):
                raise NextCareApiError(code="BILLING_CONTEXT_INVALID", status_code=422,
                                       message="Select a verified emergency order with its encounter.")
        combined = context(hospital_id, patient_id, locked_charges)
        authorize(combined, hospital_id, actor_user, consolidation_reason)
        if combined and (encounter_id or admission_id):
            raise NextCareApiError(code="BILLING_CONTEXT_INVALID",
                message="A combined bill cannot be assigned to a single episode.", status_code=422)

        resolved_encounter_id = encounter_id
        if not combined and resolved_encounter_id is None and charge_encounter_ids:
            resolved_encounter_id = next(iter(charge_encounter_ids))
        if resolved_encounter_id is not None and not Encounter.objects.filter(
            id=resolved_encounter_id,
            patient_id=patient_id,
            department__hospital_id=hospital_id,
        ).exists():
            raise NextCareApiError(
                code="BILLING_CONTEXT_INVALID",
                message="The requested encounter does not belong to this patient and hospital.",
                status_code=404,
            )

        resolved_admission_id = admission_id
        if not combined and resolved_admission_id is None and charge_admission_ids:
            resolved_admission_id = next(iter(charge_admission_ids))
        if resolved_admission_id is not None:
            admission_context = (
                Admission.objects.filter(
                    id=resolved_admission_id,
                    patient_id=patient_id,
                    hospital_id=hospital_id,
                )
                .values_list("encounter_id", flat=True)
                .first()
            )
            if admission_context is None:
                raise NextCareApiError(
                    code="BILLING_CONTEXT_INVALID",
                    message="The requested admission does not belong to this patient and hospital.",
                    status_code=404,
                )
            if (
                resolved_encounter_id is not None
                and admission_context != resolved_encounter_id
            ):
                raise NextCareApiError(
                    code="BILLING_CONTEXT_INVALID",
                    message="The selected admission and encounter do not describe the same patient episode.",
                    status_code=422,
                )
            resolved_encounter_id = admission_context

        encounter_id = resolved_encounter_id
        admission_id = resolved_admission_id

        for charge in locked_charges:
            if charge.patient_id != patient_id:
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="All selected charges must belong to the target patient_id.",
                    status_code=400,
                    field_errors={
                        "charge_request_ids": [
                            f"Charge {charge.id} belongs to a different patient."
                        ]
                    },
                )
            if (
                encounter_id is not None
                and charge.encounter_id is not None
                and charge.encounter_id != encounter_id
            ):
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="A charge linked to another encounter cannot be added to this invoice.",
                    status_code=400,
                    field_errors={
                        "charge_request_ids": [
                            f"Charge {charge.id} belongs to a different encounter."
                        ]
                    },
                )
            if (
                admission_id is not None
                and charge.admission_id is not None
                and charge.admission_id != admission_id
            ):
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="A charge linked to another admission cannot be added to this invoice.",
                    status_code=400,
                    field_errors={
                        "charge_request_ids": [
                            f"Charge {charge.id} belongs to a different admission."
                        ]
                    },
                )
            if charge.status == BillingChargeStatus.INVOICED or InvoiceItem.objects.filter(
                charge_request=charge, is_active=True
            ).exists():
                raise NextCareApiError(
                    code="CHARGE_ALREADY_INVOICED",
                    message=f"Charge '{charge.id}' is already assigned to an invoice.",
                    status_code=409,
                    details={"charge_request_id": str(charge.id)},
                )
            if charge.status != BillingChargeStatus.PENDING or charge.is_reversed:
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message=(
                        f"Charge '{charge.id}' has status '{charge.status}' and cannot "
                        "be invoiced."
                    ),
                    status_code=400,
                )

        if any(c.currency != "INR" or not c.tariff_id or c.tariff.service_id != c.service_id
               for c in locked_charges):
            raise NextCareApiError(
                code="BILLING_TARIFF_INVALID", status_code=422,
                message="Every charge must have a matching tariff and invoice currency.",
            )
        releases = {str(c.pk): eligible(c, hospital_id, patient_id, locked_charges[0].currency)
                    for c in locked_charges}
        invoice_number, _, _ = allocate_sequence_number(
            "INVOICE",
            default_prefix="INV",
            default_padding=6,
        )

        # Preserve request selection ordering for deterministic line numbers
        charges_by_id = {c.id: c for c in locked_charges}
        ordered_charges = [charges_by_id[cid] for cid in dict.fromkeys(charge_request_ids)]

        gross_total = Decimal("0.00")
        discount_total = Decimal("0.00")
        tax_total = Decimal("0.00")
        net_total = Decimal("0.00")

        invoice = Invoice.objects.create(
            invoice_number=invoice_number,
            patient_id=patient_id,
            hospital_id=hospital_id,
            encounter_id=encounter_id,
            admission_id=admission_id,
            billing_date=timezone.localdate(),
            invoice_type=invoice_type or InvoiceType.OPD,
            status=InvoiceStatus.DRAFT,
            currency="INR",
            created_by=actor_user,
        )

        for idx, charge in enumerate(ordered_charges, start=1):
            line_gross = (charge.quantity * charge.unit_price).quantize(Decimal("0.01"))
            InvoiceItem.objects.create(
                invoice=invoice,
                line_number=idx,
                charge_request=charge,
                service=charge.service,
                service_code=charge.service_code,
                description=charge.description,
                quantity=charge.quantity,
                unit_price=charge.unit_price,
                discount_amount=charge.discount_amount,
                tax_amount=charge.tax_amount,
                net_amount=charge.net_amount,
                source_event_id=(
                    charge.inbox_record.event_id if charge.inbox_record else None
                ),
            )
            charge.status = BillingChargeStatus.INVOICED
            charge.save(update_fields=["status", "updated_at"])

            gross_total += line_gross
            discount_total += charge.discount_amount
            tax_total += charge.tax_amount
            net_total += charge.net_amount

        invoice.gross_amount = gross_total.quantize(Decimal("0.01"))
        invoice.discount_amount = discount_total.quantize(Decimal("0.01"))
        invoice.tax_amount = tax_total.quantize(Decimal("0.01"))
        invoice.net_amount = net_total.quantize(Decimal("0.01"))
        invoice.balance_due = net_total.quantize(Decimal("0.01"))
        invoice.save(
            update_fields=[
                "gross_amount",
                "discount_amount",
                "tax_amount",
                "net_amount",
                "balance_due",
                "updated_at",
            ]
        )

        record_audit_event(
            request=request,
            actor_user=actor_user,
            action="billing.invoice.created",
            module_code="FR-BIL",
            resource_type="Invoice",
            resource_id=invoice.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "invoice_number": invoice.invoice_number,
                "patient_id": str(invoice.patient_id),
                "encounter_id": str(invoice.encounter_id) if invoice.encounter_id else None,
                "admission_id": str(invoice.admission_id) if invoice.admission_id else None,
                "status": invoice.status,
                "net_amount": str(invoice.net_amount),
                "item_count": len(ordered_charges),
                "consolidation": combined, "reason": consolidation_reason,
                "sources": [trace(c) for c in ordered_charges], "rebilling": releases,
                "totals": totals(invoice),
            },
        )
        return Invoice.objects.prefetch_related("items").get(id=invoice.id)


def add_charge_to_draft_invoice(
    *,
    consolidation_reason="",
    invoice_id: uuid.UUID,
    charge_request_id: uuid.UUID,
    actor_user,
    hospital_id=None,
    request=None,
) -> InvoiceItem:
    """Attach an existing tariff-priced pending charge to a draft invoice atomically."""
    with transaction.atomic():
        invoice_queryset = Invoice.objects.select_for_update(of=("self",)).filter(
            id=invoice_id
        )
        if hospital_id is not None:
            invoice_queryset = invoice_queryset.filter(hospital_id=hospital_id)
        invoice = invoice_queryset.first()
        if invoice is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Invoice was not found.",
                status_code=404,
            )
        if invoice.status != InvoiceStatus.DRAFT:
            raise NextCareApiError(
                code="INVOICE_INVALID_TRANSITION",
                message="Only draft invoices can be edited.",
                status_code=409,
            )

        charge = (
            BillingChargeRequest.objects.select_for_update(of=("self",))
            .select_related("service", "tariff", "inbox_record")
            .filter(id=charge_request_id)
            .first()
        )
        if charge is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Charge request was not found.",
                status_code=404,
            )
        if charge.hospital_id != invoice.hospital_id:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Charge request was not found.",
                status_code=404,
            )
        if charge.patient_id != invoice.patient_id:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message="Charge request must belong to the invoice patient.",
                status_code=400,
                field_errors={
                    "charge_request_id": ["Charge belongs to a different patient."]
                },
            )

        from apps.ipd.models import Admission
        from apps.opd.models import Encounter

        from .consolidation import authorize, editable, eligible, trace

        editable(invoice)
        if charge.status == BillingChargeStatus.INVOICED or InvoiceItem.objects.filter(
            charge_request=charge, is_active=True
        ).exists():
            raise NextCareApiError(
                code="CHARGE_ALREADY_INVOICED",
                message=f"Charge '{charge.id}' is already assigned to an invoice.",
                status_code=409,
                details={"charge_request_id": str(charge.id)},
            )
        if charge.status != BillingChargeStatus.PENDING or charge.is_reversed:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message=f"Charge '{charge.id}' is not available for invoicing.",
                status_code=400,
            )
        if charge.currency != invoice.currency or charge.tariff_id is None or charge.tariff.service_id != charge.service_id:
            raise NextCareApiError(
                code="TARIFF_NOT_CONFIGURED",
                message="Charge request has no valid server-resolved tariff.",
                status_code=422,
            )
        if charge.unit_price is None or charge.unit_price < Decimal("0.00"):
            raise NextCareApiError(
                code="INVALID_TARIFF_CONFIG",
                message="Charge request has an invalid tariff amount.",
                status_code=422,
            )

        rebilling = eligible(charge, invoice.hospital_id, invoice.patient_id, invoice.currency)
        existing_encounter_ids = set(
            value
            for value in InvoiceItem.objects.filter(
                invoice=invoice,
                is_active=True,
                charge_request__encounter_id__isnull=False,
            ).values_list("charge_request__encounter_id", flat=True)
        )
        candidate_encounter_ids = existing_encounter_ids | (
            {charge.encounter_id} if charge.encounter_id is not None else set()
        )
        existing_admission_ids = set(
            value
            for value in InvoiceItem.objects.filter(
                invoice=invoice,
                is_active=True,
                charge_request__admission_id__isnull=False,
            ).values_list("charge_request__admission_id", flat=True)
        )
        candidate_admission_ids = existing_admission_ids | (
            {charge.admission_id} if charge.admission_id is not None else set()
        )

        combined = None
        if len(candidate_encounter_ids) > 1 or len(candidate_admission_ids) > 1:
            from .consolidation import context

            active_ids = list(InvoiceItem.objects.select_for_update().filter(
                invoice=invoice, is_active=True).values_list("charge_request_id", flat=True))
            existing = list(BillingChargeRequest.objects.select_for_update().filter(
                pk__in=active_ids, hospital_id=invoice.hospital_id, patient_id=invoice.patient_id,
                currency=invoice.currency, status=BillingChargeStatus.INVOICED,
                is_reversed=False).order_by("pk"))
            if (len(existing) != len(active_ids)
                    or (invoice.encounter_id and invoice.encounter_id not in existing_encounter_ids)
                    or (invoice.admission_id and invoice.admission_id not in existing_admission_ids)):
                raise NextCareApiError(code="BILLING_CONTEXT_INVALID",
                    message="Reconcile existing draft lines and episode links first.", status_code=409)
            combined = context(invoice.hospital_id, invoice.patient_id, [*existing, charge])
            authorize(combined, invoice.hospital_id, actor_user, consolidation_reason)
            if not combined:
                raise NextCareApiError(code="BILLING_CONSOLIDATION_CONTEXT_AMBIGUOUS",
                    message="Missing release for the combined draft.", status_code=409)
            invoice.encounter_id = invoice.admission_id = None
            invoice.save(update_fields=["encounter_id", "admission_id", "updated_at"])
        else:
            if invoice.encounter_id is not None and any(
                value != invoice.encounter_id for value in candidate_encounter_ids
            ):
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="A charge linked to another encounter cannot be added to this invoice.",
                    status_code=400,
                    field_errors={
                        "charge_request_id": [
                            "Charge belongs to a different encounter."
                        ]
                    },
                )
            if invoice.admission_id is not None and any(
                value != invoice.admission_id for value in candidate_admission_ids
            ):
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="A charge linked to another admission cannot be added to this invoice.",
                    status_code=400,
                    field_errors={
                        "charge_request_id": [
                            "Charge belongs to a different admission."
                        ]
                    },
                )
            resolved_encounter_id = invoice.encounter_id or next(
                iter(candidate_encounter_ids), None
            )
            if resolved_encounter_id is not None and not Encounter.objects.filter(
                id=resolved_encounter_id,
                patient_id=invoice.patient_id,
                department__hospital_id=invoice.hospital_id,
            ).exists():
                raise NextCareApiError(
                    code="BILLING_CONTEXT_INVALID",
                    message="The charge encounter does not belong to this invoice patient and hospital.",
                    status_code=404,
                )

            resolved_admission_id = invoice.admission_id or next(
                iter(candidate_admission_ids), None
            )
            if resolved_admission_id is not None:
                admission_encounter_id = (
                    Admission.objects.filter(
                        id=resolved_admission_id,
                        patient_id=invoice.patient_id,
                        hospital_id=invoice.hospital_id,
                    )
                    .values_list("encounter_id", flat=True)
                    .first()
                )
                if admission_encounter_id is None:
                    raise NextCareApiError(
                        code="BILLING_CONTEXT_INVALID",
                        message="The charge admission does not belong to this invoice patient and hospital.",
                        status_code=404,
                    )
                if (
                    resolved_encounter_id is not None
                    and resolved_encounter_id != admission_encounter_id
                ):
                    raise NextCareApiError(
                        code="BILLING_CONTEXT_INVALID",
                        message="The selected admission and encounter do not describe the same patient episode.",
                        status_code=422,
                    )
                resolved_encounter_id = admission_encounter_id

            invoice_fields_to_update = []
            if invoice.encounter_id is None and resolved_encounter_id is not None:
                invoice.encounter_id = resolved_encounter_id
                invoice_fields_to_update.append("encounter_id")
            if invoice.admission_id is None and resolved_admission_id is not None:
                invoice.admission_id = resolved_admission_id
                invoice_fields_to_update.append("admission_id")
            if invoice_fields_to_update:
                invoice.save(update_fields=[*invoice_fields_to_update, "updated_at"])

        previous_totals = {
            "gross_amount": str(invoice.gross_amount),
            "discount_amount": str(invoice.discount_amount),
            "tax_amount": str(invoice.tax_amount),
            "net_amount": str(invoice.net_amount),
            "balance_due": str(invoice.balance_due),
        }
        max_line_number = (
            InvoiceItem.objects.filter(invoice=invoice)
            .aggregate(max_line_number=Max("line_number"))["max_line_number"]
            or 0
        )
        item = InvoiceItem.objects.create(
            invoice=invoice,
            line_number=max_line_number + 1,
            charge_request=charge,
            service=charge.service,
            service_code=charge.service_code,
            description=charge.description,
            quantity=charge.quantity,
            unit_price=charge.unit_price,
            discount_amount=charge.discount_amount,
            tax_amount=charge.tax_amount,
            net_amount=charge.net_amount,
            source_event_id=charge.inbox_record.event_id if charge.inbox_record else None,
        )
        charge.status = BillingChargeStatus.INVOICED
        charge.save(update_fields=["status", "updated_at"])

        items = list(InvoiceItem.objects.filter(invoice=invoice, is_active=True))
        recalculate_draft(invoice, items)

        record_audit_event(
            request=request,
            actor_user=actor_user,
            action="billing.invoice_item.created",
            module_code="FR-BIL",
            resource_type="InvoiceItem",
            resource_id=item.id,
            outcome=AuditOutcome.SUCCESS,
            before_snapshot={"invoice_totals": previous_totals},
            after_snapshot={
                "consolidation": combined, "patient": str(invoice.patient_id),
                "reason": consolidation_reason, "source": trace(charge), "rebilling": rebilling,
                "invoice_id": str(invoice.id),
                "charge_request_id": str(charge.id),
                "line_number": item.line_number,
                "unit_price": str(item.unit_price),
                "quantity": str(item.quantity),
                "tax_amount": str(item.tax_amount),
                "invoice_totals": {
                    "gross_amount": str(invoice.gross_amount),
                    "discount_amount": str(invoice.discount_amount),
                    "tax_amount": str(invoice.tax_amount),
                    "net_amount": str(invoice.net_amount),
                    "balance_due": str(invoice.balance_due),
                },
            },
        )
        return InvoiceItem.objects.get(id=item.id)


def finalize_invoice(
    *,
    pricing_revision=None,
    invoice_id: uuid.UUID,
    actor_user,
    hospital_id=None,
    request=None,
) -> Invoice:
    """Lock and finalize a draft Invoice using server-authoritative decimal totals."""
    corr_uuid = getattr(request, "request_id", None) if request is not None else None
    corr_str = str(corr_uuid) if corr_uuid else None

    with transaction.atomic():
        if hospital_id is not None:
            HospitalProfile.objects.select_for_update().get(pk=hospital_id)
        invoice_queryset = Invoice.objects.select_for_update(of=("self",)).filter(
            id=invoice_id
        )
        if hospital_id is not None:
            invoice_queryset = invoice_queryset.filter(hospital_id=hospital_id)
        invoice = invoice_queryset.first()
        if invoice is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Invoice was not found.",
                status_code=404,
            )
        if invoice.status != InvoiceStatus.DRAFT:
            raise NextCareApiError(
                code="INVOICE_INVALID_TRANSITION",
                message=f"Only draft invoices can be finalized (current status: '{invoice.status}').",
                status_code=409,
                details={"current_status": invoice.status},
            )

        items = list(
            InvoiceItem.objects.select_for_update(of=("self",))
            .filter(invoice=invoice, is_active=True)
            .order_by("line_number", "id")
        )
        if not items:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message="Cannot finalize an invoice with zero active line items.",
                status_code=422,
            )

        charge_ids = sorted(
            {item.charge_request_id for item in items if item.charge_request_id is not None},
            key=str,
        )
        locked_charges = {
            c.id: c
            for c in BillingChargeRequest.objects.select_for_update(of=("self",))
            .filter(id__in=charge_ids)
            .order_by("id")
        }

        from .pricing import review

        for item in items:
            item.charge_request = locked_charges.get(item.charge_request_id)
        from .consolidation import editable
        editable(invoice)
        pricing = review(invoice, items, lock=True)
        if pricing.get("consolidation"):
            from .entries import authority
            if "consolidate" not in authority(invoice, actor_user):
                raise NextCareApiError(code="CONSOLIDATION_AUTHORITY_REQUIRED",
                    message="Current consolidation authority is required.", status_code=403)
        if not pricing["ready"]:
            raise NextCareApiError(
                code="BILLING_PRICING_REQUIRED", message=pricing["message"], status_code=422
            )
        if pricing_revision != pricing["revision"]:
            raise NextCareApiError(
                code="BILLING_REVIEW_REQUIRED",
                message="Refresh the invoice and confirm the current calculated total.",
                status_code=409,
            )
        from .models import BillingRelease

        if BillingRelease.objects.filter(hospital_id=invoice.hospital_id, kind__in=["enrollment", "withdrawal"], decision="pending", payload__invoice_id=str(invoice.pk)).exists():
            raise NextCareApiError(code="PACKAGE_PENDING", message="Review pending package enrollment.", status_code=409)
        from .models import PackageUse

        entitlements = {
            line["allocation"]["eligibility_reference"].strip()
            for line in pricing["lines"].values()
            if line["allocation"] and line["allocation"]["kind"] == "package"
        }
        entitlements.update(line["allocation"]["restored"] for line in pricing["lines"].values()
                            if (line.get("allocation") or {}).get("restored"))
        for line in pricing["lines"].values():
            split = (line.get("allocation") or {}).get("split")
            if split:
                import hashlib

                key = f"{split['entitlement']}:{invoice.pk}"
                entitlements.add("slice:" + hashlib.sha256(key.encode()).hexdigest())
        for ref in sorted(entitlements):
            usage, created = PackageUse.objects.get_or_create(
                hospital_id=invoice.hospital_id, entitlement=ref, released_at__isnull=True,
                defaults={"invoice": invoice},
            )
            if not created:
                raise NextCareApiError(code="PACKAGE_USED", message="Package already consumed.", status_code=409)
        invoice.pricing_snapshot = pricing
        for item in items:
            line = pricing["lines"][str(item.id)]
            item.discount_amount = Decimal(line["discount"])
            item.tax_amount = Decimal(line["tax"])
            item.net_amount = Decimal(line["net"])
        InvoiceItem.objects.bulk_update(items, ["discount_amount", "tax_amount", "net_amount"])

        gross_total = Decimal("0.00")
        discount_total = Decimal("0.00")
        tax_total = Decimal("0.00")
        net_total = Decimal("0.00")

        for item in items:
            if item.charge_request_id is not None:
                charge = locked_charges.get(item.charge_request_id)
                if (
                    charge is None
                    or charge.patient_id != invoice.patient_id
                    or charge.hospital_id != invoice.hospital_id
                ):
                    raise NextCareApiError(
                        code="VALIDATION_ERROR",
                        message="Invoice line items must reference valid same-patient charges.",
                        status_code=422,
                    )
                if charge.status != BillingChargeStatus.INVOICED or charge.is_reversed:
                    raise NextCareApiError(
                        code="INVOICE_INVALID_TRANSITION",
                        message=f"Charge '{charge.id}' is not active on this invoice.",
                        status_code=409,
                    )

            line = pricing["lines"][str(item.pk)]
            line_gross = (item.quantity * item.unit_price).quantize(Decimal("0.01"))
            if line["basis"] == "inclusive":
                line_gross -= item.tax_amount
            expected_net = (line_gross - item.discount_amount + item.tax_amount).quantize(
                Decimal("0.01")
            )
            if item.net_amount != expected_net:
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message=f"Invoice line {item.line_number} monetary values are inconsistent.",
                    status_code=422,
                )
            gross_total += line_gross
            discount_total += item.discount_amount
            tax_total += item.tax_amount
            net_total += item.net_amount

        gross_total = gross_total.quantize(Decimal("0.01"))
        discount_total = discount_total.quantize(Decimal("0.01"))
        tax_total = tax_total.quantize(Decimal("0.01"))
        net_total = net_total.quantize(Decimal("0.01"))

        before_snapshot = {
            "status": invoice.status,
            "net_amount": str(invoice.net_amount),
            "balance_due": str(invoice.balance_due),
        }
        now = timezone.now()
        invoice.gross_amount = gross_total
        invoice.discount_amount = discount_total
        invoice.tax_amount = tax_total
        invoice.net_amount = net_total
        invoice.balance_due = net_total
        invoice.status = InvoiceStatus.FINAL
        invoice.finalized_by = actor_user
        invoice.finalized_at = now
        invoice.save(
            update_fields=[
                "gross_amount",
                "discount_amount",
                "tax_amount",
                "net_amount",
                "balance_due",
                "status",
                "pricing_snapshot",
                "finalized_by",
                "finalized_at",
                "updated_at",
            ]
        )

        # Persist the versioned Finance handoff in the same transaction as invoice
        # finalization. This is a source contract only: Finance remains responsible
        # for approved mappings and journal posting. Do not mark it published here.
        _persist_finance_invoice_outbox(
            invoice=invoice, items=items, correlation_id=corr_uuid
        )

        record_audit_event(
            request=request,
            actor_user=actor_user,
            action="billing.invoice.finalized",
            module_code="FR-BIL",
            resource_type="Invoice",
            resource_id=invoice.id,
            outcome=AuditOutcome.SUCCESS,
            before_snapshot=before_snapshot,
            after_snapshot={
                "invoice_number": invoice.invoice_number,
                "status": invoice.status,
                "net_amount": str(invoice.net_amount),
                "balance_due": str(invoice.balance_due),
                "finalized_by_id": str(actor_user.id),
                "finalized_at": now.isoformat(),
            },
        )
        transaction.on_commit(
            lambda inv_id=str(invoice.id), corr=corr_str: _safe_emit_billing_realtime(
                event_type="billing.invoice.finalized",
                resource_type="invoice",
                resource_id=inv_id,
                status=InvoiceStatus.FINAL,
                correlation_id=corr,
                hospital_id=invoice.hospital_id,
            )
        )
        dept_id = _resolve_billing_department_id(invoice.hospital_id)
        if dept_id is not None and django_apps.is_installed("apps.notifications"):
            from apps.notifications.services import try_notify_scoped_recipients

            try_notify_scoped_recipients(
                workspace_slug="billing",
                department_id=dept_id,
                required_permission=("FR-BIL", "invoice", PermissionAction.VIEW),
                event_type="bil.invoice_finalized",
                event_key=f"bil-inv-final-{invoice.id}",
                title=f"Invoice {invoice.invoice_number} finalized",
                message="Finalized invoice is ready for collection and PDF download.",
                resource_type="invoice",
                resource_id=invoice.id,
                module_code="FR-BIL",
                action_path="/portal/billing",
                correlation_id=corr_str,
                created_by=actor_user,
            )
        return (
            Invoice.objects.select_related("created_by", "finalized_by", "cancelled_by")
            .prefetch_related("items")
            .get(id=invoice.id)
        )


def _persist_finance_invoice_outbox(
    *, invoice: Invoice, items: list[InvoiceItem], correlation_id
):
    """Write one immutable, decimal-string Billing → Finance v1 handoff event."""
    from apps.integration.models import OutboxStatus

    event_type = "billing.invoice.finalized.v1"
    event_id = uuid.uuid5(
        uuid.NAMESPACE_URL,
        f"nextcare:{event_type}:{invoice.hospital_id}:{invoice.id}:1",
    )
    line_rows = []
    payer_categories = set()
    for item in items:
        charge = item.charge_request
        if charge is not None:
            payer_categories.add(charge.payer_category)
        line_rows.append(
            {
                "invoice_item_id": str(item.id),
                "line_number": item.line_number,
                "charge_id": (
                    str(item.charge_request_id) if item.charge_request_id else None
                ),
                "source_module": charge.source_module if charge else "FR-BIL",
                "source_record_id": (
                    str(charge.source_record_id) if charge else None
                ),
                "source_event_id": (
                    str(item.source_event_id) if item.source_event_id else None
                ),
                "charge_key": charge.charge_key if charge else None,
                "service_code": item.service_code,
                "description": item.description,
                "quantity": str(item.quantity),
                "unit_price": str(item.unit_price),
                "gross_amount": invoice.pricing_snapshot["lines"][str(item.pk)]["gross_before_tax"],
                "discount_amount": str(item.discount_amount),
                "tax_code": charge.tax_code if charge else "",
                "tax_amount": str(item.tax_amount),
                "net_amount": str(item.net_amount),
                "currency": invoice.currency,
                "payer_category": charge.payer_category if charge else None,
            }
        )
    payload = {
        "schema_version": 1,
        "event_id": str(event_id),
        "event_type": event_type,
        "idempotency_key": str(event_id),
        "correlation_id": str(correlation_id or event_id),
        "hospital_id": str(invoice.hospital_id),
        "source_system": "FR-BIL",
        "source_record": {
            "invoice_id": str(invoice.id),
            "invoice_number": invoice.invoice_number,
            "invoice_version": 1,
            "finalized_by_user_id": (
                str(invoice.finalized_by_id) if invoice.finalized_by_id else None
            ),
            "patient_id": str(invoice.patient_id),
            "encounter_id": (
                str(invoice.encounter_id) if invoice.encounter_id else None
            ),
            "admission_id": str(invoice.admission_id) if invoice.admission_id else None,
            "effective_date": invoice.billing_date.isoformat(),
        },
        "currency": invoice.currency,
        "totals": {
            "gross_amount": str(invoice.gross_amount),
            "discount_amount": str(invoice.discount_amount),
            "tax_amount": str(invoice.tax_amount),
            "net_amount": str(invoice.net_amount),
        },
        # Categories are references only. Amount allocation and accounting treatment
        # are intentionally left to approved payer and Finance workflows.
        "payer_references": sorted(payer_categories),
        "lines": line_rows,
        "reversal_of_event_id": None,
    }
    outbox, created = IntegrationOutbox.objects.get_or_create(
        event_id=event_id,
        defaults={
            "event_type": event_type,
            "schema_version": 1,
            "aggregate_type": "billing_invoice",
            "aggregate_id": invoice.id,
            "payload": payload,
            "occurred_at": invoice.finalized_at,
            "available_at": invoice.finalized_at,
            "status": OutboxStatus.PENDING,
            "correlation_id": correlation_id or event_id,
        },
    )
    if not created and (
        outbox.event_type != event_type
        or outbox.aggregate_type != "billing_invoice"
        or outbox.aggregate_id != invoice.id
        or outbox.payload != payload
    ):
        raise NextCareApiError(
            code="BILLING_FINANCE_EVENT_CONFLICT",
            message="The existing Billing-to-Finance event does not match the finalized invoice.",
            status_code=409,
        )
    return outbox


def cancel_invoice(
    *,
    invoice_id: uuid.UUID,
    cancel_reason: str,
    actor_user,
    hospital_id=None,
    request=None,
) -> Invoice:
    """Controlled cancellation for unfinalized draft invoices without hard deletion."""
    normalized_reason = (cancel_reason or "").strip()
    if not normalized_reason:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="A cancellation reason is required.",
            status_code=400,
            field_errors={"cancel_reason": ["Cancellation reason cannot be blank."]},
        )

    corr_uuid = getattr(request, "request_id", None) if request is not None else None
    corr_str = str(corr_uuid) if corr_uuid else None

    with transaction.atomic():
        invoice_queryset = Invoice.objects.select_for_update(of=("self",)).filter(
            id=invoice_id
        )
        if hospital_id is not None:
            invoice_queryset = invoice_queryset.filter(hospital_id=hospital_id)
        invoice = invoice_queryset.first()
        if invoice is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Invoice was not found.",
                status_code=404,
            )

        if invoice.status in (InvoiceStatus.PART_PAID, InvoiceStatus.PAID):
            raise NextCareApiError(
                code="INVOICE_CANCELLATION_NOT_ALLOWED",
                message=(
                    "Paid or partially paid invoices cannot be cancelled without the "
                    "approved payment/refund and credit-note workflow."
                ),
                status_code=409,
                details={"current_status": invoice.status},
            )
        if invoice.status in (InvoiceStatus.FINAL, InvoiceStatus.ADJUSTED):
            raise NextCareApiError(
                code="INVOICE_CANCELLATION_REQUIRES_CREDIT_NOTE",
                message=(
                    "Use the independent cancellation review for eligible final invoices or "
                    "request a credit note for financial corrections."
                ),
                status_code=409,
                details={"current_status": invoice.status},
            )
        if invoice.status != InvoiceStatus.DRAFT:
            raise NextCareApiError(
                code="INVOICE_INVALID_TRANSITION",
                message=f"Invoice cannot be cancelled from status '{invoice.status}'.",
                status_code=409,
                details={"current_status": invoice.status},
            )

        items = list(
            InvoiceItem.objects.select_for_update(of=("self",))
            .filter(invoice=invoice, is_active=True)
            .order_by("line_number", "id")
        )
        charge_ids = sorted(
            {item.charge_request_id for item in items if item.charge_request_id is not None},
            key=str,
        )
        locked_charges = list(
            BillingChargeRequest.objects.select_for_update(of=("self",))
            .filter(id__in=charge_ids)
            .order_by("id")
        )
        if any(charge.hospital_id != invoice.hospital_id for charge in locked_charges):
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message="Invoice line items must reference charges from the same hospital.",
                status_code=422,
            )

        released_charge_ids: list[str] = []
        for item in items:
            item.is_active = False
            item.save(update_fields=["is_active", "updated_at"])

        for charge in locked_charges:
            if (
                charge.status == BillingChargeStatus.INVOICED
                and not charge.is_reversed
            ):
                charge.status = BillingChargeStatus.PENDING
                charge.save(update_fields=["status", "updated_at"])
                released_charge_ids.append(str(charge.id))

        before_snapshot = {
            "status": invoice.status,
            "balance_due": str(invoice.balance_due),
        }
        now = timezone.now()
        invoice.status = InvoiceStatus.CANCELLED
        invoice.balance_due = Decimal("0.00")
        invoice.cancelled_by = actor_user
        invoice.cancelled_at = now
        invoice.cancel_reason = normalized_reason[:300]
        invoice.save(
            update_fields=[
                "status",
                "balance_due",
                "cancelled_by",
                "cancelled_at",
                "cancel_reason",
                "updated_at",
            ]
        )

        record_audit_event(
            request=request,
            actor_user=actor_user,
            action="billing.invoice.cancelled",
            module_code="FR-BIL",
            resource_type="Invoice",
            resource_id=invoice.id,
            outcome=AuditOutcome.SUCCESS,
            before_snapshot=before_snapshot,
            after_snapshot={
                "invoice_number": invoice.invoice_number,
                "status": invoice.status,
                "net_amount": str(invoice.net_amount),
                "balance_due": str(invoice.balance_due),
                "released_charge_count": len(released_charge_ids),
                "cancelled_by_id": str(actor_user.id),
                "cancelled_at": now.isoformat(),
                "cancel_reason": invoice.cancel_reason,
            },
        )
        transaction.on_commit(
            lambda inv_id=str(invoice.id), corr=corr_str: _safe_emit_billing_realtime(
                event_type="billing.invoice.cancelled",
                resource_type="invoice",
                resource_id=inv_id,
                status=InvoiceStatus.CANCELLED,
                correlation_id=corr,
                hospital_id=invoice.hospital_id,
            )
        )
        return (
            Invoice.objects.select_related("created_by", "finalized_by", "cancelled_by")
            .prefetch_related("items")
            .get(id=invoice.id)
        )


def recalculate_draft(invoice, items):
    invoice.gross_amount = sum(
        ((row.quantity * row.unit_price).quantize(Decimal("0.01")) for row in items),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))
    invoice.discount_amount = sum(
        (row.discount_amount for row in items), Decimal("0.00")
    ).quantize(Decimal("0.01"))
    invoice.tax_amount = sum(
        (row.tax_amount for row in items), Decimal("0.00")
    ).quantize(Decimal("0.01"))
    invoice.net_amount = sum(
        (row.net_amount for row in items), Decimal("0.00")
    ).quantize(Decimal("0.01"))
    invoice.balance_due = invoice.net_amount
    invoice.save(
        update_fields=[
            "gross_amount",
            "discount_amount",
            "tax_amount",
            "net_amount",
            "balance_due",
            "updated_at",
        ]
    )


def _resolve_charge_tax_amount(*, hospital_id, tax_code: str, taxable_amount: Decimal) -> Decimal:
    clean_code = (tax_code or "").strip()
    if not clean_code:
        return Decimal("0.00")
    from apps.finance.tax_engine import calculate_tax_amount

    res = calculate_tax_amount(
        hospital_id=hospital_id,
        tax_code=clean_code,
        taxable_amount=taxable_amount,
    )
    return Decimal(res["tax_amount"])


@transaction.atomic
def approve_billing_package(*, hospital_id, package_id, actor_user, request=None) -> BillingPackage:
    pkg = BillingPackage.objects.select_for_update().filter(id=package_id, hospital_id=hospital_id).first()
    if pkg is None:
        raise NextCareApiError(code="RESOURCE_NOT_FOUND", message="BillingPackage not found.", status_code=404)
    if not pkg.is_hospital_approved:
        pkg.is_hospital_approved = True
        pkg.approved_by_id = actor_user.id
        pkg.approved_at = timezone.now()
        pkg.save(update_fields=["is_hospital_approved", "approved_by_id", "approved_at", "updated_at"])
        record_audit_event(
            request=request,
            actor_user=actor_user,
            action="billing.package.approved",
            module_code="FR-BIL",
            resource_type="BillingPackage",
            resource_id=pkg.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"code": pkg.code, "package_price": str(pkg.package_price)},
        )
    return pkg


@transaction.atomic
def apply_billing_package_to_invoice(
    *, hospital_id, invoice_id, package_id, actor_user, request=None
) -> Invoice:
    invoice = Invoice.objects.select_for_update().filter(id=invoice_id, hospital_id=hospital_id).first()
    if invoice is None:
        raise NextCareApiError(code="RESOURCE_NOT_FOUND", message="Invoice not found.", status_code=404)
    if invoice.status != InvoiceStatus.DRAFT:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Packages can only be applied to draft invoices.",
            status_code=400,
        )
    pkg = BillingPackage.objects.filter(id=package_id, hospital_id=hospital_id, is_active=True).first()
    if pkg is None:
        raise NextCareApiError(code="RESOURCE_NOT_FOUND", message="BillingPackage not found.", status_code=404)
    if not pkg.is_hospital_approved:
        raise NextCareApiError(
            code="POLICY_APPROVAL_REQUIRED",
            message=f"BillingPackage '{pkg.code}' requires hospital approval before application.",
            status_code=409,
        )
    # Catalogue approval alone cannot price a patient episode. The release workflow
    # applies the discount to existing charges when the pricing revision is finalized.
    from .models import BillingRelease
    from .packages import active_enrollments
    from .pricing import review

    selections = list(active_enrollments(invoice)[:2])
    if len(selections) != 1 or not pkg.approved_by_id or not pkg.approved_at:
        raise NextCareApiError(code="PACKAGE_ENROLLMENT_REQUIRED",
            message="Approve one patient package enrollment in Advance receipts and packages.", status_code=409)
    release = BillingRelease.objects.filter(
        hospital_id=hospital_id, kind="package", reference=selections[0].payload.get("package"),
        decision="approved", payload__code=pkg.code,
    ).first()
    components = {c.service.service_code: c.included_quantity for c in pkg.components.select_related("service")}
    if (not release or not components or pkg.effective_from > invoice.billing_date
            or (pkg.effective_to and pkg.effective_to < invoice.billing_date)
            or Decimal(release.payload["price"]) != pkg.package_price
            or components != {r["service"]: Decimal(r["quantity"]) for r in release.payload["services"]}):
        raise NextCareApiError(code="PACKAGE_MISMATCH",
            message="Reconcile the catalogue and the approved package version.", status_code=409)
    items = list(invoice.items.filter(is_active=True).select_related("charge_request"))
    pricing = review(invoice, items, lock=True)
    if not pricing["ready"] or not pricing["packages"]:
        raise NextCareApiError(code="PACKAGE_PRICING_REQUIRED",
            message=pricing.get("message", "Review package pricing before finalization."), status_code=409)
    return invoice


@transaction.atomic
def create_adjustment_note(
    *, hospital_id, invoice_id, note_type: str, amount: Decimal, reason: str, actor_user, request=None
) -> BillingAdjustmentNote:
    invoice = Invoice.objects.select_for_update().filter(id=invoice_id, hospital_id=hospital_id).first()
    if invoice is None:
        raise NextCareApiError(code="RESOURCE_NOT_FOUND", message="Invoice not found.", status_code=404)
    if invoice.status not in (
        InvoiceStatus.FINAL,
        InvoiceStatus.PART_PAID,
        InvoiceStatus.PAID,
    ):
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Adjustment notes apply only to finalized, part-paid or paid invoices.",
            status_code=400,
        )
    if note_type == BillingAdjustmentNoteType.CREDIT and amount > invoice.net_amount:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Credit note amount cannot exceed invoice net_amount.",
            status_code=400,
        )
    note_num, _, _ = allocate_sequence_number("BIL_ADJ_NOTE", default_prefix="BILADJ", default_padding=6)
    note = BillingAdjustmentNote.objects.create(
        hospital_id=hospital_id,
        invoice=invoice,
        note_number=note_num,
        note_type=note_type,
        amount=amount,
        reason=reason.strip(),
        status=BillingAdjustmentNoteStatus.DRAFT,
        created_by_id=actor_user.id,
    )
    record_audit_event(
        request=request,
        actor_user=actor_user,
        action="billing.adjustment_note.created",
        module_code="FR-BIL",
        resource_type="BillingAdjustmentNote",
        resource_id=note.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={"note_number": note.note_number, "note_type": note_type, "amount": str(amount)},
    )
    return note


@transaction.atomic
def approve_adjustment_note(*, hospital_id, note_id, actor_user, request=None) -> BillingAdjustmentNote:
    note = (
        BillingAdjustmentNote.objects.select_for_update()
        .select_related("invoice")
        .filter(id=note_id, hospital_id=hospital_id)
        .first()
    )
    if note is None:
        raise NextCareApiError(code="RESOURCE_NOT_FOUND", message="BillingAdjustmentNote not found.", status_code=404)
    if note.status == BillingAdjustmentNoteStatus.APPROVED and note.approved_by_id == actor_user.pk:
        return note
    if note.status != BillingAdjustmentNoteStatus.DRAFT:
        raise NextCareApiError(code="VALIDATION_ERROR", message="Only draft adjustment notes can be approved.", status_code=400)
    if str(note.created_by_id) == str(actor_user.id):
        raise NextCareApiError(
            code="MAKER_CHECKER_VIOLATION",
            message="Creator cannot approve their own credit/debit adjustment note.",
            status_code=403,
        )
    # Compatibility endpoint only acknowledges a reviewed balance entry. Never
    # rewrite the immutable invoice or emit another financial event.
    from .entries import event_id

    invoice = note.invoice
    entry = invoice.balance_entries.filter(
        hospital_id=hospital_id, reference=note.note_number, decision="approved",
        kind=note.note_type, amount=note.amount, maker_id=note.created_by_id,
        reviewer_id=actor_user.pk, reason=note.reason,
    ).first()
    if (invoice.hospital_id != hospital_id or invoice.status not in (
            InvoiceStatus.FINAL, InvoiceStatus.PART_PAID, InvoiceStatus.PAID)
            or not entry or invoice.balance_entries.filter(original=entry, decision="approved").exists()
            or not IntegrationOutbox.objects.filter(
                event_id=event_id(entry.pk), aggregate_id=entry.pk,
                event_type="billing.balance.approved.v1", payload__hospital_id=str(hospital_id),
                payload__invoice_id=str(invoice.pk), payload__tax_allocation__line_id__isnull=False,
            ).exists()):
        raise NextCareApiError(code="GOVERNED_NOTE_REQUIRED", status_code=409,
            message="Submit and independently review the matching balance entry using the note number as reference.")

    note.status = BillingAdjustmentNoteStatus.APPROVED
    note.approved_by_id = actor_user.id
    note.approved_at = timezone.now()
    note.save(update_fields=["status", "approved_by_id", "approved_at", "updated_at"])
    record_audit_event(
        request=request,
        actor_user=actor_user,
        action="billing.adjustment_note.approved",
        module_code="FR-BIL",
        resource_type="BillingAdjustmentNote",
        resource_id=note.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={"note_number": note.note_number, "invoice_net_amount": str(invoice.net_amount), "invoice_balance_due": str(invoice.balance_due)},
    )
    return note
