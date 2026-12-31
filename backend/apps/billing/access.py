"""Hospital context and tenant-bound record helpers for Billing APIs."""

from django.db.models import CharField, Q
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast

from apps.administration.models import HospitalProfile
from apps.common.exceptions import NextCareApiError


def hospital_id_for_grant(grant):
    """Resolve a grant's hospital without treating a null department as global."""
    department = getattr(getattr(grant, "user_role", None), "department", None)
    if department is not None:
        return department.hospital_id

    # The current approved deployment model permits a hospital-level grant without
    # a department only when exactly one active hospital exists (same as FR-LAB).
    active_ids = list(
        HospitalProfile.objects.filter(is_active=True).values_list("id", flat=True)[:2]
    )
    if len(active_ids) != 1:
        raise NextCareApiError(
            code="HOSPITAL_SCOPE_UNRESOLVED",
            message="The active hospital scope could not be resolved.",
            status_code=403,
        )
    return active_ids[0]


def request_hospital_id(request):
    grant = getattr(request, "active_grant", None)
    if grant is None:
        raise NextCareApiError(
            code="HOSPITAL_SCOPE_REQUIRED",
            message="A hospital-scoped workspace grant is required.",
            status_code=403,
        )
    return hospital_id_for_grant(grant)


def rejected_inbox_for_hospital(queryset, hospital_id):
    """Scope rejected events by known patient tenant, with a safe service fallback.

    Some valid historical producers use opaque patient UUIDs without a Patient FK.
    In that case the catalog service department supplies the tenant. If the patient
    exists in another hospital, its patient tenant takes precedence over service.
    """
    from apps.administration.models import ServiceCatalog
    from apps.patients.models import Patient

    active_hospitals = list(
        HospitalProfile.objects.filter(is_active=True).values_list("id", flat=True)[:2]
    )
    if len(active_hospitals) == 1 and active_hospitals[0] == hospital_id:
        return queryset

    current_patient_ids = Patient.objects.filter(hospital_id=hospital_id).annotate(
        patient_id_text=Cast("id", CharField())
    ).values("patient_id_text")
    other_patient_ids = Patient.objects.exclude(hospital_id=hospital_id).annotate(
        patient_id_text=Cast("id", CharField())
    ).values("patient_id_text")
    service_codes = ServiceCatalog.objects.filter(
        department__hospital_id=hospital_id
    ).values("service_code")
    queryset = queryset.alias(
        payload_patient_id=KeyTextTransform("patient_id", "payload"),
        payload_service_code=KeyTextTransform("service_code", "payload"),
    )
    return queryset.filter(
        Q(payload_patient_id__in=current_patient_ids)
        | (
            Q(payload_service_code__in=service_codes)
            & ~Q(payload_patient_id__in=other_patient_ids)
        )
    )


def billing_permission_department(request):
    from apps.billing.services import _resolve_billing_department_id
    from apps.iam.services import active_grants_for_user

    from .access import hospital_id_for_grant
    session = getattr(request, "auth", None)
    if session is None or not getattr(request.user, "is_authenticated", False):
        return None
    grant = active_grants_for_user(request.user).filter(id=session.active_grant_id).select_related("user_role__department").first()
    return _resolve_billing_department_id(hospital_id_for_grant(grant)) if grant else None
