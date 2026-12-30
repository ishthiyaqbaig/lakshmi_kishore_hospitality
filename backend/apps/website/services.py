import logging
import uuid
from types import SimpleNamespace
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.administration.models import Department, HospitalProfile, ServiceCatalog
from apps.administration.services import allocate_sequence_number
from apps.appointments.models import (
    Appointment,
    AppointmentStatus,
    DoctorProfile,
    DoctorSchedule,
)
from apps.appointments.services import get_doctor_availability
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    compute_request_sha256,
    execute_idempotent_operation,
    validate_idempotency_key,
)
from apps.iam.models import AccountState, PermissionAction, User
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch
from apps.notifications.services import try_notify_scoped_recipients

from .models import (
    EnquiryStatus,
    PublicAppointmentRequest,
    PublicAppointmentRequestStatus,
    PublicEnquiry,
    WebsiteContentStatus,
    WebsitePage,
    WebsiteServiceHighlight,
    WebsiteSettings,
)

logger = logging.getLogger("nextcare.website")

FR_WEB_PENDING_DEPENDENCY_GAPS = (
    "External SMS/WhatsApp/Email Visitor Confirmation (COM): notification/comms provider adapters are owned outside FR-WEB; public submissions emit persistent FR-WEB integration outbox events and in-app R-05 notifications instead.",
    "Unregistered Walk-in Identity Conversion: public appointment requests do not auto-create Patient UHID rows or confirmed appointments until Reception (R-05) registers/verifies the patient via FR-PAT/FR-APT.",
)


def parse_uuid_or_404(raw_id: Any, label: str = "Resource") -> uuid.UUID:
    if isinstance(raw_id, uuid.UUID):
        return raw_id
    try:
        return uuid.UUID(str(raw_id))
    except (TypeError, ValueError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message=f"{label} was not found.", status_code=404
        ) from exc


def resolve_hospital(request=None, *, required_status: int = 409) -> HospitalProfile:
    from apps.administration.services import active_hospital_for_grant
    if request is not None:
        return active_hospital_for_grant(getattr(request, "active_grant", None))
    hospitals = list(HospitalProfile.objects.filter(is_active=True).order_by("created_at")[:2])
    if len(hospitals) != 1:
        raise NextCareApiError(code="HOSPITAL_NOT_CONFIGURED",
            message="A single public hospital must be configured.", status_code=required_status)
    return hospitals[0]


def _role_code_for_request(request) -> str:
    grant = getattr(request, "active_grant", None)
    if grant is not None:
        return grant.user_role.role.code
    return ""


def _emit_web_outbox(
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    payload: dict[str, Any],
    correlation_id: uuid.UUID,
    occurred_at=None,
) -> IntegrationOutbox:
    now = occurred_at or timezone.now()
    outbox = IntegrationOutbox.objects.create(
        event_id=uuid.uuid4(),
        event_type=event_type,
        schema_version=1,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload=payload,
        occurred_at=now,
        available_at=now,
        correlation_id=correlation_id,
    )
    transaction.on_commit(lambda oid=outbox.id: schedule_outbox_dispatch(oid))
    return outbox


def hospital_services(hospital):
    return ServiceCatalog.objects.filter(is_active=True).filter(
        Q(department__hospital=hospital) | Q(departments__hospital=hospital)
    ).distinct()


def public_landing_mode() -> str:
    """Preserve the original LKSH landing page until website customization is published."""
    from django.db import connection
    from .models import WebsitePresentation

    hospital = resolve_hospital(required_status=404)
    if hospital.hospital_code != "LKSH":
        return "dynamic"
    with connection.cursor() as cursor:
        tables = set(connection.introspection.table_names(cursor))
        if WebsitePresentation._meta.db_table not in tables:
            # The original website predates the CMS schema and used the existing landing page.
            return "legacy_schema"
        columns = {col.name for col in connection.introspection.get_table_description(
            cursor, WebsiteSettings._meta.db_table)}
        if "draft_changes" not in columns:
            return "legacy_schema"
    published = WebsiteContentStatus.PUBLISHED
    has_published = (
        WebsiteSettings.objects.filter(hospital=hospital, status=published).exists()
        or WebsitePage.objects.filter(hospital=hospital, status=published).exists()
        or WebsiteServiceHighlight.objects.filter(hospital=hospital, status=published).exists()
        or WebsitePresentation.objects.filter(hospital=hospital, published__isnull=False, archived=False).exists()
    )
    return "dynamic" if has_published else "defaults"


def get_public_overview() -> dict[str, Any]:
    hospital = resolve_hospital(required_status=404)
    settings_obj = WebsiteSettings.objects.filter(
        hospital=hospital, status=WebsiteContentStatus.PUBLISHED
    ).first()
    nav_pages = list(
        WebsitePage.objects.filter(
            hospital=hospital,
            status=WebsiteContentStatus.PUBLISHED,
            show_in_nav=True,
        ).order_by("display_order", "slug")[:15]
    )
    featured_services = list(
        WebsiteServiceHighlight.objects.select_related("department", "service")
        .filter(
            hospital=hospital,
            status=WebsiteContentStatus.PUBLISHED,
            is_featured=True,
        )
        .filter(Q(department__isnull=True) | Q(department__is_active=True))
        .filter(Q(service__isnull=True) | Q(service_id__in=hospital_services(hospital).values("id")))
        .order_by("display_order", "slug")[:12]
    )
    from .presentation import public_presentations
    presentation = public_presentations(hospital)
    clinical_depts = [{"id": d["id"], "code": d["code"], "name": d["name"],
        "allows_appointments": d["allows_appointments"]} for d in presentation["departments"]]
    available_doctors_count = sum(1 for d in presentation["doctors"] if d.get("booking_enabled"))
    return {
        "hospital": {
            "hospital_code": hospital.hospital_code,
            "hospital_name": hospital.hospital_name,
            "registration_number": hospital.registration_number,
            "address_line": hospital.address_line,
            "district": hospital.district,
            "state": hospital.state,
            "pin_code": hospital.pin_code,
            "contact_number": hospital.contact_number,
            "emergency_number": hospital.emergency_number,
            "email": hospital.email,
            "website": hospital.website,
            "timezone_name": hospital.timezone_name,
        },
        "settings": settings_obj,
        "presentation": presentation,
        "navigation_pages": nav_pages,
        "featured_services": featured_services,
        "clinical_departments": clinical_depts,
        "available_doctors_count": available_doctors_count,
    }


def list_published_pages(*, page_type: str | None = None):
    hospital = resolve_hospital(required_status=404)
    qs = WebsitePage.objects.filter(
        hospital=hospital,
        status=WebsiteContentStatus.PUBLISHED,
    )
    if page_type:
        qs = qs.filter(page_type=page_type.strip())
    return qs.order_by("display_order", "slug")


def get_published_page_by_slug(slug: str) -> WebsitePage:
    hospital = resolve_hospital(required_status=404)
    clean_slug = (slug or "").strip().lower()
    page = WebsitePage.objects.filter(
        hospital=hospital,
        slug=clean_slug,
        status=WebsiteContentStatus.PUBLISHED,
    ).first()
    if page is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message=f"Published website page '{clean_slug}' was not found.",
            status_code=404,
        )
    return page


def list_public_services(*, department_code: str | None = None, featured_only: bool = False):
    hospital = resolve_hospital(required_status=404)
    qs = (
        WebsiteServiceHighlight.objects.select_related("department", "service")
        .filter(hospital=hospital, status=WebsiteContentStatus.PUBLISHED)
        .filter(Q(department__isnull=True) | Q(department__is_active=True))
        .filter(Q(service__isnull=True) | Q(service_id__in=hospital_services(hospital).values("id")))
    )
    if featured_only:
        qs = qs.filter(is_featured=True)
    if department_code:
        qs = qs.filter(department__code__iexact=department_code.strip())
    return qs.order_by("display_order", "slug")


def list_public_doctors_queryset(
    *, department_id: str | None = None, specialization_id: str | None = None, search: str | None = None
):
    hospital = resolve_hospital(required_status=404)
    qs = (
        DoctorProfile.objects.select_related("user", "department", "specialization")
        .prefetch_related("schedules")
        .filter(
            is_available_for_booking=True,
            user__is_active=True,
            user__account_state=AccountState.ACTIVE,
            department__hospital=hospital,
            department__is_active=True,
            department__is_clinical=True,
            department__allows_appointments=True,
        )
    )
    from .presentation import public_presentations
    approved = public_presentations(hospital)["doctors"]
    visible_ids = [d["id"] for d in approved if d.get("booking_enabled")]
    qs = qs.filter(id__in=visible_ids)
    if department_id:
        dept_uuid = parse_uuid_or_404(department_id, "Department")
        qs = qs.filter(department_id=dept_uuid)
    if specialization_id:
        spec_uuid = parse_uuid_or_404(specialization_id, "Specialization")
        qs = qs.filter(specialization_id=spec_uuid)
    if search:
        term = search.strip()
        if term:
            qs = qs.filter(
                Q(user__first_name__icontains=term)
                | Q(user__last_name__icontains=term)
                | Q(department__name__icontains=term)
                | Q(specialization__name__icontains=term)
            )
    return qs.order_by("user__first_name", "user__last_name", "id")


def get_public_doctor_availability(request, doctor_id_raw: str) -> dict[str, Any]:
    hospital = resolve_hospital(required_status=404)
    doc_uuid = parse_uuid_or_404(doctor_id_raw, "Doctor")
    from .presentation import public_presentations
    public_doctors = public_presentations(hospital)["doctors"]
    if not any(d["id"] == str(doc_uuid) and d.get("booking_enabled") for d in public_doctors):
        raise NextCareApiError(code="RESOURCE_NOT_FOUND", message="Public booking is unavailable.", status_code=404)
    doctor = (
        DoctorProfile.objects.select_related("user", "department")
        .filter(
            id=doc_uuid,
            is_available_for_booking=True,
            user__is_active=True,
            user__account_state=AccountState.ACTIVE,
            department__hospital=hospital,
            department__is_active=True,
            department__is_clinical=True,
            department__allows_appointments=True,
        )
        .first()
    )
    if doctor is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Active bookable doctor profile was not found.",
            status_code=404,
        )
    has_active_schedule = DoctorSchedule.objects.filter(
        doctor=doctor, is_active=True
    ).exists()
    if not has_active_schedule:
        raise NextCareApiError(
            code="DOCTOR_SCHEDULE_UNAVAILABLE",
            message="No active schedule is configured for this doctor.",
            status_code=409,
        )

    site = public_presentations(hospital).get("site") or {}
    allowed = site.get("appointment_department_ids")
    if allowed is not None and str(doctor.department_id) not in allowed:
        raise NextCareApiError(code="RESOURCE_NOT_FOUND", message="Public booking is unavailable.", status_code=404)

    qp = {"doctor_id": str(doctor.id), "date": (request.query_params.get("date") or "").strip()}
    if request.query_params.get("department_id"):
        qp["department_id"] = request.query_params.get("department_id", "").strip()
    proxy = SimpleNamespace(user=getattr(request, "user", None), active_grant=None, query_params=qp)
    from django.utils.dateparse import parse_date
    from apps.appointments.services import _assert_department_open_for_date
    result = get_doctor_availability(proxy)
    requested_date = parse_date(result["date_ist"])
    _assert_department_open_for_date(department=doctor.department, ist_date=requested_date)
    now = timezone.now()
    from datetime import datetime
    result["slots"] = [slot for slot in result["slots"] if datetime.fromisoformat(slot["start_at"]) > now]
    return result


def _check_public_intake_idempotency(
    *, model_cls, hospital: HospitalProfile, raw_key: str | None, payload: dict[str, Any]
) -> tuple[str, str, Any | None]:
    if raw_key is None or not str(raw_key).strip():
        return "", "", None
    clean_key = validate_idempotency_key(raw_key)
    req_sha = compute_request_sha256(payload)
    existing = model_cls.objects.filter(
        hospital=hospital, idempotency_key=clean_key
    ).first()
    if existing is not None:
        if existing.request_sha256 != req_sha:
            raise NextCareApiError(
                code="IDEMPOTENCY_PAYLOAD_MISMATCH",
                message="Idempotency-Key was already used with a different payload.",
                status_code=409,
            )
        return clean_key, req_sha, existing
    return clean_key, req_sha, None


def submit_public_enquiry(request, data: dict[str, Any]) -> tuple[PublicEnquiry, bool]:
    hospital = resolve_hospital(required_status=404)
    settings_obj = WebsiteSettings.objects.filter(hospital=hospital, status=WebsiteContentStatus.PUBLISHED).first()
    if settings_obj is None or not settings_obj.public_enquiries_enabled:
        raise NextCareApiError(
            code="PUBLIC_ENQUIRY_DISABLED",
            message="Public website enquiries are currently disabled by hospital policy.",
            status_code=424,
        )

    from .presentation import public_presentations
    site = public_presentations(hospital)["site"] or {}
    categories = site.get("enquiry_categories")
    if categories is not None and data["enquiry_type"] not in categories:
        raise NextCareApiError(code="ENQUIRY_CATEGORY_DISABLED", message="Enquiry category is unavailable.", status_code=400)
    allowed_departments = site.get("enquiry_department_ids")
    if data.get("department_id") and allowed_departments is not None and str(data["department_id"]) not in allowed_departments:
        raise NextCareApiError(code="ENQUIRY_ROUTE_UNAVAILABLE", message="Enquiry department is unavailable.", status_code=400)
    dept = None
    if data.get("department_id"):
        dept = Department.objects.filter(
            id=data["department_id"], hospital=hospital, is_active=True
        ).first()
        if dept is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Selected hospital department was not found.",
                status_code=404,
            )

    payload_for_hash = {
        "department_id": str(dept.id) if dept else None,
        "full_name": data["full_name"],
        "mobile_number": data["mobile_number"],
        "email": data.get("email", ""),
        "enquiry_type": data["enquiry_type"],
        "subject": data["subject"],
        "message": data["message"],
        "preferred_language": data["preferred_language"],
    }
    raw_key = request.headers.get("Idempotency-Key")
    clean_key, req_sha, existing = _check_public_intake_idempotency(
        model_cls=PublicEnquiry,
        hospital=hospital,
        raw_key=raw_key,
        payload=payload_for_hash,
    )
    if existing is not None:
        return existing, True

    correlation_id = getattr(request, "request_id", None) or uuid.uuid4()
    now = timezone.now()
    try:
        with transaction.atomic():
            enq_num, _, _ = allocate_sequence_number(
                "WEBSITE_ENQUIRY", default_prefix="WEQ", default_padding=6
            )
            enquiry = PublicEnquiry.objects.create(
                enquiry_number=enq_num,
                hospital=hospital,
                department=dept,
                full_name=data["full_name"],
                mobile_number=data["mobile_number"],
                email=data.get("email", ""),
                enquiry_type=data["enquiry_type"],
                subject=data["subject"],
                message=data["message"],
                preferred_language=data["preferred_language"],
                status=EnquiryStatus.NEW,
                idempotency_key=clean_key,
                request_sha256=req_sha,
                correlation_id=correlation_id,
            )
            _emit_web_outbox(
                event_type="web.enquiry.submitted.v1",
                aggregate_type="PublicEnquiry",
                aggregate_id=enquiry.id,
                payload={
                    "enquiry_id": str(enquiry.id),
                    "enquiry_number": enquiry.enquiry_number,
                    "enquiry_type": enquiry.enquiry_type,
                    "department_id": str(dept.id) if dept else None,
                },
                correlation_id=correlation_id,
                occurred_at=now,
            )
            record_audit_event(
                request=request,
                actor_user=None,
                actor_role_code="PUBLIC",
                action="web.enquiry.submitted",
                module_code="FR-WEB",
                resource_type="PublicEnquiry",
                resource_id=enquiry.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "enquiry_number": enquiry.enquiry_number,
                    "enquiry_type": enquiry.enquiry_type,
                },
            )
            try_notify_scoped_recipients(
                workspace_slug="reception",
                role_codes=("R-05",),
                required_permission=("FR-WEB", "enquiry", PermissionAction.VIEW),
                event_type="web.enquiry_received",
                event_key=f"web-enquiry-{enquiry.id}",
                title=f"New Website Enquiry {enquiry.enquiry_number}",
                message=f"Public {enquiry.enquiry_type} enquiry received; triage in Reception/Admin.",
                resource_type="PublicEnquiry",
                resource_id=enquiry.id,
                module_code="FR-WEB",
                action_path="/administration",
                correlation_id=correlation_id,
            )
        return enquiry, False
    except IntegrityError as exc:
        if clean_key:
            raced = PublicEnquiry.objects.filter(
                hospital=hospital, idempotency_key=clean_key
            ).first()
            if raced is not None:
                if raced.request_sha256 != req_sha:
                    raise NextCareApiError(
                        code="IDEMPOTENCY_PAYLOAD_MISMATCH",
                        message="Idempotency-Key was already used with a different payload.",
                        status_code=409,
                    ) from exc
                return raced, True
        raise


def submit_public_appointment_request(
    request, data: dict[str, Any]
) -> tuple[PublicAppointmentRequest, bool]:
    hospital = resolve_hospital(required_status=404)
    settings_obj = WebsiteSettings.objects.filter(hospital=hospital, status=WebsiteContentStatus.PUBLISHED).first()
    if (
        settings_obj is None
        or not settings_obj.public_appointment_requests_enabled
    ):
        raise NextCareApiError(
            code="PUBLIC_APPOINTMENT_REQUEST_DISABLED",
            message="Public appointment requests are currently disabled.",
            status_code=424,
        )

    dept = Department.objects.filter(
        id=data["department_id"],
        hospital=hospital,
        is_active=True,
        is_clinical=True,
        allows_appointments=True,
    ).first()
    if dept is None:
        raise NextCareApiError(
            code="DEPARTMENT_NOT_BOOKABLE",
            message="Selected department does not exist or does not accept appointments.",
            status_code=409,
        )

    from apps.appointments.services import _assert_department_open_for_date
    _assert_department_open_for_date(department=dept, ist_date=data["preferred_date"])
    from .models import WebsitePresentation
    from .presentation import public_presentations
    approved = public_presentations(hospital)
    if not any(d["id"] == str(dept.id) and d["allows_appointments"] for d in approved["departments"]):
        raise NextCareApiError(code="DEPARTMENT_NOT_BOOKABLE", message="Public booking is unavailable.", status_code=409)
    allowed_departments = (approved.get("site") or {}).get("appointment_department_ids")
    if allowed_departments is not None and str(dept.id) not in allowed_departments:
        raise NextCareApiError(code="DEPARTMENT_NOT_BOOKABLE", message="Public booking is unavailable.", status_code=409)
    if data.get("doctor_id") and not any(d["id"] == str(data["doctor_id"]) and d.get("booking_enabled")
        and d["department_id"] == str(dept.id) for d in approved["doctors"]):
        raise NextCareApiError(code="DOCTOR_NOT_BOOKABLE", message="Public booking is unavailable.", status_code=409)
    doctor = None
    if data.get("doctor_id"):
        doctor = (
            DoctorProfile.objects.select_related("user", "department")
            .filter(
                id=data["doctor_id"],
                department=dept,
                is_available_for_booking=True,
                user__is_active=True,
                user__account_state=AccountState.ACTIVE,
            )
            .first()
        )
        if doctor is None:
            raise NextCareApiError(
                code="DOCTOR_NOT_BOOKABLE",
                message="Selected doctor is unavailable or does not belong to the chosen department.",
                status_code=409,
            )

    payload_for_hash = {
        "department_id": str(dept.id),
        "doctor_id": str(doctor.id) if doctor else None,
        "requester_name": data["requester_name"],
        "mobile_number": data["mobile_number"],
        "email": data.get("email", ""),
        "preferred_language": data["preferred_language"],
        "preferred_date": data["preferred_date"].isoformat(),
        "preferred_slot_note": data.get("preferred_slot_note", ""),
        "visit_reason": data["visit_reason"],
        "consent_to_contact": bool(data["consent_to_contact"]),
    }
    raw_key = request.headers.get("Idempotency-Key")
    clean_key, req_sha, existing = _check_public_intake_idempotency(
        model_cls=PublicAppointmentRequest,
        hospital=hospital,
        raw_key=raw_key,
        payload=payload_for_hash,
    )
    if existing is not None:
        return existing, True

    correlation_id = getattr(request, "request_id", None) or uuid.uuid4()
    now = timezone.now()
    try:
        with transaction.atomic():
            req_num, _, _ = allocate_sequence_number(
                "WEBSITE_APPT_REQUEST", default_prefix="WAR", default_padding=6
            )
            req_obj = PublicAppointmentRequest.objects.create(
                request_number=req_num,
                hospital=hospital,
                department=dept,
                doctor=doctor,
                requester_name=data["requester_name"],
                mobile_number=data["mobile_number"],
                email=data.get("email", ""),
                preferred_language=data["preferred_language"],
                preferred_date=data["preferred_date"],
                preferred_slot_note=data.get("preferred_slot_note", ""),
                visit_reason=data["visit_reason"],
                consent_to_contact=bool(data["consent_to_contact"]),
                status=PublicAppointmentRequestStatus.PENDING_REVIEW,
                idempotency_key=clean_key,
                request_sha256=req_sha,
                correlation_id=correlation_id,
            )
            _emit_web_outbox(
                event_type="web.appointment_request.submitted.v1",
                aggregate_type="PublicAppointmentRequest",
                aggregate_id=req_obj.id,
                payload={
                    "request_id": str(req_obj.id),
                    "request_number": req_obj.request_number,
                    "department_id": str(dept.id),
                    "doctor_id": str(doctor.id) if doctor else None,
                    "preferred_date": req_obj.preferred_date.isoformat(),
                },
                correlation_id=correlation_id,
                occurred_at=now,
            )
            record_audit_event(
                request=request,
                actor_user=None,
                actor_role_code="PUBLIC",
                action="web.appointment_request.submitted",
                module_code="FR-WEB",
                resource_type="PublicAppointmentRequest",
                resource_id=req_obj.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "request_number": req_obj.request_number,
                    "department_id": str(dept.id),
                    "status": req_obj.status,
                },
            )
            try_notify_scoped_recipients(
                workspace_slug="reception",
                role_codes=("R-05",),
                required_permission=(
                    "FR-WEB",
                    "appointment_request",
                    PermissionAction.VIEW,
                ),
                event_type="apt.requested",
                event_key=f"web-apt-req-{req_obj.id}",
                title=f"Website Appointment Request {req_obj.request_number}",
                message=f"Public appointment callback requested for {dept.name}; Reception confirmation required.",
                resource_type="PublicAppointmentRequest",
                resource_id=req_obj.id,
                module_code="FR-WEB",
                department_id=dept.id,
                action_path="/reception",
                correlation_id=correlation_id,
            )
        return (
            PublicAppointmentRequest.objects.select_related(
                "department", "doctor", "doctor__user"
            ).get(id=req_obj.id),
            False,
        )
    except IntegrityError as exc:
        if clean_key:
            raced = PublicAppointmentRequest.objects.select_related(
                "department", "doctor", "doctor__user"
            ).filter(hospital=hospital, idempotency_key=clean_key).first()
            if raced is not None:
                if raced.request_sha256 != req_sha:
                    raise NextCareApiError(
                        code="IDEMPOTENCY_PAYLOAD_MISMATCH",
                        message="Idempotency-Key was already used with a different payload.",
                        status_code=409,
                    ) from exc
                return raced, True
        raise


def list_admin_pages(request, *, status_filter: str | None = None):
    hospital = resolve_hospital(request)
    qs = WebsitePage.objects.select_related("published_by").filter(hospital=hospital)
    if status_filter:
        qs = qs.filter(status=status_filter.strip())
    return qs.order_by("display_order", "slug")


def validate_public_image(hospital, image_id):
    if image_id is None:
        return
    from .models import WebsitePublicMedia
    if not WebsitePublicMedia.objects.filter(id=image_id, hospital=hospital, published=True).exists():
        raise NextCareApiError(code="INVALID_PUBLIC_MEDIA", message="Select a published image in this hospital.", status_code=400)


def create_website_page(request, data: dict[str, Any]) -> tuple[WebsitePage, bool]:
    hospital = resolve_hospital(request)
    slug = data["slug"].strip().lower()
    validate_public_image(hospital, data.get("hero_image_id"))

    def _work() -> tuple[int, dict[str, Any]]:
        if WebsitePage.objects.filter(hospital=hospital, slug=slug).exists():
            raise NextCareApiError(
                code="DUPLICATE_PAGE_SLUG",
                message=f"Website page slug '{slug}' already exists.",
                status_code=409,
            )
        page = WebsitePage.objects.create(
            hospital=hospital,
            slug=slug,
            page_type=data["page_type"],
            title_en=data["title_en"],
            hero_image_id=data.get("hero_image_id"),
            translations=data.get("translations", {}),
            title_te=data.get("title_te", ""),
            summary_en=data.get("summary_en", ""),
            summary_te=data.get("summary_te", ""),
            hero_badge_en=data.get("hero_badge_en", ""),
            hero_badge_te=data.get("hero_badge_te", ""),
            hero_title_en=data.get("hero_title_en", ""),
            hero_title_te=data.get("hero_title_te", ""),
            hero_subtitle_en=data.get("hero_subtitle_en", ""),
            hero_subtitle_te=data.get("hero_subtitle_te", ""),
            body_sections=data.get("body_sections") or [],
            meta_title=data.get("meta_title", ""),
            meta_description=data.get("meta_description", ""),
            status=WebsiteContentStatus.DRAFT,
            show_in_nav=bool(data.get("show_in_nav", True)),
            display_order=int(data.get("display_order", 10)),
            created_by=request.user,
            updated_by=request.user,
        )
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=_role_code_for_request(request),
            action="web.page.created",
            module_code="FR-WEB",
            resource_type="WebsitePage",
            resource_id=page.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"slug": page.slug, "status": page.status},
        )
        return 201, {"page_id": str(page.id)}

    _, body, replayed = execute_idempotent_operation(
        scope="FR-WEB:page:create",
        actor_user=request.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload={"slug": slug, **data},
        work_fn=_work,
    )
    return (
        WebsitePage.objects.select_related("published_by").get(id=body["page_id"]),
        replayed,
    )


def update_website_page(request, page_id_raw: str, data: dict[str, Any]) -> WebsitePage:
    hospital = resolve_hospital(request)
    page_uuid = parse_uuid_or_404(page_id_raw, "WebsitePage")
    with transaction.atomic():
        page = (
            WebsitePage.objects.select_for_update()
            .filter(id=page_uuid, hospital=hospital)
            .first()
        )
        if page is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Website page was not found.", status_code=404
            )
        if page.status == WebsiteContentStatus.ARCHIVED:
            raise NextCareApiError(
                code="PAGE_ARCHIVED",
                message="Archived website pages cannot be edited.",
                status_code=409,
            )
        before = {"title_en": page.title_en, "version": page.version}
        if "hero_image_id" in data:
            validate_public_image(hospital, data["hero_image_id"])
        editable_fields = (
            "translations",
            "hero_image_id",
            "page_type",
            "title_en",
            "title_te",
            "summary_en",
            "summary_te",
            "hero_badge_en",
            "hero_badge_te",
            "hero_title_en",
            "hero_title_te",
            "hero_subtitle_en",
            "hero_subtitle_te",
            "body_sections",
            "meta_title",
            "meta_description",
            "show_in_nav",
            "display_order",
        )
        changes = {field: data[field] for field in editable_fields if field in data}
        if changes.get("hero_image_id"):
            changes["hero_image_id"] = str(changes["hero_image_id"])
        if page.status == WebsiteContentStatus.PUBLISHED:
            page.draft_changes = {**page.draft_changes, **changes}
        else:
            for field, value in changes.items():
                setattr(page, field, value)
        page.version += 1
        page.updated_by = request.user
        page.save()
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=_role_code_for_request(request),
            action="web.page.updated",
            module_code="FR-WEB",
            resource_type="WebsitePage",
            resource_id=page.id,
            outcome=AuditOutcome.SUCCESS,
            before_snapshot=before,
            after_snapshot={"title_en": page.draft_changes.get("title_en", page.title_en), "version": page.version,
                "changed_fields": sorted(changes)},
        )
    return WebsitePage.objects.select_related("published_by").get(id=page.id)


def publish_website_page(
    request, page_id_raw: str, action: str
) -> tuple[WebsitePage, bool]:
    hospital = resolve_hospital(request)
    page_uuid = parse_uuid_or_404(page_id_raw, "WebsitePage")
    preview = WebsitePage.objects.filter(id=page_uuid, hospital=hospital).first()
    if preview is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Website page was not found.", status_code=404
        )

    def _work() -> tuple[int, dict[str, Any]]:
        now = timezone.now()
        page = (
            WebsitePage.objects.select_for_update()
            .filter(id=page_uuid, hospital=hospital)
            .get()
        )
        if action == "publish":
            for field, value in page.draft_changes.items():
                setattr(page, field, value)
            page.draft_changes = {}
            validate_public_image(hospital, page.hero_image_id)
            if not page.title_en.strip():
                raise NextCareApiError(
                    code="INVALID_PUBLICATION_CONTENT",
                    message="Page requires non-blank title_en before publication.",
                    status_code=422,
                )
            page.status = WebsiteContentStatus.PUBLISHED
            page.published_at = now
            page.published_by = request.user
        elif action == "unpublish":
            for field, value in page.draft_changes.items():
                setattr(page, field, value)
            page.draft_changes = {}
            page.status = WebsiteContentStatus.DRAFT
            page.published_at = None
            page.published_by = None
        else:
            if page.is_system_page:
                raise NextCareApiError(
                    code="SYSTEM_PAGE_PROTECTED",
                    message="Core system website pages cannot be archived.",
                    status_code=409,
                )
            page.status = WebsiteContentStatus.ARCHIVED
        page.version += 1
        page.updated_by = request.user
        page.save()
        if action == "publish":
            from .revisions import snapshot
            snapshot(page, page.version)

        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        _emit_web_outbox(
            event_type=f"web.page.{action}ed.v1",
            aggregate_type="WebsitePage",
            aggregate_id=page.id,
            payload={
                "page_id": str(page.id),
                "slug": page.slug,
                "status": page.status,
                "version": page.version,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=_role_code_for_request(request),
            action=f"web.page.{action}",
            module_code="FR-WEB",
            resource_type="WebsitePage",
            resource_id=page.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"slug": page.slug, "status": page.status, "version": page.version},
        )
        return 200, {"page_id": str(page.id)}

    _, body, replayed = execute_idempotent_operation(
        scope=f"FR-WEB:page:publish:{page_uuid}",
        actor_user=request.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload={"page_id": str(page_uuid), "action": action},
        work_fn=_work,
    )
    return (
        WebsitePage.objects.select_related("published_by").get(id=body["page_id"]),
        replayed,
    )


def list_admin_services(request, *, status_filter: str | None = None):
    hospital = resolve_hospital(request)
    qs = WebsiteServiceHighlight.objects.select_related("department", "service").filter(
        hospital=hospital
    )
    if status_filter:
        qs = qs.filter(status=status_filter.strip())
    return qs.order_by("display_order", "slug")


def create_website_service(
    request, data: dict[str, Any]
) -> tuple[WebsiteServiceHighlight, bool]:
    hospital = resolve_hospital(request)
    slug = data["slug"].strip().lower()
    validate_public_image(hospital, data.get("image_id"))

    def _work() -> tuple[int, dict[str, Any]]:
        if WebsiteServiceHighlight.objects.filter(hospital=hospital, slug=slug).exists():
            raise NextCareApiError(
                code="DUPLICATE_SERVICE_SLUG",
                message=f"Website service slug '{slug}' already exists.",
                status_code=409,
            )
        dept = None
        if data.get("department_id"):
            dept = Department.objects.filter(
                id=data["department_id"], hospital=hospital, is_active=True
            ).first()
            if dept is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Department was not found.", status_code=404
                )
        svc = None
        if data.get("service_id"):
            svc = hospital_services(hospital).filter(id=data["service_id"]).first()
            if svc is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="ServiceCatalog item was not found.", status_code=404
                )
        highlight = WebsiteServiceHighlight.objects.create(
            hospital=hospital,
            service=svc,
            image_id=data.get("image_id"),
            translations=data.get("translations", {}),
            department=dept,
            slug=slug,
            title_en=data["title_en"],
            title_te=data.get("title_te", ""),
            description_en=data["description_en"],
            description_te=data.get("description_te", ""),
            category_label=data.get("category_label", "Clinical Care"),
            icon_key=data.get("icon_key", "stethoscope"),
            is_featured=bool(data.get("is_featured", True)),
            display_order=int(data.get("display_order", 10)),
            status=WebsiteContentStatus.DRAFT,
            created_by=request.user,
            updated_by=request.user,
        )
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=_role_code_for_request(request),
            action="web.service.created",
            module_code="FR-WEB",
            resource_type="WebsiteServiceHighlight",
            resource_id=highlight.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"slug": highlight.slug, "status": highlight.status},
        )
        return 201, {"highlight_id": str(highlight.id)}

    _, body, replayed = execute_idempotent_operation(
        scope="FR-WEB:service:create",
        actor_user=request.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload={"slug": slug, **data},
        work_fn=_work,
    )
    return (
        WebsiteServiceHighlight.objects.select_related("department", "service").get(
            id=body["highlight_id"]
        ),
        replayed,
    )


def update_website_service(
    request, highlight_id_raw: str, data: dict[str, Any]
) -> WebsiteServiceHighlight:
    hospital = resolve_hospital(request)
    hl_uuid = parse_uuid_or_404(highlight_id_raw, "WebsiteServiceHighlight")
    with transaction.atomic():
        hl = (
            WebsiteServiceHighlight.objects.select_for_update()
            .filter(id=hl_uuid, hospital=hospital)
            .first()
        )
        if hl is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Website service was not found.", status_code=404
            )
        before = {"title_en": hl.draft_changes.get("title_en", hl.title_en), "version": hl.version}
        if "image_id" in data:
            validate_public_image(hospital, data["image_id"])
            hl.image_id = data["image_id"]
        if "department_id" in data:
            dept_id = data["department_id"]
            if dept_id is None:
                hl.department = None
            else:
                dept = Department.objects.filter(
                    id=dept_id, hospital=hospital, is_active=True
                ).first()
                if dept is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND", message="Department was not found.", status_code=404
                    )
                hl.department = dept
        if "service_id" in data:
            svc_id = data["service_id"]
            if svc_id is None:
                hl.service = None
            else:
                svc = hospital_services(hospital).filter(id=svc_id).first()
                if svc is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND", message="ServiceCatalog item was not found.", status_code=404
                    )
                hl.service = svc
        for field in (
            "translations",
            "title_en",
            "title_te",
            "description_en",
            "description_te",
            "category_label",
            "icon_key",
            "is_featured",
            "display_order",
        ):
            if field in data:
                setattr(hl, field, data[field])
        if hl.status == WebsiteContentStatus.PUBLISHED:
            changes = {
                ("department_id" if key == "department_id" else "service_id" if key == "service_id" else key):
                (str(value) if key in ("department_id", "service_id", "image_id") and value is not None else value)
                for key, value in data.items()
            }
            hl.refresh_from_db()
            hl.draft_changes = {**hl.draft_changes, **changes}
        hl.version += 1
        hl.updated_by = request.user
        hl.save()
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=_role_code_for_request(request),
            action="web.service.updated",
            module_code="FR-WEB",
            resource_type="WebsiteServiceHighlight",
            resource_id=hl.id,
            outcome=AuditOutcome.SUCCESS,
            before_snapshot=before,
            after_snapshot={"slug": hl.slug, "title_en": hl.draft_changes.get("title_en", hl.title_en),
                "version": hl.version, "changed_fields": sorted(data)},
        )
    return WebsiteServiceHighlight.objects.select_related("department", "service").get(
        id=hl.id
    )


def publish_website_service(
    request, highlight_id_raw: str, action: str
) -> tuple[WebsiteServiceHighlight, bool]:
    hospital = resolve_hospital(request)
    hl_uuid = parse_uuid_or_404(highlight_id_raw, "WebsiteServiceHighlight")
    preview = WebsiteServiceHighlight.objects.filter(
        id=hl_uuid, hospital=hospital
    ).first()
    if preview is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Website service was not found.", status_code=404
        )

    def _work() -> tuple[int, dict[str, Any]]:
        now = timezone.now()
        hl = (
            WebsiteServiceHighlight.objects.select_for_update(of=("self",))
            .select_related("department", "service")
            .filter(id=hl_uuid, hospital=hospital)
            .get()
        )
        if action == "publish":
            for field, value in hl.draft_changes.items():
                setattr(hl, field, value)
            hl.draft_changes = {}
            validate_public_image(hospital, hl.image_id)
            # Staged master links must be checked against the same hospital.
            if hl.department_id and not Department.objects.filter(
                id=hl.department_id, hospital=hospital, is_active=True
            ).exists():
                raise NextCareApiError(
                    code="INACTIVE_MASTER_LINK", message="Department is no longer active.", status_code=409
                )
            if hl.service_id and not hospital_services(hospital).filter(id=hl.service_id).exists():
                raise NextCareApiError(
                    code="INACTIVE_MASTER_LINK", message="Service is no longer active.", status_code=409
                )
            if (hl.department and not hl.department.is_active) or (
                hl.service and not hl.service.is_active
            ):
                raise NextCareApiError(
                    code="INACTIVE_MASTER_LINK",
                    message="Cannot publish service highlight linked to an inactive master record.",
                    status_code=409,
                )
            hl.status = WebsiteContentStatus.PUBLISHED
            hl.published_at = now
            hl.published_by = request.user
        elif action == "unpublish":
            for field, value in hl.draft_changes.items():
                setattr(hl, field, value)
            hl.draft_changes = {}
            hl.status = WebsiteContentStatus.DRAFT
            hl.published_at = None
            hl.published_by = None
        else:
            hl.status = WebsiteContentStatus.ARCHIVED
        hl.version += 1
        hl.updated_by = request.user
        hl.save()
        if action == "publish":
            from .revisions import snapshot
            snapshot(hl, hl.version)
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=_role_code_for_request(request),
            action=f"web.service.{action}",
            module_code="FR-WEB",
            resource_type="WebsiteServiceHighlight",
            resource_id=hl.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"slug": hl.slug, "status": hl.status},
        )
        return 200, {"highlight_id": str(hl.id)}

    _, body, replayed = execute_idempotent_operation(
        scope=f"FR-WEB:service:publish:{hl_uuid}",
        actor_user=request.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload={"highlight_id": str(hl_uuid), "action": action},
        work_fn=_work,
    )
    return (
        WebsiteServiceHighlight.objects.select_related("department", "service").get(
            id=body["highlight_id"]
        ),
        replayed,
    )


def get_or_init_website_settings(request) -> WebsiteSettings:
    hospital = resolve_hospital(request)
    settings_obj, _ = WebsiteSettings.objects.select_related("hospital").get_or_create(
        hospital=hospital,
        defaults={
            "copyright_text": hospital.hospital_name,
            "updated_by": request.user,
        },
    )
    return settings_obj


def update_website_settings(request, data: dict[str, Any]) -> WebsiteSettings:
    hospital = resolve_hospital(request)
    now = timezone.now()
    with transaction.atomic():
        settings_obj, _ = WebsiteSettings.objects.select_for_update().get_or_create(
            hospital=hospital,
            defaults={"copyright_text": hospital.hospital_name, "updated_by": request.user},
        )
        editable_fields = (
            "hero_primary_cta_label_en",
            "hero_primary_cta_label_te",
            "hero_secondary_cta_label_en",
            "hero_secondary_cta_label_te",
            "consultation_hours_en",
            "consultation_hours_te",
            "directions_note_en",
            "directions_note_te",
            "directions_url",
            "emergency_banner_en",
            "emergency_banner_te",
            "copyright_text",
            "public_enquiries_enabled",
            "public_appointment_requests_enabled",
        )
        changes = {field: data[field] for field in editable_fields if field in data}
        if settings_obj.status == WebsiteContentStatus.PUBLISHED:
            settings_obj.draft_changes = {**settings_obj.draft_changes, **changes}
        else:
            for field, value in changes.items():
                setattr(settings_obj, field, value)
        if "status" in data:
            if data["status"] == WebsiteContentStatus.PUBLISHED:
                for field, value in settings_obj.draft_changes.items():
                    setattr(settings_obj, field, value)
                settings_obj.draft_changes = {}
            elif settings_obj.status == WebsiteContentStatus.PUBLISHED:
                for field, value in settings_obj.draft_changes.items():
                    setattr(settings_obj, field, value)
                settings_obj.draft_changes = {}
            settings_obj.status = data["status"]
            if data["status"] == WebsiteContentStatus.PUBLISHED:
                settings_obj.published_at = now
                settings_obj.published_by = request.user
        settings_obj.version += 1
        settings_obj.updated_by = request.user
        settings_obj.save()
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=_role_code_for_request(request),
            action="web.settings.updated",
            module_code="FR-WEB",
            resource_type="WebsiteSettings",
            resource_id=settings_obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "status": settings_obj.status,
                "public_enquiries_enabled": settings_obj.public_enquiries_enabled,
                "public_appointment_requests_enabled": settings_obj.public_appointment_requests_enabled,
                "version": settings_obj.version,
            },
        )
    return WebsiteSettings.objects.select_related("hospital").get(id=settings_obj.id)


def list_admin_enquiries(request, *, status_filter: str | None = None):
    hospital = resolve_hospital(request)
    qs = PublicEnquiry.objects.select_related("department", "assigned_to").filter(
        hospital=hospital
    )
    if status_filter:
        qs = qs.filter(status=status_filter.strip())
    return qs.order_by("-created_at")


def update_admin_enquiry(
    request, enquiry_id_raw: str, data: dict[str, Any]
) -> PublicEnquiry:
    hospital = resolve_hospital(request)
    enq_uuid = parse_uuid_or_404(enquiry_id_raw, "PublicEnquiry")
    now = timezone.now()
    with transaction.atomic():
        enq = (
            PublicEnquiry.objects.select_for_update()
            .filter(id=enq_uuid, hospital=hospital)
            .first()
        )
        if enq is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Enquiry was not found.", status_code=404
            )
        if "assigned_to_id" in data:
            uid = data["assigned_to_id"]
            if uid is None:
                enq.assigned_to = None
            else:
                assignee = User.objects.filter(
                    id=uid, is_active=True, account_state=AccountState.ACTIVE
                ).first()
                if assignee is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Assigned staff user was not found or inactive.",
                        status_code=404,
                    )
                enq.assigned_to = assignee
        new_status = data["status"]
        enq.status = new_status
        if data.get("resolution_notes"):
            enq.resolution_notes = data["resolution_notes"]
        if new_status in (EnquiryStatus.RESOLVED, EnquiryStatus.CLOSED, EnquiryStatus.SPAM_REJECTED):
            enq.resolved_at = now
            enq.resolved_by = request.user
        enq.save()
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=_role_code_for_request(request),
            action="web.enquiry.updated",
            module_code="FR-WEB",
            resource_type="PublicEnquiry",
            resource_id=enq.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"enquiry_number": enq.enquiry_number, "status": enq.status},
        )
    return PublicEnquiry.objects.select_related("department", "assigned_to").get(id=enq.id)


def list_admin_appointment_requests(request, *, status_filter: str | None = None):
    hospital = resolve_hospital(request)
    qs = PublicAppointmentRequest.objects.select_related(
        "department", "doctor", "doctor__user", "handled_by", "converted_appointment"
    ).filter(hospital=hospital)
    if status_filter:
        qs = qs.filter(status=status_filter.strip())
    return qs.order_by("-requested_at", "-created_at")


def decide_admin_appointment_request(
    request, req_id_raw: str, data: dict[str, Any]
) -> tuple[PublicAppointmentRequest, bool]:
    hospital = resolve_hospital(request)
    req_uuid = parse_uuid_or_404(req_id_raw, "PublicAppointmentRequest")
    preview = PublicAppointmentRequest.objects.filter(
        id=req_uuid, hospital=hospital
    ).first()
    if preview is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Website appointment request was not found.",
            status_code=404,
        )

    def _work() -> tuple[int, dict[str, Any]]:
        now = timezone.now()
        req_obj = (
            PublicAppointmentRequest.objects.select_for_update()
            .filter(id=req_uuid, hospital=hospital)
            .get()
        )
        decision = data["decision"]
        if req_obj.status == PublicAppointmentRequestStatus.CONVERTED and (
            decision != PublicAppointmentRequestStatus.CONVERTED
            or str(data.get("converted_appointment_id")) != str(req_obj.converted_appointment_id)
        ):
            raise NextCareApiError(
                code="INVALID_REQUEST_STATE",
                message="A converted request cannot be reopened or linked to another appointment.",
                status_code=409,
            )
        if decision == PublicAppointmentRequestStatus.CONVERTED:
            appt_id = data.get("converted_appointment_id")
            if not appt_id:
                raise NextCareApiError(
                    code="CONVERTED_APPOINTMENT_REQUIRED",
                    message="converted_appointment_id is required when marking a website request as converted.",
                    status_code=422,
                )
            appt = Appointment.objects.select_for_update(of=("self",)).select_related("department").filter(
                id=appt_id, department__hospital=hospital
            ).first()
            if appt is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Linked Appointment was not found for this hospital.",
                    status_code=404,
                )
            if appt.status in (AppointmentStatus.CANCELLED, AppointmentStatus.REJECTED, AppointmentStatus.NO_SHOW):
                raise NextCareApiError(
                    code="INVALID_APPOINTMENT_STATE",
                    message="Cannot link website request to a cancelled, rejected or missed appointment.",
                    status_code=409,
                )
            if (
                appt.department_id != req_obj.department_id
                or (req_obj.doctor_id and appt.doctor_id != req_obj.doctor_id)
                or PublicAppointmentRequest.objects.filter(converted_appointment=appt)
                .exclude(pk=req_obj.pk).exists()
            ):
                raise NextCareApiError(
                    code="APPOINTMENT_LINK_CONFLICT",
                    message="Appointment must match the requested department and doctor and be unlinked.",
                    status_code=409,
                )
            req_obj.converted_appointment = appt

        req_obj.status = decision
        req_obj.handled_by = request.user
        req_obj.handled_at = now
        req_obj.handling_notes = data.get("handling_notes", "")[:300]
        req_obj.save()

        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=_role_code_for_request(request),
            action=f"web.appointment_request.{decision}",
            module_code="FR-WEB",
            resource_type="PublicAppointmentRequest",
            resource_id=req_obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "request_number": req_obj.request_number,
                "status": req_obj.status,
                "converted_appointment_id": (
                    str(req_obj.converted_appointment_id)
                    if req_obj.converted_appointment_id
                    else None
                ),
            },
        )
        return 200, {"request_id": str(req_obj.id)}

    _, body, replayed = execute_idempotent_operation(
        scope=f"FR-WEB:apt_req:decide:{req_uuid}",
        actor_user=request.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload={"request_id": str(req_uuid), **data},
        work_fn=_work,
    )
    return (
        PublicAppointmentRequest.objects.select_related(
            "department", "doctor", "doctor__user", "handled_by", "converted_appointment"
        ).get(id=body["request_id"]),
        replayed,
    )
