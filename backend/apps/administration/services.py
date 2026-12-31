import re
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError

from .models import (
    Department,
    DepartmentSpecialization,
    DocumentNumberSequence,
    HospitalProfile,
    ServiceCatalog,
    Specialization,
    Tariff,
)

IST_ZONE = ZoneInfo("Asia/Kolkata")
YEAR_PREFIX_RE = re.compile(r"^(\d{4})\b")

DEFAULT_SEQUENCE_PREFIXES = {
    "UHID": "NC",
    "APPOINTMENT": "APT",
    "QUEUE_TOKEN": "Q",
    "ENCOUNTER": "ENC",
    "LAB_ORDER": "LAB",
    "PRESCRIPTION": "RX",
    "INVOICE": "INV",
    "PAYMENT": "PAY",
    "RECEIPT": "RCP",
    "NURSING_ASSESSMENT": "NUR",
    "REFUND": "RFD",
    "RESCHEDULE_REQUEST": "RREQ",
    "PORTAL_FEEDBACK": "PFBK",
    "MATERNITY_EPISODE": "MAT",
    "MATERNITY_DELIVERY": "MATDEL",
    "MATERNITY_NEWBORN": "NB",
    "MATERNITY_POSTNATAL": "MATPN",
    "WEBSITE_ENQUIRY": "WEQ",
    "WEBSITE_APPT_REQUEST": "WAR",
    "MRD_RECORD": "MRD",
    "MRD_DOCUMENT": "MRDOC",
    "MRD_REQUEST": "MRR",
    "MRD_COMPLETENESS": "MRDCK",
    "MRD_AMENDMENT": "MRDA",
    "MRD_MORTUARY_CLEARANCE": "MRDMC",
    "RURAL_CAMP": "CAMP",
    "RURAL_CAMP_REG": "CRG",
    "RURAL_REFERRAL": "RREF",
    "RURAL_CONCESSION": "RCON",
    "RURAL_TELEMED": "RTEL",
    "RURAL_SYNC_BATCH": "RSB",
    "TELEMEDICINE_SESSION": "TEL",
    "INS_POLICY": "POL",
    "INS_ELIGIBILITY": "ELG",
    "INS_PREAUTH": "PAUTH",
    "INS_CLAIM": "CLM",
    "INS_CLAIM_DOC": "CLMDOC",
    "INS_SETTLEMENT": "INSSET",
    "GOV_BENEFICIARY": "GOVBEN",
    "GOV_AUTH": "GOVAUTH",
    "GOV_CLAIM": "GOVCLM",
    "GOV_CLAIM_DOC": "GOVDOC",
    "GOV_SETTLEMENT": "GOVSET",
    "COM_DISPATCH": "COMDSP",
    "COM_ANNOUNCEMENT": "ANN",
    "QLT_GRIEVANCE": "GRV",
    "QLT_INCIDENT": "INC",
    "QLT_INFECTION": "INF",
    "QLT_CAPA": "CAPA",
    "QLT_AUDIT_RUN": "QAUD",
    "RPT_EXPORT": "RPTEXP",
    "INV_MOV": "INVMOV",
    "INV_RES": "INVRES",
    "INV_REQ": "INVREQ",
    "INV_TRF": "INVTRF",
    "INV_RET": "INVRET",
    "INV_VER": "INVVER",
    "INV_ADJ": "INVADJ",
    "PRO_REQ": "PRQ",
    "PRO_RFQ": "RFQ",
    "PRO_PO": "PO",
    "PRO_GRN": "GRN",
    "PRO_RET": "PRET",
    "PRO_AP": "PROAP",
}


def current_indian_financial_year(at: datetime | None = None) -> str:
    """Compute Indian financial year label (Apr-Mar) in Asia/Kolkata, e.g. '2026-27'."""
    reference = (at or timezone.now()).astimezone(IST_ZONE)
    start_year = reference.year if reference.month >= 4 else reference.year - 1
    end_year_short = (start_year + 1) % 100
    return f"{start_year}-{end_year_short:02d}"


def year_segment_from_fy(financial_year: str, *, at: datetime | None = None) -> str:
    """Return 4-digit year segment from FY string (e.g. '2026-27' -> '2026')."""
    match = YEAR_PREFIX_RE.match((financial_year or "").strip())
    if match:
        return match.group(1)
    return str((at or timezone.now()).astimezone(IST_ZONE).year)


def format_sequence_number(
    *, prefix: str, financial_year: str, value: int, padding_length: int
) -> str:
    year_seg = year_segment_from_fy(financial_year)
    return f"{prefix}-{year_seg}-{value:0{padding_length}d}"


def allocate_sequence_number(
    document_type: str,
    *,
    financial_year: str | None = None,
    default_prefix: str | None = None,
    default_padding: int = 6,
) -> tuple[str, DocumentNumberSequence, int]:
    """Atomically increment and return (formatted_number, sequence_row, value).

    Uses PostgreSQL SELECT FOR UPDATE inside transaction.atomic() so concurrent
    allocators serialize safely without duplicate or out-of-order numbers, and
    rolls back cleanly if the enclosing transaction aborts before commit.
    """
    normalized_type = (document_type or "").strip().upper()
    if not normalized_type:
        raise ValueError("document_type must be non-empty.")

    fy = (
        financial_year
        if financial_year is not None
        else current_indian_financial_year()
    )
    prefix = default_prefix or DEFAULT_SEQUENCE_PREFIXES.get(
        normalized_type, normalized_type[:8]
    )

    with transaction.atomic():
        seq = (
            DocumentNumberSequence.objects.select_for_update()
            .filter(document_type=normalized_type, financial_year=fy)
            .first()
        )
        if seq is None:
            try:
                with transaction.atomic():
                    seq = DocumentNumberSequence.objects.create(
                        document_type=normalized_type,
                        prefix=prefix,
                        financial_year=fy,
                        current_value=0,
                        padding_length=default_padding,
                    )
            except IntegrityError:
                pass
            seq = DocumentNumberSequence.objects.select_for_update().get(
                document_type=normalized_type, financial_year=fy
            )

        next_val = seq.current_value + 1
        seq.current_value = next_val
        seq.save(update_fields=["current_value", "updated_at"])
        formatted = format_sequence_number(
            prefix=seq.prefix,
            financial_year=seq.financial_year,
            value=next_val,
            padding_length=seq.padding_length,
        )
        return formatted, seq, next_val


def allocate_uhid(*, at: datetime | None = None) -> str:
    """Allocate a permanent unique synthetic UHID (`NC-YYYY-NNNNNN`) via PG lock.

    Authoritative allocator contract for FR-PAT registration (`P01-B-CP01`):
    - Returns strings formatted as `NC-2026-001001` (POL-01 dev default).
    - Never derived from patient PII (name, DOB, mobile).
    - Must be invoked inside the registration `transaction.atomic()` block.
    """
    fy = current_indian_financial_year(at)
    formatted, _, _ = allocate_sequence_number(
        "UHID",
        financial_year=fy,
        default_prefix="NC",
        default_padding=6,
    )
    return formatted


def resolve_active_tariff(
    *,
    service_code: str,
    payer_category: str = "SELF_PAY",
    at: datetime | None = None,
) -> Tariff:
    """Resolve active authoritative INR Tariff for a service_code and payer_category.

    Explicit unit_price == 0.00 is valid (free service); missing/inactive/expired
    configuration fails closed with 422 TARIFF_NOT_CONFIGURED / INVALID_TARIFF_CONFIG.
    """
    normalized_code = (service_code or "").strip()
    if not normalized_code:
        raise ValidationError({"service_code": "service_code is required."})

    normalized_payer = (payer_category or "SELF_PAY").strip() or "SELF_PAY"
    lookup_time = at or timezone.now()

    service = ServiceCatalog.objects.filter(service_code=normalized_code).first()
    if service is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message=f"Service '{normalized_code}' was not found.",
            status_code=404,
            details={"service_code": normalized_code},
        )
    if not service.is_active:
        raise NextCareApiError(
            code="INVALID_TARIFF_CONFIG",
            message=f"Service '{normalized_code}' is inactive.",
            status_code=422,
            details={
                "service_code": normalized_code,
                "payer_category": normalized_payer,
            },
        )

    tariff = (
        Tariff.objects.select_related("service")
        .filter(
            service=service,
            payer_category=normalized_payer,
            is_active=True,
            effective_from__lte=lookup_time,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=lookup_time))
        .order_by("-effective_from", "-updated_at")
        .first()
    )
    if tariff is None:
        raise NextCareApiError(
            code="TARIFF_NOT_CONFIGURED",
            message=(
                f"No active tariff exists for service_code '{normalized_code}' "
                f"under payer_category '{normalized_payer}'."
            ),
            status_code=422,
            details={
                "service_code": normalized_code,
                "payer_category": normalized_payer,
            },
        )
    if tariff.unit_price < Decimal("0.00"):
        raise NextCareApiError(
            code="INVALID_TARIFF_CONFIG",
            message=f"Tariff for service_code '{normalized_code}' is invalid.",
            status_code=422,
            details={
                "service_code": normalized_code,
                "payer_category": normalized_payer,
            },
        )
    return tariff


def department_snapshot(dept: Department) -> dict:
    spec_ids = sorted(
        str(sid)
        for sid in DepartmentSpecialization.objects.filter(department=dept).values_list(
            "specialization_id", flat=True
        )
    )
    return {
        "id": str(dept.id),
        "code": dept.code,
        "name": dept.name,
        "is_clinical": dept.is_clinical,
        "allows_appointments": dept.allows_appointments,
        "specialization_ids": spec_ids,
        "is_active": dept.is_active,
    }


def specialization_snapshot(spec: Specialization) -> dict:
    return {
        "id": str(spec.id),
        "code": spec.code,
        "name": spec.name,
        "is_active": spec.is_active,
    }


def service_snapshot(svc: ServiceCatalog) -> dict:
    return {
        "id": str(svc.id),
        "service_code": svc.service_code,
        "name": svc.name,
        "service_category": svc.service_category,
        "department_id": str(svc.department_id) if svc.department_id else None,
        "tax_code": svc.tax_code,
        "is_active": svc.is_active,
    }


def tariff_snapshot(tariff: Tariff) -> dict:
    return {
        "id": str(tariff.id),
        "service_id": str(tariff.service_id),
        "service_code": tariff.service.service_code,
        "payer_category": tariff.payer_category,
        "unit_price": format(tariff.unit_price, ".2f"),
        "currency": "INR",
        "effective_from": tariff.effective_from.isoformat(),
        "effective_to": tariff.effective_to.isoformat() if tariff.effective_to else None,
        "is_active": tariff.is_active,
    }


def sequence_snapshot(seq: DocumentNumberSequence) -> dict:
    return {
        "id": str(seq.id),
        "document_type": seq.document_type,
        "prefix": seq.prefix,
        "financial_year": seq.financial_year,
        "current_value": seq.current_value,
        "padding_length": seq.padding_length,
    }


def hospital_profile_snapshot(profile: HospitalProfile) -> dict:
    return {
        "id": str(profile.id),
        "hospital_code": profile.hospital_code,
        "hospital_name": profile.hospital_name,
        "registration_number": profile.registration_number,
        "address_line": profile.address_line,
        "district": profile.district,
        "state": profile.state,
        "pin_code": profile.pin_code,
        "contact_number": profile.contact_number,
        "emergency_number": profile.emergency_number,
        "email": profile.email,
        "website": profile.website,
        "tax_registration": profile.tax_registration,
        "timezone_name": profile.timezone_name,
    }


def _active_hospital() -> HospitalProfile:
    hospital = (
        HospitalProfile.objects.filter(is_active=True)
        .order_by("created_at")
        .first()
    )
    if hospital is None:
        raise ValidationError(
            {"hospital": "Active HospitalProfile record must exist before creating departments."}
        )
    return hospital


def active_hospital_for_grant(grant) -> HospitalProfile:
    """Resolve the active hospital from the authorized grant, failing closed if ambiguous."""
    if grant is None:
        raise NextCareApiError(
            code="HOSPITAL_SCOPE_REQUIRED",
            message="A hospital-scoped Administration grant is required.",
            status_code=403,
        )

    department = getattr(getattr(grant, "user_role", None), "department", None)
    if department is not None:
        hospital_id = department.hospital_id
    else:
        active_hospital_ids = list(
            HospitalProfile.objects.filter(is_active=True)
            .order_by("created_at")
            .values_list("id", flat=True)[:2]
        )
        if len(active_hospital_ids) != 1:
            raise NextCareApiError(
                code="HOSPITAL_SCOPE_UNRESOLVED",
                message="The active hospital scope could not be resolved.",
                status_code=403,
            )
        hospital_id = active_hospital_ids[0]

    hospital = HospitalProfile.objects.filter(id=hospital_id, is_active=True).first()
    if hospital is None:
        raise ValidationError(
            {"hospital": "No active HospitalProfile exists for the authorized grant."}
        )
    return hospital


def update_hospital_profile(*, request, hospital: HospitalProfile, validated_data: dict) -> HospitalProfile:
    actor = request.user
    with transaction.atomic():
        locked = HospitalProfile.objects.select_for_update().get(id=hospital.id)
        before = hospital_profile_snapshot(locked)
        for field_name, value in validated_data.items():
            setattr(locked, field_name, value)
        locked.updated_by_id = actor.id
        locked.full_clean()
        locked.save()
        after = hospital_profile_snapshot(locked)
        record_audit_event(
            request=request,
            actor_user=actor,
            action="adm.hospital_profile.updated",
            module_code="FR-ADM",
            resource_type="HospitalProfile",
            resource_id=locked.id,
            before_snapshot=before,
            after_snapshot=after,
        )
    return locked


def _sync_department_specializations(
    dept: Department, specialization_ids: list | None
) -> None:
    if specialization_ids is None:
        return
    unique_ids = list(dict.fromkeys(specialization_ids))
    specs = {
        spec.id: spec
        for spec in Specialization.objects.select_for_update().filter(id__in=unique_ids, is_active=True).order_by("id")
    }
    missing = [str(sid) for sid in unique_ids if sid not in specs]
    if missing:
        raise ValidationError(
            {"specialization_ids": f"Unknown or inactive specializations: {', '.join(missing)}"}
        )
    DepartmentSpecialization.objects.filter(department=dept).exclude(
        specialization_id__in=unique_ids
    ).delete()
    existing = set(
        DepartmentSpecialization.objects.filter(department=dept).values_list(
            "specialization_id", flat=True
        )
    )
    for sid in unique_ids:
        if sid not in existing:
            DepartmentSpecialization.objects.create(
                department=dept, specialization=specs[sid]
            )


def create_department(*, request, validated_data: dict) -> Department:
    actor = request.user
    specialization_ids = validated_data.pop("specialization_ids", None)
    with transaction.atomic():
        if Department.objects.filter(code=validated_data["code"]).exists():
            raise ValidationError({"code": "Department with this code already exists."})
        dept = Department(
            hospital=active_hospital_for_grant(getattr(request, "active_grant", None)),
            created_by_id=actor.id,
            updated_by_id=actor.id,
            **validated_data,
        )
        dept.full_clean()
        dept.save()
        _sync_department_specializations(dept, specialization_ids)
        record_audit_event(
            request=request,
            actor_user=actor,
            action="adm.department.created",
            module_code="FR-ADM",
            resource_type="Department",
            resource_id=dept.id,
            after_snapshot=department_snapshot(dept),
        )
    return dept


def update_department(*, request, dept: Department, validated_data: dict) -> Department:
    actor = request.user
    specialization_ids = validated_data.pop("specialization_ids", None)
    with transaction.atomic():
        locked = Department.objects.select_for_update().get(id=dept.id)
        if validated_data.get("is_active") is False and locked.is_active:
            from apps.beds.models import Ward
            from apps.appointments.models import DoctorSchedule
            from apps.iam.models import UserRole
            if (Ward.objects.filter(department=locked, is_active=True).exists()
                or DoctorSchedule.objects.filter(department=locked, is_active=True).exists()
                or UserRole.objects.filter(department=locked, is_active=True).exists()
                or locked.doctor_profiles.filter(is_available_for_booking=True).exists()
                or ServiceCatalog.objects.filter(Q(department=locked) | Q(departments=locked), is_active=True).exists()):
                raise ValidationError({"is_active": "Deactivate or reassign active wards, schedules, roles, booking profiles and services first."})
        before = department_snapshot(locked)
        for field_name in ("name", "is_clinical", "allows_appointments", "is_active"):
            if field_name in validated_data:
                setattr(locked, field_name, validated_data[field_name])
        locked.updated_by_id = actor.id
        locked.full_clean()
        locked.save()
        _sync_department_specializations(locked, specialization_ids)
        after = department_snapshot(locked)
        record_audit_event(
            request=request,
            actor_user=actor,
            action="adm.department.updated",
            module_code="FR-ADM",
            resource_type="Department",
            resource_id=locked.id,
            before_snapshot=before,
            after_snapshot=after,
        )
    return locked


def create_specialization(*, request, validated_data: dict) -> Specialization:
    actor = request.user
    with transaction.atomic():
        if Specialization.objects.filter(code=validated_data["code"]).exists():
            raise ValidationError({"code": "Specialization with this code already exists."})
        spec = Specialization(
            created_by_id=actor.id,
            updated_by_id=actor.id,
            **validated_data,
        )
        spec.full_clean()
        spec.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="adm.specialization.created",
            module_code="FR-ADM",
            resource_type="Specialization",
            resource_id=spec.id,
            after_snapshot=specialization_snapshot(spec),
        )
    return spec


def update_specialization(*, request, specialization_id, validated_data: dict) -> Specialization:
    actor = request.user
    with transaction.atomic():
        spec = Specialization.objects.select_for_update().get(id=specialization_id)
        if validated_data.get("is_active") is False and spec.is_active:
            if (spec.department_links.filter(department__is_active=True).exists()
                or spec.doctor_profiles.filter(is_available_for_booking=True).exists()):
                raise ValidationError({"is_active": "Reassign active departments and booking profiles before deactivating this specialization."})
        before = specialization_snapshot(spec)
        for field, value in validated_data.items():
            setattr(spec, field, value)
        spec.updated_by_id = actor.id
        spec.full_clean()
        spec.save(update_fields=[*validated_data.keys(), "updated_by_id", "updated_at"])
        record_audit_event(
            request=request, actor_user=actor, action="adm.specialization.updated",
            module_code="FR-ADM", resource_type="Specialization", resource_id=spec.id,
            before_snapshot=before, after_snapshot=specialization_snapshot(spec),
        )
    return spec


def scoped_service_catalog(grant):
    from django.db.models import Exists, OuterRef
    hospital = active_hospital_for_grant(grant)
    links = Department.objects.filter(catalog_services__id=OuterRef("pk"))
    other = links.exclude(hospital=hospital)
    qs = ServiceCatalog.objects.annotate(_other=Exists(other), _linked=Exists(links)).filter(_other=False)
    qs = qs.filter(Q(department__hospital=hospital) | Q(department__isnull=True, _linked=True))
    if HospitalProfile.objects.filter(is_active=True).count() == 1:
        qs = ServiceCatalog.objects.annotate(_other=Exists(other), _linked=Exists(links)).filter(_other=False).filter(
            Q(department__hospital=hospital) | Q(department__isnull=True))
    return qs


def _assert_service_departments(departments, grant):
    hospital = active_hospital_for_grant(grant)
    ids = {d.id for d in departments}
    active_ids = set(Department.objects.select_for_update().filter(
        id__in=ids, hospital=hospital, is_active=True
    ).order_by("id").values_list("id", flat=True))
    if active_ids != ids:
        raise ValidationError({"department_ids": "Use active departments in the current hospital."})


def create_service(*, request, validated_data: dict) -> ServiceCatalog:
    actor = request.user
    department_id = validated_data.pop("department_id", None)
    department_ids = validated_data.pop("department_ids", [])
    department = None
    if department_id is not None:
        department = Department.objects.filter(id=department_id).first()
        if department is None:
            raise ValidationError({"department_id": "Referenced department does not exist."})
    with transaction.atomic():
        if ServiceCatalog.objects.filter(
            service_code=validated_data["service_code"]
        ).exists():
            raise ValidationError(
                {"service_code": "Service with this service_code already exists."}
            )
        svc = ServiceCatalog(
            department=department,
            created_by_id=actor.id,
            updated_by_id=actor.id,
            **validated_data,
        )
        svc.full_clean()
        svc.save()
        departments = list(Department.objects.filter(id__in=department_ids))
        if len(departments) != len(set(department_ids)):
            raise ValidationError({"department_ids": "One or more referenced departments do not exist."})
        if department is not None and department not in departments:
            departments.append(department)
        _assert_service_departments(departments, getattr(request, "active_grant", None))
        svc.departments.set(departments)
        record_audit_event(
            request=request,
            actor_user=actor,
            action="adm.service_catalog.created",
            module_code="FR-ADM",
            resource_type="ServiceCatalog",
            resource_id=svc.id,
            after_snapshot=service_snapshot(svc),
        )
    return svc


def update_service(*, request, svc: ServiceCatalog, validated_data: dict) -> ServiceCatalog:
    actor = request.user
    with transaction.atomic():
        locked = ServiceCatalog.objects.select_for_update().get(id=svc.id)
        if not scoped_service_catalog(getattr(request, "active_grant", None)).filter(id=locked.id).exists():
            raise ValidationError({"service": "Service is outside the active hospital."})
        before = service_snapshot(locked)
        primary_supplied = "department_id" in validated_data
        links_supplied = "department_ids" in validated_data
        if primary_supplied or links_supplied:
            old_primary = locked.department
            primary = old_primary
            departments = list(locked.departments.all())
            if primary_supplied:
                dept_id = validated_data.pop("department_id")
                primary = Department.objects.filter(id=dept_id).first() if dept_id else None
                if dept_id and primary is None:
                    raise ValidationError({"department_id": "Referenced department does not exist."})
            if links_supplied:
                department_ids = validated_data.pop("department_ids")
                departments = list(Department.objects.filter(id__in=department_ids).order_by("id"))
                if len(departments) != len(set(department_ids)):
                    raise ValidationError({"department_ids": "One or more referenced departments do not exist."})
                if not primary_supplied and primary not in departments:
                    primary = departments[0] if departments else None
            elif primary_supplied:
                departments = [d for d in departments if d != old_primary]
            if primary is not None and primary not in departments:
                departments.append(primary)
            _assert_service_departments(departments, getattr(request, "active_grant", None))
            locked.department = primary
            locked.departments.set(departments)
        for field_name in ("name", "service_category", "tax_code", "is_active"):
            if field_name in validated_data:
                setattr(locked, field_name, validated_data[field_name])
        locked.updated_by_id = actor.id
        locked.full_clean()
        locked.save()
        after = service_snapshot(locked)
        record_audit_event(
            request=request,
            actor_user=actor,
            action="adm.service_catalog.updated",
            module_code="FR-ADM",
            resource_type="ServiceCatalog",
            resource_id=locked.id,
            before_snapshot=before,
            after_snapshot=after,
        )
    return locked


def _assert_tariff_period_available(*, service, payer_category, start, end, exclude_id=None):
    overlapping = Tariff.objects.filter(service=service, payer_category=payer_category,
        is_active=True).filter(Q(effective_to__isnull=True) | Q(effective_to__gt=start))
    if end is not None:
        overlapping = overlapping.filter(effective_from__lt=end)
    if exclude_id:
        overlapping = overlapping.exclude(id=exclude_id)
    if overlapping.exists():
        raise ValidationError({"effective_from": "An active tariff already covers this period."})


def create_tariff(*, request, validated_data: dict) -> Tariff:
    actor = request.user
    service_id = validated_data.pop("service_id")
    service = ServiceCatalog.objects.filter(id=service_id).first()
    if service is None or not scoped_service_catalog(getattr(request, "active_grant", None)).filter(id=service.id).exists():
        raise ValidationError({"service_id": "Referenced service is outside the active hospital or does not exist."})

    effective_from = validated_data["effective_from"]
    effective_to = validated_data.get("effective_to")
    if effective_to is not None and effective_to <= effective_from:
        raise ValidationError(
            {"effective_to": "effective_to must be later than effective_from."}
        )

    with transaction.atomic():
        service = ServiceCatalog.objects.select_for_update().get(id=service.id)
        if validated_data.get("is_active", True):
            _assert_tariff_period_available(service=service, payer_category=validated_data.get("payer_category", "SELF_PAY"),
                start=effective_from, end=effective_to)
        tariff = Tariff(
            service=service,
            created_by_id=actor.id,
            updated_by_id=actor.id,
            **validated_data,
        )
        tariff.full_clean()
        tariff.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="adm.tariff.created",
            module_code="FR-ADM",
            resource_type="Tariff",
            resource_id=tariff.id,
            after_snapshot=tariff_snapshot(tariff),
        )
    return tariff


def update_tariff(*, request, tariff: Tariff, validated_data: dict) -> Tariff:
    actor = request.user
    with transaction.atomic():
        locked = (
            Tariff.objects.select_for_update()
            .select_related("service")
            .get(id=tariff.id)
        )
        ServiceCatalog.objects.select_for_update().get(id=locked.service_id)
        if locked.effective_from <= timezone.now() and any(
            field in validated_data and validated_data[field] != getattr(locked, field)
            for field in ("unit_price", "effective_from", "effective_to", "is_active")
        ):
            raise ValidationError({"tariff": "Effective tariffs are immutable. Create a revision."})
        before = tariff_snapshot(locked)
        for field_name in ("unit_price", "effective_from", "effective_to", "is_active"):
            if field_name in validated_data:
                setattr(locked, field_name, validated_data[field_name])
        if locked.effective_to is not None and locked.effective_to <= locked.effective_from:
            raise ValidationError(
                {"effective_to": "effective_to must be later than effective_from."}
            )
        if locked.is_active:
            _assert_tariff_period_available(service=locked.service, payer_category=locked.payer_category,
                start=locked.effective_from, end=locked.effective_to, exclude_id=locked.id)
        locked.updated_by_id = actor.id
        locked.full_clean()
        locked.save()
        after = tariff_snapshot(locked)
        record_audit_event(
            request=request,
            actor_user=actor,
            action="adm.tariff.updated",
            module_code="FR-ADM",
            resource_type="Tariff",
            resource_id=locked.id,
            before_snapshot=before,
            after_snapshot=after,
        )
    return locked


def create_tariff_revision(*, request, tariff: Tariff, validated_data: dict) -> Tariff:
    """Create the next time-bounded tariff version and close its predecessor.

    Billing charges retain a foreign key to the tariff used at charge time, so this
    operation never changes an already-calculated charge.
    """
    actor = request.user
    starts_at = validated_data["effective_from"]
    with transaction.atomic():
        previous = (
            Tariff.objects.select_for_update()
            .select_related("service")
            .get(id=tariff.id)
        )
        ServiceCatalog.objects.select_for_update().get(id=previous.service_id)
        if starts_at < timezone.now():
            raise ValidationError({"effective_from": "A revision cannot take effect in the past."})
        if starts_at <= previous.effective_from:
            raise ValidationError(
                {"effective_from": "The new version must start after the current version begins."}
            )
        if previous.effective_to is not None and starts_at >= previous.effective_to:
            raise ValidationError(
                {"effective_from": "The new version must start before the current version ends."}
            )

        previous_before = tariff_snapshot(previous)
        previous.effective_to = starts_at
        previous.updated_by_id = actor.id
        previous.full_clean()
        previous.save(update_fields=["effective_to", "updated_by_id", "updated_at"])

        revision = Tariff(
            service=previous.service,
            payer_category=previous.payer_category,
            unit_price=validated_data["unit_price"],
            effective_from=starts_at,
            effective_to=validated_data.get("effective_to"),
            is_active=validated_data.get("is_active", True),
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        if revision.is_active:
            _assert_tariff_period_available(service=previous.service, payer_category=previous.payer_category,
                start=starts_at, end=revision.effective_to, exclude_id=previous.id)
        revision.full_clean()
        revision.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="adm.tariff.versioned",
            module_code="FR-ADM",
            resource_type="Tariff",
            resource_id=revision.id,
            before_snapshot={"previous_tariff": previous_before},
            after_snapshot={"tariff": tariff_snapshot(revision), "supersedes": str(previous.id)},
        )
    return revision


def create_document_sequence(*, request, validated_data: dict) -> DocumentNumberSequence:
    actor = request.user
    doc_type = validated_data["document_type"].strip().upper()
    fy = validated_data.get("financial_year", "").strip()
    validated_data["document_type"] = doc_type
    validated_data["financial_year"] = fy
    with transaction.atomic():
        if DocumentNumberSequence.objects.filter(
            document_type=doc_type, financial_year=fy
        ).exists():
            raise ValidationError(
                {
                    "document_type": (
                        f"Sequence for '{doc_type}' and financial_year '{fy}' already exists."
                    )
                }
            )
        seq = DocumentNumberSequence(**validated_data)
        seq.full_clean()
        seq.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="adm.document_sequence.created",
            module_code="FR-ADM",
            resource_type="DocumentNumberSequence",
            resource_id=seq.id,
            after_snapshot=sequence_snapshot(seq),
        )
    return seq


def update_document_sequence(
    *, request, seq: DocumentNumberSequence, validated_data: dict
) -> DocumentNumberSequence:
    actor = request.user
    with transaction.atomic():
        locked = DocumentNumberSequence.objects.select_for_update().get(id=seq.id)
        before = sequence_snapshot(locked)
        for field_name in ("prefix", "padding_length"):
            if field_name in validated_data:
                setattr(locked, field_name, validated_data[field_name])
        locked.full_clean()
        locked.save()
        after = sequence_snapshot(locked)
        record_audit_event(
            request=request,
            actor_user=actor,
            action="adm.document_sequence.updated",
            module_code="FR-ADM",
            resource_type="DocumentNumberSequence",
            resource_id=locked.id,
            before_snapshot=before,
            after_snapshot=after,
        )
    return locked
