import hashlib
from datetime import date, timedelta
from typing import Any

from django.apps import apps as django_apps
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.administration.models import Department
from apps.administration.services import allocate_sequence_number
from apps.common.audit import record_audit_event
from apps.iam.models import User

from .models import (
    Designation,
    Employee,
    EmployeeDocument,
    EmployeeEmergencyContact,
    EmployeeLeaveRecord,
    EmployeeLifecycleEvent,
    EmployeePerformanceReview,
    EmployeeQualification,
    EmployeeTrainingRecord,
    EmploymentStatus,
    EmploymentType,
    LifecycleEventType,
    OnboardingRecord,
    OnboardingStatus,
    ProfessionalCredential,
    RecruitmentRecord,
    RecruitmentStatus,
    VerificationStatus,
)

MAX_HR_DOCUMENT_BYTES = 10 * 1024 * 1024  # 10 MB


def _full_clean_drf(instance) -> None:
    try:
        instance.full_clean()
    except DjangoValidationError as exc:
        if hasattr(exc, "message_dict"):
            raise ValidationError(exc.message_dict) from exc
        raise ValidationError(exc.messages) from exc

# Allowed extensions -> (expected MIME types, magic-byte prefixes)
ALLOWED_DOCUMENT_FORMATS: dict[str, tuple[set[str], tuple[bytes, ...]]] = {
    "pdf": ({"application/pdf"}, (b"%PDF-",)),
    "png": ({"image/png"}, (b"\x89PNG\r\n\x1a\n",)),
    "jpg": ({"image/jpeg"}, (b"\xff\xd8\xff",)),
    "jpeg": ({"image/jpeg"}, (b"\xff\xd8\xff",)),
    "docx": (
        {
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/zip",
            "application/octet-stream",
        },
        (b"PK\x03\x04",),
    ),
}

SEPARATION_STATUSES = {
    EmploymentStatus.RESIGNED,
    EmploymentStatus.TERMINATED,
    EmploymentStatus.RETIRED,
    EmploymentStatus.INACTIVE,
}


def _employee_snapshot(emp: Employee) -> dict[str, Any]:
    return {
        "id": str(emp.id),
        "employee_code": emp.employee_code,
        "full_name": emp.full_name,
        "department_id": str(emp.department_id),
        "designation_id": str(emp.designation_id),
        "employment_type_id": str(emp.employment_type_id),
        "employment_status": emp.employment_status,
        "is_active": emp.is_active,
        "user_id": str(emp.user_id) if emp.user_id else None,
        "doctor_profile_id": str(emp.doctor_profile_id) if emp.doctor_profile_id else None,
        "joining_date": emp.joining_date.isoformat() if emp.joining_date else None,
        "separation_date": emp.separation_date.isoformat() if emp.separation_date else None,
    }


def _sync_doctor_profile_link(employee: Employee, doctor_profile_id) -> None:
    """Keep DoctorProfile.employee_id in sync when an employee links to a clinical profile."""
    if not django_apps.is_installed("apps.appointments"):
        return
    DoctorProfile = django_apps.get_model("appointments", "DoctorProfile")
    if doctor_profile_id is None:
        DoctorProfile.objects.filter(employee_id=employee.id).update(employee_id=None)
        return
    doctor = DoctorProfile.objects.select_for_update(of=("self",)).filter(
        id=doctor_profile_id, department__hospital_id=employee.department.hospital_id,
    ).first()
    if doctor is None:
        raise ValidationError({"doctor_profile_id": "Referenced doctor profile does not exist."})
    if employee.user_id and doctor.user_id != employee.user_id:
        raise ValidationError({"doctor_profile_id": "The doctor and employee must share the same IAM identity."})
    if Employee.objects.filter(doctor_profile_id=doctor.pk).exclude(pk=employee.pk).exists():
        raise ValidationError({"doctor_profile_id": "Doctor profile already assigned."})
    if doctor.employee_id and doctor.employee_id != employee.id:
        raise ValidationError(
            {"doctor_profile_id": "Doctor profile is already linked to another employee."}
        )
    DoctorProfile.objects.filter(employee_id=employee.id).exclude(id=doctor.id).update(
        employee_id=None
    )
    if doctor.employee_id != employee.id:
        doctor.employee_id = employee.id
        doctor.save(update_fields=["employee_id", "updated_at"])


def _validate_user_link(user: User | None, *, department, exclude_employee_id=None) -> None:
    if user is None:
        return
    from django.db.models import Q

    from apps.iam.models import IdentityType

    user = User.objects.select_for_update().get(pk=user.pk)
    now = timezone.now()
    roles = user.user_roles.filter(is_active=True, valid_from__lte=now).filter(
        Q(valid_until__isnull=True) | Q(valid_until__gt=now)
    )
    if user.identity_type != IdentityType.STAFF or not roles.filter(
        department__hospital_id=department.hospital_id
    ).exists():
        raise ValidationError({"user": "An IAM staff assignment in this hospital is required."})
    qs = Employee.objects.filter(user=user)
    if exclude_employee_id is not None:
        qs = qs.exclude(id=exclude_employee_id)
    if qs.exists():
        raise ValidationError({"user": "This IAM user is already linked to another employee."})


def create_designation(*, request, validated_data: dict) -> Designation:
    actor = request.user
    with transaction.atomic():
        desig = Designation(
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        _full_clean_drf(desig)
        desig.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.designation.created",
            module_code="FR-HR",
            resource_type="Designation",
            resource_id=desig.id,
            after_snapshot={"code": desig.code, "name": desig.name},
        )
    return desig


def update_designation(*, request, designation: Designation, validated_data: dict) -> Designation:
    actor = request.user
    with transaction.atomic():
        locked = Designation.objects.select_for_update().get(id=designation.id)
        before = {"code": locked.code, "name": locked.name, "is_active": locked.is_active}
        for key, value in validated_data.items():
            setattr(locked, key, value)
        locked.updated_by_id = actor.id
        _full_clean_drf(locked)
        locked.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.designation.updated",
            module_code="FR-HR",
            resource_type="Designation",
            resource_id=locked.id,
            before_snapshot=before,
            after_snapshot={"code": locked.code, "name": locked.name, "is_active": locked.is_active},
        )
    return locked


def create_employment_type(*, request, validated_data: dict) -> EmploymentType:
    actor = request.user
    with transaction.atomic():
        emp_type = EmploymentType(
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        _full_clean_drf(emp_type)
        emp_type.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.employment_type.created",
            module_code="FR-HR",
            resource_type="EmploymentType",
            resource_id=emp_type.id,
            after_snapshot={"code": emp_type.code, "name": emp_type.name},
        )
    return emp_type


def _check_assignment_scope(employee, previous_department=None):
    """Changes to a current profile must not move historic payroll and attendance between tenants."""
    hospital_id = employee.department.hospital_id
    if previous_department and previous_department.hospital_id != hospital_id:
        raise ValidationError({"department": "A department transfer cannot change the hospital."})
    if employee.designation.department_id and employee.designation.department.hospital_id != hospital_id:
        raise ValidationError({"designation": "Select a designation within this hospital."})
    if employee.reporting_manager_id and employee.reporting_manager.department.hospital_id != hospital_id:
        raise ValidationError({"reporting_manager": "Select a reporting manager within this hospital."})


def register_employee(*, request, validated_data: dict) -> Employee:
    actor = request.user
    with transaction.atomic():
        code = (validated_data.pop("employee_code", "") or "").strip().upper()
        if not code:
            code, _, _ = allocate_sequence_number(
                "EMPLOYEE", default_prefix="EMP", default_padding=5
            )
        elif Employee.objects.filter(employee_code=code).exists():
            raise ValidationError({"employee_code": "Employee code already exists."})

        user = validated_data.get("user")
        _validate_user_link(user, department=validated_data["department"])

        doctor_profile_id = validated_data.get("doctor_profile_id")

        emp = Employee(
            employee_code=code,
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        _check_assignment_scope(emp)
        _full_clean_drf(emp)
        emp.save()

        if doctor_profile_id is not None:
            _sync_doctor_profile_link(emp, doctor_profile_id)

        EmployeeLifecycleEvent.objects.create(
            employee=emp,
            event_type=LifecycleEventType.JOINED,
            effective_date=emp.joining_date,
            to_department=emp.department,
            to_designation=emp.designation,
            to_status=emp.employment_status,
            reason="Initial employee registration",
            recorded_by_id=actor.id,
        )

        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.employee.registered",
            module_code="FR-HR",
            resource_type="Employee",
            resource_id=emp.id,
            after_snapshot=_employee_snapshot(emp),
        )
    return emp


def update_employee(*, request, employee: Employee, validated_data: dict) -> Employee:
    actor = request.user
    with transaction.atomic():
        locked = Employee.objects.select_for_update().get(id=employee.id)
        before = _employee_snapshot(locked)

        if "user" in validated_data or "department" in validated_data:
            _validate_user_link(
                validated_data.get("user", locked.user),
                department=validated_data.get("department", locked.department),
                exclude_employee_id=locked.id,
            )

        prev_dept = locked.department
        prev_desig = locked.designation
        prev_status = locked.employment_status

        for key, value in validated_data.items():
            setattr(locked, key, value)
        _check_assignment_scope(locked, prev_dept)
        locked.updated_by_id = actor.id
        _full_clean_drf(locked)
        locked.save()

        if "doctor_profile_id" in validated_data or (
            locked.doctor_profile_id and ("user" in validated_data or "department" in validated_data)
        ):
            _sync_doctor_profile_link(locked, locked.doctor_profile_id)

        today = timezone.localdate()
        if prev_dept.id != locked.department_id:
            EmployeeLifecycleEvent.objects.create(
                employee=locked,
                event_type=LifecycleEventType.DEPARTMENT_TRANSFER,
                effective_date=today,
                from_department=prev_dept,
                to_department=locked.department,
                reason="Department updated via profile edit",
                recorded_by_id=actor.id,
            )
        if prev_desig.id != locked.designation_id:
            EmployeeLifecycleEvent.objects.create(
                employee=locked,
                event_type=LifecycleEventType.DESIGNATION_CHANGE,
                effective_date=today,
                from_designation=prev_desig,
                to_designation=locked.designation,
                reason="Designation updated via profile edit",
                recorded_by_id=actor.id,
            )
        if prev_status != locked.employment_status:
            EmployeeLifecycleEvent.objects.create(
                employee=locked,
                event_type=LifecycleEventType.STATUS_CHANGE,
                effective_date=today,
                from_status=prev_status,
                to_status=locked.employment_status,
                reason="Employment status updated",
                recorded_by_id=actor.id,
            )

        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.employee.updated",
            module_code="FR-HR",
            resource_type="Employee",
            resource_id=locked.id,
            before_snapshot=before,
            after_snapshot=_employee_snapshot(locked),
        )
    return locked


def transition_employee_lifecycle(
    *,
    request,
    employee: Employee,
    event_type: str,
    effective_date: date,
    to_department: Department | None = None,
    to_designation: Designation | None = None,
    to_status: str | None = None,
    reason: str = "",
) -> Employee:
    """Apply a formal employee transfer, designation change, separation, or reactivation."""
    actor = request.user
    with transaction.atomic():
        locked = Employee.objects.select_for_update().get(id=employee.id)
        before = _employee_snapshot(locked)
        from_dept = locked.department
        from_desig = locked.designation
        from_status = locked.employment_status

        if event_type == LifecycleEventType.DEPARTMENT_TRANSFER:
            if to_department is None:
                raise ValidationError({"to_department": "Target department is required."})
            locked.department = to_department
        elif event_type == LifecycleEventType.DESIGNATION_CHANGE:
            if to_designation is None:
                raise ValidationError({"to_designation": "Target designation is required."})
            locked.designation = to_designation
        elif event_type in {
            LifecycleEventType.RESIGNATION,
            LifecycleEventType.TERMINATION,
            LifecycleEventType.RETIREMENT,
            LifecycleEventType.DEACTIVATION,
        }:
            target_status = {
                LifecycleEventType.RESIGNATION: EmploymentStatus.RESIGNED,
                LifecycleEventType.TERMINATION: EmploymentStatus.TERMINATED,
                LifecycleEventType.RETIREMENT: EmploymentStatus.RETIRED,
                LifecycleEventType.DEACTIVATION: EmploymentStatus.INACTIVE,
            }[event_type]
            locked.employment_status = to_status or target_status
            locked.is_active = False
            locked.separation_date = effective_date
            locked.separation_reason = reason
        elif event_type == LifecycleEventType.REACTIVATION:
            locked.employment_status = to_status or EmploymentStatus.ACTIVE
            locked.is_active = True
            locked.separation_date = None
            locked.separation_reason = ""
        elif event_type == LifecycleEventType.STATUS_CHANGE:
            if not to_status:
                raise ValidationError({"to_status": "Target status is required."})
            locked.employment_status = to_status
            locked.is_active = to_status not in SEPARATION_STATUSES
        else:
            raise ValidationError({"event_type": f"Unsupported lifecycle transition: {event_type}"})

        if to_department is not None and event_type != LifecycleEventType.DEPARTMENT_TRANSFER:
            locked.department = to_department
        if to_designation is not None and event_type != LifecycleEventType.DESIGNATION_CHANGE:
            locked.designation = to_designation

        _check_assignment_scope(locked, from_dept)
        locked.updated_by_id = actor.id
        _full_clean_drf(locked)
        locked.save()

        EmployeeLifecycleEvent.objects.create(
            employee=locked,
            event_type=event_type,
            effective_date=effective_date,
            from_department=from_dept,
            to_department=locked.department,
            from_designation=from_desig,
            to_designation=locked.designation,
            from_status=from_status,
            to_status=locked.employment_status,
            reason=reason,
            recorded_by_id=actor.id,
        )

        record_audit_event(
            request=request,
            actor_user=actor,
            action=f"hr.employee.lifecycle.{event_type}",
            module_code="FR-HR",
            resource_type="Employee",
            resource_id=locked.id,
            reason=reason,
            before_snapshot=before,
            after_snapshot=_employee_snapshot(locked),
        )
    return locked


def validate_and_upload_employee_document(
    *,
    request,
    employee: Employee,
    uploaded_file,
    document_type: str,
    title: str,
    is_confidential: bool = True,
    replaces_document: EmployeeDocument | None = None,
    notes: str = "",
) -> EmployeeDocument:
    """Validate extension, size, MIME, and magic bytes before storing private HR document."""
    actor = request.user
    if uploaded_file is None:
        raise ValidationError({"file": "A document file is required."})

    if uploaded_file.size <= 0 or uploaded_file.size > MAX_HR_DOCUMENT_BYTES:
        raise ValidationError(
            {"file": f"File size must be between 1 byte and {MAX_HR_DOCUMENT_BYTES // (1024 * 1024)} MB."}
        )

    original_name = (getattr(uploaded_file, "name", "") or "").strip()
    ext = original_name.rsplit(".", 1)[-1].lower() if "." in original_name else ""
    if ext not in ALLOWED_DOCUMENT_FORMATS:
        raise ValidationError(
            {"file": f"Unsupported file extension '.{ext}'. Allowed: {', '.join(sorted(ALLOWED_DOCUMENT_FORMATS))}."}
        )

    allowed_mimes, magic_prefixes = ALLOWED_DOCUMENT_FORMATS[ext]
    content_type = (getattr(uploaded_file, "content_type", "") or "").split(";")[0].strip().lower()
    if content_type and content_type not in allowed_mimes:
        raise ValidationError(
            {"file": f"MIME type '{content_type}' does not match extension '.{ext}'."}
        )

    header = uploaded_file.read(16)
    uploaded_file.seek(0)
    if not any(header.startswith(prefix) for prefix in magic_prefixes):
        raise ValidationError(
            {"file": "File signature (magic bytes) does not match the declared file type."}
        )

    hasher = hashlib.sha256()
    for chunk in uploaded_file.chunks():
        hasher.update(chunk)
    sha256_hex = hasher.hexdigest()
    uploaded_file.seek(0)

    with transaction.atomic():
        version = 1
        if replaces_document is not None:
            if replaces_document.employee_id != employee.id:
                raise ValidationError(
                    {"replaces_document": "Replaced document must belong to the same employee."}
                )
            prev = EmployeeDocument.objects.select_for_update().get(id=replaces_document.id)
            prev.is_latest = False
            prev.save(update_fields=["is_latest", "updated_at"])
            version = prev.version + 1
        else:
            latest_same_type = (
                EmployeeDocument.objects.select_for_update()
                .filter(employee=employee, document_type=document_type, is_latest=True)
                .order_by("-version")
                .first()
            )
            if latest_same_type is not None:
                version = latest_same_type.version + 1

        doc = EmployeeDocument.objects.create(
            employee=employee,
            document_type=document_type,
            title=title.strip() or original_name,
            file=uploaded_file,
            original_filename=original_name[:255],
            mime_type=content_type or next(iter(allowed_mimes)),
            file_size_bytes=uploaded_file.size,
            sha256_checksum=sha256_hex,
            version=version,
            replaces_document=replaces_document,
            is_latest=True,
            is_confidential=is_confidential,
            uploaded_by_id=actor.id,
            notes=notes,
        )

        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.employee_document.uploaded",
            module_code="FR-HR",
            resource_type="EmployeeDocument",
            resource_id=doc.id,
            after_snapshot={
                "employee_id": str(employee.id),
                "document_type": doc.document_type,
                "version": doc.version,
                "sha256": doc.sha256_checksum,
                "is_confidential": doc.is_confidential,
            },
        )
    return doc


def create_recruitment_record(*, request, validated_data: dict) -> RecruitmentRecord:
    actor = request.user
    with transaction.atomic():
        code = (validated_data.pop("requisition_code", "") or "").strip().upper()
        if not code:
            code, _, _ = allocate_sequence_number(
                "RECRUITMENT", default_prefix="REQ", default_padding=5
            )
        rec = RecruitmentRecord(
            requisition_code=code,
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        _full_clean_drf(rec)
        rec.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.recruitment.created",
            module_code="FR-HR",
            resource_type="RecruitmentRecord",
            resource_id=rec.id,
            after_snapshot={
                "requisition_code": rec.requisition_code,
                "candidate_name": rec.candidate_name,
                "status": rec.status,
            },
        )
    return rec


def update_recruitment_record(
    *, request, record: RecruitmentRecord, validated_data: dict
) -> RecruitmentRecord:
    actor = request.user
    with transaction.atomic():
        locked = RecruitmentRecord.objects.select_for_update().get(id=record.id)
        before = {"status": locked.status, "hired_employee_id": str(locked.hired_employee_id)}
        for key, value in validated_data.items():
            setattr(locked, key, value)
        locked.updated_by_id = actor.id
        _full_clean_drf(locked)
        locked.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.recruitment.updated",
            module_code="FR-HR",
            resource_type="RecruitmentRecord",
            resource_id=locked.id,
            before_snapshot=before,
            after_snapshot={
                "status": locked.status,
                "hired_employee_id": str(locked.hired_employee_id),
            },
        )
    return locked


def hire_candidate_and_create_onboarding(
    *,
    request,
    recruitment: RecruitmentRecord,
    joining_date: date,
    phone: str | None = None,
    iam_access_requested: bool = False,
) -> tuple[Employee, OnboardingRecord]:
    """Convert an accepted/offered candidate into an Employee + OnboardingRecord atomically."""
    actor = request.user
    with transaction.atomic():
        locked = RecruitmentRecord.objects.select_for_update().get(id=recruitment.id)
        if locked.hired_employee_id is not None:
            raise ValidationError({"status": "Candidate has already been converted to an employee."})
        if locked.status in {RecruitmentStatus.REJECTED, RecruitmentStatus.WITHDRAWN}:
            raise ValidationError({"status": "Cannot hire a rejected or withdrawn candidate."})

        parts = locked.candidate_name.strip().split()
        first_name = parts[0] if parts else locked.candidate_name
        last_name = " ".join(parts[1:]) if len(parts) > 1 else ""

        emp = register_employee(
            request=request,
            validated_data={
                "first_name": first_name,
                "last_name": last_name,
                "personal_email": locked.candidate_email,
                "phone": phone or locked.candidate_phone,
                "department": locked.department,
                "designation": locked.designation,
                "employment_type": locked.employment_type,
                "employment_status": EmploymentStatus.PROBATION,
                "joining_date": joining_date,
            },
        )

        locked.status = RecruitmentStatus.HIRED
        locked.hired_employee = emp
        locked.updated_by_id = actor.id
        locked.save(update_fields=["status", "hired_employee", "updated_by_id", "updated_at"])

        onboarding = OnboardingRecord.objects.create(
            employee=emp,
            recruitment_record=locked,
            joining_date=joining_date,
            status=OnboardingStatus.IN_PROGRESS,
            checklist={
                "documents_verified": False,
                "orientation_completed": False,
                "id_card_issued": False,
                "iam_access_requested": iam_access_requested,
            },
            iam_access_requested=iam_access_requested,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )

        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.onboarding.created_from_recruitment",
            module_code="FR-HR",
            resource_type="OnboardingRecord",
            resource_id=onboarding.id,
            after_snapshot={
                "employee_id": str(emp.id),
                "recruitment_id": str(locked.id),
                "iam_access_requested": iam_access_requested,
            },
        )
    return emp, onboarding


def update_onboarding_record(
    *, request, onboarding: OnboardingRecord, validated_data: dict
) -> OnboardingRecord:
    actor = request.user
    with transaction.atomic():
        locked = OnboardingRecord.objects.select_for_update().get(id=onboarding.id)
        before = {"status": locked.status, "iam_access_requested": locked.iam_access_requested}
        for key, value in validated_data.items():
            setattr(locked, key, value)
        if locked.status == OnboardingStatus.COMPLETED and locked.completed_at is None:
            locked.completed_at = timezone.now()
            locked.completed_by_id = actor.id
        locked.updated_by_id = actor.id
        _full_clean_drf(locked)
        locked.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.onboarding.updated",
            module_code="FR-HR",
            resource_type="OnboardingRecord",
            resource_id=locked.id,
            before_snapshot=before,
            after_snapshot={
                "status": locked.status,
                "iam_access_requested": locked.iam_access_requested,
            },
        )
    return locked


def create_qualification(*, request, employee: Employee, validated_data: dict) -> EmployeeQualification:
    actor = request.user
    with transaction.atomic():
        qual = EmployeeQualification(
            employee=employee,
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        _full_clean_drf(qual)
        qual.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.qualification.created",
            module_code="FR-HR",
            resource_type="EmployeeQualification",
            resource_id=qual.id,
            after_snapshot={
                "employee_id": str(employee.id),
                "degree_or_certificate": qual.degree_or_certificate,
            },
        )
    return qual


def create_credential(*, request, employee: Employee, validated_data: dict) -> ProfessionalCredential:
    actor = request.user
    with transaction.atomic():
        cred = ProfessionalCredential(
            employee=employee,
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        _full_clean_drf(cred)
        cred.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.credential.created",
            module_code="FR-HR",
            resource_type="ProfessionalCredential",
            resource_id=cred.id,
            after_snapshot={
                "employee_id": str(employee.id),
                "registration_number": cred.registration_number,
                "expiry_date": cred.expiry_date.isoformat() if cred.expiry_date else None,
            },
        )
    return cred


def verify_credential(
    *,
    request,
    credential: ProfessionalCredential,
    verification_status: str,
    notes: str = "",
) -> ProfessionalCredential:
    actor = request.user
    with transaction.atomic():
        locked = ProfessionalCredential.objects.select_for_update().get(id=credential.id)
        before = {"verification_status": locked.verification_status}
        locked.verification_status = verification_status
        if notes:
            locked.notes = notes
        if verification_status == VerificationStatus.VERIFIED:
            locked.verified_by_id = actor.id
            locked.verified_at = timezone.now()
        locked.updated_by_id = actor.id
        _full_clean_drf(locked)
        locked.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.credential.verified",
            module_code="FR-HR",
            resource_type="ProfessionalCredential",
            resource_id=locked.id,
            before_snapshot=before,
            after_snapshot={"verification_status": locked.verification_status},
        )
    return locked


def get_expiring_credentials_queryset(*, within_days: int = 30, include_expired: bool = True):
    today = timezone.localdate()
    cutoff = today + timedelta(days=within_days)
    qs = ProfessionalCredential.objects.select_related("employee", "employee__department").filter(
        is_active=True,
        expiry_date__isnull=False,
        expiry_date__lte=cutoff,
    )
    if not include_expired:
        qs = qs.filter(expiry_date__gte=today)
    return qs.order_by("expiry_date")


def create_leave_record(*, request, employee: Employee, validated_data: dict) -> EmployeeLeaveRecord:
    actor = request.user
    with transaction.atomic():
        leave = EmployeeLeaveRecord(
            employee=employee,
            recorded_by_id=actor.id,
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        _full_clean_drf(leave)
        leave.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.leave_record.created",
            module_code="FR-HR",
            resource_type="EmployeeLeaveRecord",
            resource_id=leave.id,
            after_snapshot={
                "employee_id": str(employee.id),
                "leave_type": leave.leave_type,
                "days_count": str(leave.days_count),
                "status": leave.status,
            },
        )
    return leave


def update_leave_record(
    *, request, leave: EmployeeLeaveRecord, validated_data: dict
) -> EmployeeLeaveRecord:
    actor = request.user
    with transaction.atomic():
        from rest_framework.exceptions import PermissionDenied

        locked = EmployeeLeaveRecord.objects.select_for_update().get(id=leave.id)
        if locked.status != "recorded":
            raise ValidationError({"status": "This leave record has already been decided."})
        if (
            validated_data.get("status") in {"approved", "rejected"}
            and actor.pk in (locked.recorded_by_id, locked.employee.user_id, locked.updated_by_id)
        ):
            raise PermissionDenied("An independent leave reviewer is required.")
        before = {"status": locked.status}
        for key, value in validated_data.items():
            setattr(locked, key, value)
        locked.updated_by_id = actor.id
        _full_clean_drf(locked)
        locked.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.leave_record.updated",
            module_code="FR-HR",
            resource_type="EmployeeLeaveRecord",
            resource_id=locked.id,
            before_snapshot=before,
            after_snapshot={"status": locked.status},
        )
    return locked


def create_training_record(
    *, request, employee: Employee, validated_data: dict
) -> EmployeeTrainingRecord:
    actor = request.user
    with transaction.atomic():
        training = EmployeeTrainingRecord(
            employee=employee,
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        _full_clean_drf(training)
        training.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.training_record.created",
            module_code="FR-HR",
            resource_type="EmployeeTrainingRecord",
            resource_id=training.id,
            after_snapshot={
                "employee_id": str(employee.id),
                "program_name": training.program_name,
                "status": training.status,
            },
        )
    return training


def create_performance_review(
    *, request, employee: Employee, validated_data: dict
) -> EmployeePerformanceReview:
    actor = request.user
    with transaction.atomic():
        review = EmployeePerformanceReview(
            employee=employee,
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        _full_clean_drf(review)
        review.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.performance_review.created",
            module_code="FR-HR",
            resource_type="EmployeePerformanceReview",
            resource_id=review.id,
            after_snapshot={
                "employee_id": str(employee.id),
                "review_period": review.review_period,
                "status": review.status,
            },
        )
    return review


def create_emergency_contact(
    *, request, employee: Employee, validated_data: dict
) -> EmployeeEmergencyContact:
    actor = request.user
    with transaction.atomic():
        if validated_data.get("is_primary"):
            EmployeeEmergencyContact.objects.filter(
                employee=employee, is_primary=True
            ).update(is_primary=False, updated_by_id=actor.id)
        contact = EmployeeEmergencyContact(
            employee=employee,
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        _full_clean_drf(contact)
        contact.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="hr.emergency_contact.created",
            module_code="FR-HR",
            resource_type="EmployeeEmergencyContact",
            resource_id=contact.id,
            after_snapshot={
                "employee_id": str(employee.id),
                "contact_name": contact.contact_name,
                "is_primary": contact.is_primary,
            },
        )
    return contact
