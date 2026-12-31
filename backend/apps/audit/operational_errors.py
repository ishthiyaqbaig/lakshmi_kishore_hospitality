"""Record operational failures without request bodies or exception messages."""
import logging

logger = logging.getLogger("nextcare.operational")


def record_operational_error(*, exception, request=None, source="api"):
    from apps.audit.models import AuditEvent, AuditOutcome
    request_id = getattr(request, "request_id", None) if request else None
    category = type(exception).__name__[:80]
    logger.error("operational_failure source=%s category=%s request_id=%s", source, category, request_id)
    try:
        from apps.common.audit import audit_scope
        hospital_id, department_id = audit_scope(request, getattr(request, "user", None) if request else None)
        AuditEvent.objects.create(hospital_id=hospital_id, department_id=department_id, action="sys.operational_failure", module_code="FR-SYS",
            resource_type="OperationalError", outcome=AuditOutcome.FAILURE,
            request_id=request_id, reason=source, after_snapshot={"category": category, "severity": "error"})
    except Exception:
        logger.error("operational_failure audit_storage_unavailable")
