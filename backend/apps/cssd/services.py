from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.administration.models import HospitalProfile
from apps.administration.services import allocate_sequence_number
from apps.common.audit import record_audit_event

from .models import (
    AssemblyStatus,
    CssdInstrument,
    CssdInstrumentCategory,
    CssdInstrumentSet,
    CssdInstrumentSetItem,
    CssdRecall,
    CssdReceipt,
    CssdReturn,
    CycleStatus,
    DecontaminationStatus,
    DecontaminationWorkOrder,
    EquipmentStatus,
    IndicatorResult,
    InstrumentProcessingStatus,
    RecallStatus,
    ReceiptStatus,
    SetAssemblyPackage,
    SterileDistribution,
    SterilizationBatch,
    SterilizationEquipment,
)

ALLOWED_DECON_TRANSITIONS: dict[str, set[str]] = {
    DecontaminationStatus.PENDING: {DecontaminationStatus.IN_PROGRESS},
    DecontaminationStatus.IN_PROGRESS: {
        DecontaminationStatus.COMPLETED,
        DecontaminationStatus.REPROCESSING_REQUIRED,
    },
    DecontaminationStatus.COMPLETED: {
        DecontaminationStatus.INSPECTION_PASSED,
        DecontaminationStatus.INSPECTION_FAILED,
        DecontaminationStatus.REPROCESSING_REQUIRED,
    },
    DecontaminationStatus.INSPECTION_FAILED: {DecontaminationStatus.REPROCESSING_REQUIRED},
    DecontaminationStatus.REPROCESSING_REQUIRED: {DecontaminationStatus.IN_PROGRESS},
    DecontaminationStatus.INSPECTION_PASSED: set(),
}

ALLOWED_CYCLE_TRANSITIONS: dict[str, set[str]] = {
    CycleStatus.CREATED: {CycleStatus.LOADED, CycleStatus.FAILED},
    CycleStatus.LOADED: {CycleStatus.RUNNING, CycleStatus.FAILED},
    CycleStatus.RUNNING: {
        CycleStatus.COMPLETED,
        CycleStatus.MONITORING_PENDING,
        CycleStatus.PASSED,
        CycleStatus.FAILED,
    },
    CycleStatus.COMPLETED: {
        CycleStatus.MONITORING_PENDING,
        CycleStatus.PASSED,
        CycleStatus.FAILED,
    },
    CycleStatus.MONITORING_PENDING: {CycleStatus.PASSED, CycleStatus.FAILED},
    CycleStatus.PASSED: {CycleStatus.FAILED},
    CycleStatus.FAILED: set(),
    CycleStatus.RELEASED: set(),
    CycleStatus.REJECTED: set(),
    CycleStatus.RECALLED: set(),
}

ALLOWED_RECALL_TRANSITIONS: dict[str, set[str]] = {
    RecallStatus.OPEN: {RecallStatus.NOTIFIED, RecallStatus.QUARANTINED, RecallStatus.CLOSED},
    RecallStatus.NOTIFIED: {RecallStatus.QUARANTINED, RecallStatus.CLOSED},
    RecallStatus.QUARANTINED: {RecallStatus.CLOSED},
    RecallStatus.CLOSED: set(),
}


def resolve_cssd_hospital_id(request):
    """Resolve the active hospital UUID from the authenticated grant or single active hospital."""
    grant = getattr(request, "active_grant", None)
    if grant is None:
        return None
    department = getattr(grant.user_role, "department", None)
    if department is not None:
        if not HospitalProfile.objects.filter(id=department.hospital_id, is_active=True).exists():
            raise PermissionDenied("An active hospital-linked department is required.")
        return department.hospital_id

    active_hospital_ids = list(
        HospitalProfile.objects.filter(is_active=True)
        .order_by("created_at")
        .values_list("id", flat=True)[:2]
    )
    if len(active_hospital_ids) != 1:
        raise PermissionDenied(
            "Hospital scope could not be resolved; a hospital-linked department is required."
        )
    return active_hospital_ids[0]


def _assert_department_scope(hospital_id, department, *, label: str = "Department") -> None:
    if not department.is_active:
        raise ValidationError({label.lower(): f"{label} is inactive."})
    if hospital_id is not None and department.hospital_id != hospital_id:
        raise PermissionDenied(f"{label} belongs to a different hospital.")


def _assert_employee_scope(hospital_id, employee, *, label: str = "Employee") -> None:
    if employee is None:
        return
    if (
        getattr(employee, "department", None) is not None
        and hospital_id is not None
        and employee.department.hospital_id != hospital_id
    ):
        raise PermissionDenied(f"{label} belongs to a different hospital.")


def _full_clean_drf(instance, *, exclude=None) -> None:
    try:
        instance.full_clean(exclude=exclude)
    except DjangoValidationError as exc:
        detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
        raise ValidationError(detail) from exc


def create_instrument_category(*, request, validated_data: dict) -> CssdInstrumentCategory:
    actor = request.user
    with transaction.atomic():
        cat = CssdInstrumentCategory(
            **validated_data, created_by_id=actor.id, updated_by_id=actor.id
        )
        _full_clean_drf(cat)
        cat.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="cssd.category.created",
            module_code="FR-CSSD",
            resource_type="CssdInstrumentCategory",
            resource_id=cat.id,
            after_snapshot={"code": cat.code, "name": cat.name},
        )
    return cat


def create_instrument(*, request, validated_data: dict) -> CssdInstrument:
    actor = request.user
    category = validated_data["category"]
    if not category.is_active:
        raise ValidationError({"category": "Instrument category is inactive."})
    with transaction.atomic():
        inst = CssdInstrument(**validated_data, created_by_id=actor.id, updated_by_id=actor.id)
        _full_clean_drf(inst)
        inst.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="cssd.instrument.created",
            module_code="FR-CSSD",
            resource_type="CssdInstrument",
            resource_id=inst.id,
            after_snapshot={"instrument_code": inst.instrument_code, "name": inst.name},
        )
    return inst


def update_instrument(*, request, instrument: CssdInstrument, validated_data: dict) -> CssdInstrument:
    actor = request.user
    with transaction.atomic():
        locked = CssdInstrument.objects.select_for_update().get(id=instrument.id)
        next_cat = validated_data.get("category")
        if next_cat is not None and not next_cat.is_active:
            raise ValidationError({"category": "Instrument category is inactive."})
        next_status = validated_data.get("processing_status")
        if (
            next_status == InstrumentProcessingStatus.AVAILABLE_STERILE
            and locked.processing_status
            in {
                InstrumentProcessingStatus.DIRTY_RECEIVED,
                InstrumentProcessingStatus.IN_DECONTAMINATION,
                InstrumentProcessingStatus.INSPECTED,
                InstrumentProcessingStatus.ASSEMBLED,
                InstrumentProcessingStatus.PACKAGED,
                InstrumentProcessingStatus.IN_STERILIZATION,
                InstrumentProcessingStatus.QUARANTINED,
            }
        ):
            raise ValidationError(
                {
                    "processing_status": (
                        "Unsterile or quarantined instruments cannot be marked sterile manually; "
                        "complete decontamination, packaging, and sterilization release."
                    )
                }
            )
        prev_status = locked.processing_status
        for field, value in validated_data.items():
            setattr(locked, field, value)
        locked.updated_by_id = actor.id
        _full_clean_drf(locked)
        locked.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="cssd.instrument.updated",
            module_code="FR-CSSD",
            resource_type="CssdInstrument",
            resource_id=locked.id,
            before_snapshot={"processing_status": prev_status, "is_active": locked.is_active},
            after_snapshot={
                "processing_status": locked.processing_status,
                "is_active": locked.is_active,
            },
        )
    return locked


def _validate_set_items(items_data: list[dict]) -> None:
    seen: set = set()
    for item in items_data:
        inst = item["instrument"]
        if not inst.is_active:
            raise ValidationError({"items": f"Instrument '{inst.name}' is inactive."})
        if inst.id in seen:
            raise ValidationError(
                {"items": f"Duplicate instrument '{inst.instrument_code}' in set composition."}
            )
        seen.add(inst.id)
        if item.get("required_quantity", 1) <= 0:
            raise ValidationError({"items": "Required quantity must be positive."})


def create_instrument_set(
    *, request, validated_data: dict, items_data: list[dict]
) -> CssdInstrumentSet:
    actor = request.user
    if not validated_data["category"].is_active:
        raise ValidationError({"category": "Instrument category is inactive."})
    _validate_set_items(items_data)
    with transaction.atomic():
        iset = CssdInstrumentSet(
            **validated_data, created_by_id=actor.id, updated_by_id=actor.id
        )
        _full_clean_drf(iset)
        iset.save()
        for item in items_data:
            si = CssdInstrumentSetItem(
                instrument_set=iset,
                instrument=item["instrument"],
                required_quantity=item.get("required_quantity", 1),
                is_mandatory=item.get("is_mandatory", True),
                created_by_id=actor.id,
                updated_by_id=actor.id,
            )
            _full_clean_drf(si)
            si.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="cssd.instrument_set.created",
            module_code="FR-CSSD",
            resource_type="CssdInstrumentSet",
            resource_id=iset.id,
            after_snapshot={"set_code": iset.set_code, "items_count": len(items_data)},
        )
    return iset


def update_instrument_set(
    *,
    request,
    instrument_set: CssdInstrumentSet,
    validated_data: dict,
    items_data: list[dict] | None = None,
) -> CssdInstrumentSet:
    actor = request.user
    if items_data is not None:
        _validate_set_items(items_data)
    with transaction.atomic():
        locked = CssdInstrumentSet.objects.select_for_update().get(id=instrument_set.id)
        if validated_data.get("category") is not None and not validated_data["category"].is_active:
            raise ValidationError({"category": "Instrument category is inactive."})
        for field, value in validated_data.items():
            setattr(locked, field, value)
        locked.updated_by_id = actor.id
        _full_clean_drf(locked)
        locked.save()
        if items_data is not None:
            locked.items.all().delete()
            for item in items_data:
                si = CssdInstrumentSetItem(
                    instrument_set=locked,
                    instrument=item["instrument"],
                    required_quantity=item.get("required_quantity", 1),
                    is_mandatory=item.get("is_mandatory", True),
                    created_by_id=actor.id,
                    updated_by_id=actor.id,
                )
                _full_clean_drf(si)
                si.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="cssd.instrument_set.updated",
            module_code="FR-CSSD",
            resource_type="CssdInstrumentSet",
            resource_id=locked.id,
            after_snapshot={"set_code": locked.set_code, "is_active": locked.is_active},
        )
    return locked


def create_equipment(*, request, validated_data: dict) -> SterilizationEquipment:
    actor = request.user
    with transaction.atomic():
        eq = SterilizationEquipment(
            **validated_data, created_by_id=actor.id, updated_by_id=actor.id
        )
        _full_clean_drf(eq)
        eq.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="cssd.equipment.created",
            module_code="FR-CSSD",
            resource_type="SterilizationEquipment",
            resource_id=eq.id,
            after_snapshot={"equipment_code": eq.equipment_code, "name": eq.name},
        )
    return eq


def update_equipment(
    *, request, equipment: SterilizationEquipment, validated_data: dict
) -> SterilizationEquipment:
    actor = request.user
    with transaction.atomic():
        locked = SterilizationEquipment.objects.select_for_update().get(id=equipment.id)
        prev_status = locked.operational_status
        next_status = validated_data.get("operational_status")
        if next_status is not None and next_status != EquipmentStatus.IN_USE:
            has_active_batch = SterilizationBatch.objects.filter(
                equipment=locked,
                cycle_status__in=[CycleStatus.CREATED, CycleStatus.LOADED, CycleStatus.RUNNING],
            ).exists()
            if has_active_batch:
                raise ValidationError(
                    {
                        "operational_status": (
                            "Equipment has an active sterilization batch in progress and cannot be reassigned."
                        )
                    }
                )
        for field, value in validated_data.items():
            setattr(locked, field, value)
        locked.updated_by_id = actor.id
        _full_clean_drf(locked)
        locked.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="cssd.equipment.updated",
            module_code="FR-CSSD",
            resource_type="SterilizationEquipment",
            resource_id=locked.id,
            before_snapshot={"operational_status": prev_status, "is_active": locked.is_active},
            after_snapshot={
                "operational_status": locked.operational_status,
                "is_active": locked.is_active,
            },
        )
    return locked


def receive_dirty_instruments(
    *, request, validated_data: dict
) -> tuple[CssdReceipt, DecontaminationWorkOrder, bool]:
    actor = request.user
    hospital_id = resolve_cssd_hospital_id(request)
    source_department = validated_data["source_department"]
    _assert_department_scope(hospital_id, source_department, label="Source department")
    _assert_employee_scope(
        hospital_id, validated_data.get("sending_employee"), label="Sending employee"
    )
    _assert_employee_scope(
        hospital_id, validated_data.get("receiving_employee"), label="Receiving employee"
    )
    if validated_data.get("instrument_set") is not None and not validated_data["instrument_set"].is_active:
        raise ValidationError({"instrument_set": "Instrument set is inactive."})
    if validated_data.get("instrument") is not None and not validated_data["instrument"].is_active:
        raise ValidationError({"instrument": "Instrument is inactive."})

    source_event_id = (validated_data.get("source_event_id") or "").strip()
    if source_event_id:
        existing = (
            CssdReceipt.objects.select_related("source_department")
            .filter(source_event_id=source_event_id)
            .first()
        )
        if existing is not None:
            if hospital_id is not None and existing.source_department.hospital_id != hospital_id:
                raise PermissionDenied("Receipt event belongs to a different hospital.")
            decon = existing.decontamination_orders.first()
            return existing, decon, False

    with transaction.atomic():
        if source_event_id:
            existing = (
                CssdReceipt.objects.select_for_update()
                .select_related("source_department")
                .filter(source_event_id=source_event_id)
                .first()
            )
            if existing is not None:
                if (
                    hospital_id is not None
                    and existing.source_department.hospital_id != hospital_id
                ):
                    raise PermissionDenied("Receipt event belongs to a different hospital.")
                return existing, existing.decontamination_orders.first(), False

        rec_code, _, _ = allocate_sequence_number(
            "CSSD_REC", default_prefix="CREC", default_padding=5
        )
        expected_q = validated_data.get("expected_quantity", 1)
        received_q = validated_data.get("received_quantity", 1)
        rec_status = (
            ReceiptStatus.DISCREPANCY
            if expected_q != received_q
            else ReceiptStatus.RECEIVED
        )

        receipt = CssdReceipt(
            receipt_code=rec_code,
            status=rec_status,
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        _full_clean_drf(receipt)
        receipt.save()

        if receipt.instrument_id:
            CssdInstrument.objects.filter(id=receipt.instrument_id).update(
                processing_status=InstrumentProcessingStatus.DIRTY_RECEIVED,
                current_location="CSSD Dirty Receiving",
            )

        decon_code, _, _ = allocate_sequence_number(
            "CSSD_DECON", default_prefix="DECON", default_padding=5
        )
        decon = DecontaminationWorkOrder.objects.create(
            order_code=decon_code,
            receipt=receipt,
            status=DecontaminationStatus.PENDING,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )

        record_audit_event(
            request=request,
            actor_user=actor,
            action="cssd.receipt.created",
            module_code="FR-CSSD",
            resource_type="CssdReceipt",
            resource_id=receipt.id,
            after_snapshot={
                "receipt_code": receipt.receipt_code,
                "status": receipt.status,
                "decon_order_code": decon.order_code,
            },
        )
    return receipt, decon, True


def advance_decontamination(
    *,
    request,
    order: DecontaminationWorkOrder,
    to_status: str,
    assigned_employee=None,
    workstation: str | None = None,
    cleaning_method: str | None = None,
    inspection_notes: str = "",
    rejection_reason: str = "",
) -> DecontaminationWorkOrder:
    actor = request.user
    hospital_id = resolve_cssd_hospital_id(request)
    _assert_employee_scope(hospital_id, assigned_employee, label="Assigned employee")
    now = timezone.now()
    with transaction.atomic():
        locked = (
            DecontaminationWorkOrder.objects.select_for_update(of=("self",))
            .select_related("receipt__source_department")
            .get(id=order.id)
        )
        if hospital_id is not None and locked.receipt.source_department.hospital_id != hospital_id:
            raise PermissionDenied("Decontamination order belongs to a different hospital.")
        prev_status = locked.status
        if to_status not in ALLOWED_DECON_TRANSITIONS.get(prev_status, set()):
            raise ValidationError(
                {"status": f"Invalid decontamination transition from '{prev_status}' to '{to_status}'."}
            )
        if assigned_employee is not None:
            locked.assigned_employee = assigned_employee
        if workstation is not None and workstation.strip():
            locked.workstation = workstation.strip()
        if cleaning_method is not None and cleaning_method.strip():
            locked.cleaning_method = cleaning_method.strip()
        if to_status == DecontaminationStatus.IN_PROGRESS:
            if locked.started_at is None:
                locked.started_at = now
            if prev_status == DecontaminationStatus.REPROCESSING_REQUIRED:
                locked.completed_at = None
        elif to_status == DecontaminationStatus.COMPLETED:
            locked.completed_at = now
        elif to_status == DecontaminationStatus.INSPECTION_FAILED and not rejection_reason.strip():
            raise ValidationError({"rejection_reason": "Rejection reason is required."})

        if inspection_notes:
            locked.inspection_notes = inspection_notes
        if rejection_reason:
            locked.rejection_reason = rejection_reason
        locked.status = to_status
        locked.updated_by_id = actor.id
        locked.save()

        if locked.receipt.instrument_id:
            inst_status = None
            inst_loc = None
            if to_status == DecontaminationStatus.IN_PROGRESS:
                inst_status = InstrumentProcessingStatus.IN_DECONTAMINATION
                inst_loc = locked.workstation
            elif to_status == DecontaminationStatus.INSPECTION_PASSED:
                inst_status = InstrumentProcessingStatus.INSPECTED
                inst_loc = "CSSD Clean Assembly"
            elif to_status in {
                DecontaminationStatus.INSPECTION_FAILED,
                DecontaminationStatus.REPROCESSING_REQUIRED,
            }:
                inst_status = InstrumentProcessingStatus.QUARANTINED
                inst_loc = "CSSD Reprocessing / Quarantine"
            if inst_status is not None:
                CssdInstrument.objects.filter(id=locked.receipt.instrument_id).update(
                    processing_status=inst_status,
                    current_location=inst_loc,
                )

        record_audit_event(
            request=request,
            actor_user=actor,
            action=f"cssd.decontamination.{to_status}",
            module_code="FR-CSSD",
            resource_type="DecontaminationWorkOrder",
            resource_id=locked.id,
            before_snapshot={"status": prev_status},
            after_snapshot={"status": locked.status},
        )
    return locked


def assemble_and_package_set(
    *,
    request,
    validated_data: dict,
    verified_item_ids: list[str] | None = None,
    allow_incomplete_exception: bool = False,
) -> SetAssemblyPackage:
    actor = request.user
    hospital_id = resolve_cssd_hospital_id(request)
    _assert_employee_scope(hospital_id, validated_data.get("assembled_by"), label="Assembled by")
    _assert_employee_scope(hospital_id, validated_data.get("inspected_by"), label="Inspected by")
    _assert_employee_scope(hospital_id, validated_data.get("packaged_by"), label="Packaged by")

    with transaction.atomic():
        decon = validated_data.get("decontamination_order")
        if decon is None:
            raise ValidationError(
                {
                    "decontamination_order": (
                        "A passed decontamination work order is required before assembly and packaging."
                    )
                }
            )
        locked_decon = (
            DecontaminationWorkOrder.objects.select_for_update(of=("self",))
            .select_related("receipt__source_department")
            .get(id=decon.id)
        )
        if (
            hospital_id is not None
            and locked_decon.receipt.source_department.hospital_id != hospital_id
        ):
            raise PermissionDenied("Decontamination order belongs to a different hospital.")
        if locked_decon.status != DecontaminationStatus.INSPECTION_PASSED:
            raise ValidationError(
                {
                    "decontamination_order": (
                        "Decontamination order must pass inspection before assembly and packaging."
                    )
                }
            )
        if locked_decon.packages.exists():
            raise ValidationError(
                {
                    "decontamination_order": (
                        "This decontamination work order has already been assembled into a package."
                    )
                }
            )

        iset: CssdInstrumentSet = validated_data["instrument_set"]
        if not iset.is_active:
            raise ValidationError({"instrument_set": "Instrument set is inactive."})
        if (
            locked_decon.receipt.instrument_set_id
            and locked_decon.receipt.instrument_set_id != iset.id
        ):
            raise ValidationError(
                {
                    "instrument_set": (
                        "Selected instrument set does not match the decontamination receipt."
                    )
                }
            )
        expiry_date = validated_data.get("expiry_date")
        if expiry_date is not None and expiry_date < timezone.localdate():
            raise ValidationError({"expiry_date": "Expiry date cannot be in the past."})
        set_items = list(iset.items.select_related("instrument").filter(is_active=True))
        verified_set = {str(x) for x in (verified_item_ids or [])}

        snapshot = []
        missing_mandatory = []
        for si in set_items:
            present = True if verified_item_ids is None else (str(si.instrument_id) in verified_set)
            if si.is_mandatory and not present:
                missing_mandatory.append(si.instrument.name)
            snapshot.append(
                {
                    "instrument_id": str(si.instrument_id),
                    "instrument_code": si.instrument.instrument_code,
                    "instrument_name": si.instrument.name,
                    "required_quantity": si.required_quantity,
                    "is_mandatory": si.is_mandatory,
                    "verified_present": present,
                }
            )

        if missing_mandatory and not allow_incomplete_exception:
            raise ValidationError(
                {
                    "instrument_set": (
                        f"Incomplete mandatory instruments: {', '.join(missing_mandatory)}. "
                        "Approved exception required to proceed."
                    )
                }
            )
        if missing_mandatory and allow_incomplete_exception and not (validated_data.get("missing_items_notes") or "").strip():
            raise ValidationError(
                {
                    "missing_items_notes": (
                        "Exception notes documenting missing mandatory instruments are required."
                    )
                }
            )

        pkg_code, _, _ = allocate_sequence_number(
            "CSSD_PKG", default_prefix="PKG", default_padding=5
        )
        pkg_status = (
            AssemblyStatus.INCOMPLETE_EXCEPTION
            if missing_mandatory
            else AssemblyStatus.PACKAGED
        )
        pkg = SetAssemblyPackage(
            package_code=pkg_code,
            set_composition_snapshot=snapshot,
            assembly_status=pkg_status,
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        _full_clean_drf(pkg, exclude=["set_composition_snapshot"])
        pkg.save()

        record_audit_event(
            request=request,
            actor_user=actor,
            action="cssd.package.created",
            module_code="FR-CSSD",
            resource_type="SetAssemblyPackage",
            resource_id=pkg.id,
            after_snapshot={
                "package_code": pkg.package_code,
                "assembly_status": pkg.assembly_status,
                "instrument_set_id": str(iset.id),
            },
        )
    return pkg


def create_sterilization_batch(
    *,
    request,
    equipment: SterilizationEquipment,
    sterilization_method: str,
    package_ids: list,
    operator=None,
) -> SterilizationBatch:
    actor = request.user
    hospital_id = resolve_cssd_hospital_id(request)
    _assert_employee_scope(hospital_id, operator, label="Operator")
    if not package_ids:
        raise ValidationError({"package_ids": "At least one packaged set is required."})
    if len(package_ids) != len(set(package_ids)):
        raise ValidationError({"package_ids": "Duplicate package IDs are not allowed."})

    with transaction.atomic():
        locked_eq = SterilizationEquipment.objects.select_for_update().get(id=equipment.id)
        if not locked_eq.is_active:
            raise ValidationError({"equipment": f"Equipment '{locked_eq.name}' is inactive."})
        if locked_eq.operational_status != EquipmentStatus.AVAILABLE:
            raise ValidationError(
                {"equipment": f"Equipment '{locked_eq.name}' is not available ({locked_eq.operational_status})."}
            )
        if sterilization_method != locked_eq.sterilization_method:
            raise ValidationError(
                {
                    "sterilization_method": (
                        f"Selected equipment '{locked_eq.name}' only supports '{locked_eq.sterilization_method}' cycles."
                    )
                }
            )

        packages = list(
            SetAssemblyPackage.objects.select_for_update(of=("self",))
            .select_related("instrument_set", "decontamination_order__receipt__source_department")
            .filter(id__in=package_ids)
        )
        if len(packages) != len(set(package_ids)):
            raise ValidationError({"package_ids": "One or more packages were not found."})
        today = timezone.localdate()
        for pkg in packages:
            if (
                hospital_id is not None
                and pkg.decontamination_order is not None
                and pkg.decontamination_order.receipt.source_department.hospital_id != hospital_id
            ):
                raise PermissionDenied(
                    f"Package {pkg.package_code} belongs to a different hospital."
                )
            if not pkg.instrument_set.is_active:
                raise ValidationError(
                    {"package_ids": f"Instrument set for package {pkg.package_code} is inactive."}
                )
            if pkg.assembly_status != AssemblyStatus.PACKAGED:
                raise ValidationError(
                    {
                        "package_ids": (
                            f"Package {pkg.package_code} is '{pkg.assembly_status}' and cannot be loaded."
                        )
                    }
                )
            if pkg.expiry_date is not None and pkg.expiry_date < today:
                raise ValidationError(
                    {"package_ids": f"Package {pkg.package_code} is past its expiry date."}
                )

        batch_code, _, _ = allocate_sequence_number(
            "CSSD_BATCH", default_prefix="SBAT", default_padding=5
        )
        batch = SterilizationBatch.objects.create(
            batch_code=batch_code,
            equipment=locked_eq,
            sterilization_method=sterilization_method,
            operator=operator,
            cycle_status=CycleStatus.LOADED,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        batch.packages.set(packages)

        SetAssemblyPackage.objects.filter(id__in=[p.id for p in packages]).update(
            assembly_status=AssemblyStatus.IN_CYCLE, updated_by_id=actor.id
        )
        locked_eq.operational_status = EquipmentStatus.IN_USE
        locked_eq.updated_by_id = actor.id
        locked_eq.save(update_fields=["operational_status", "updated_by_id", "updated_at"])

        record_audit_event(
            request=request,
            actor_user=actor,
            action="cssd.batch.created",
            module_code="FR-CSSD",
            resource_type="SterilizationBatch",
            resource_id=batch.id,
            after_snapshot={
                "batch_code": batch.batch_code,
                "equipment_code": locked_eq.equipment_code,
                "packages_count": len(packages),
            },
        )
    return batch


def advance_sterilization_cycle(
    *,
    request,
    batch: SterilizationBatch,
    cycle_status: str,
    physical_params_ok: bool | None = None,
    chemical_indicator_result: str | None = None,
    biological_indicator_result: str | None = None,
    monitoring_notes: str = "",
) -> SterilizationBatch:
    actor = request.user
    now = timezone.now()
    if cycle_status in {CycleStatus.RELEASED, CycleStatus.REJECTED, CycleStatus.RECALLED}:
        raise ValidationError(
            {
                "cycle_status": (
                    f"Use the dedicated batch release or recall workflow instead of setting '{cycle_status}' directly."
                )
            }
        )

    with transaction.atomic():
        locked = (
            SterilizationBatch.objects.select_for_update(of=("self",))
            .select_related("equipment")
            .get(id=batch.id)
        )
        prev_status = locked.cycle_status
        if prev_status in {CycleStatus.RELEASED, CycleStatus.REJECTED, CycleStatus.RECALLED}:
            raise ValidationError({"cycle_status": "Finalized batch cannot be modified."})
        if cycle_status not in ALLOWED_CYCLE_TRANSITIONS.get(prev_status, set()):
            raise ValidationError(
                {"cycle_status": f"Invalid cycle transition from '{prev_status}' to '{cycle_status}'."}
            )

        next_phys = (
            physical_params_ok if physical_params_ok is not None else locked.physical_params_ok
        )
        next_chem = (
            chemical_indicator_result
            if chemical_indicator_result is not None
            else locked.chemical_indicator_result
        )
        next_bio = (
            biological_indicator_result
            if biological_indicator_result is not None
            else locked.biological_indicator_result
        )

        if cycle_status == CycleStatus.PASSED:
            if not next_phys:
                raise ValidationError(
                    {"physical_params_ok": "Physical cycle parameters must be verified to pass monitoring."}
                )
            if next_chem != IndicatorResult.PASS:
                raise ValidationError(
                    {"chemical_indicator_result": "Chemical indicator must PASS before marking cycle passed."}
                )
            if next_bio not in {IndicatorResult.PASS, IndicatorResult.NOT_REQUIRED}:
                raise ValidationError(
                    {
                        "biological_indicator_result": (
                            "Biological indicator must PASS or be not required before marking cycle passed."
                        )
                    }
                )

        if cycle_status == CycleStatus.RUNNING and locked.started_at is None:
            locked.started_at = now
        elif cycle_status in {
            CycleStatus.COMPLETED,
            CycleStatus.MONITORING_PENDING,
            CycleStatus.PASSED,
            CycleStatus.FAILED,
        }:
            if locked.completed_at is None:
                locked.completed_at = now
            eq = SterilizationEquipment.objects.select_for_update().get(id=locked.equipment_id)
            if eq.operational_status == EquipmentStatus.IN_USE:
                eq.operational_status = EquipmentStatus.AVAILABLE
                eq.save(update_fields=["operational_status", "updated_at"])

        locked.physical_params_ok = next_phys
        locked.chemical_indicator_result = next_chem
        locked.biological_indicator_result = next_bio
        if monitoring_notes:
            locked.monitoring_notes = monitoring_notes

        locked.cycle_status = cycle_status
        locked.updated_by_id = actor.id
        locked.save()

        if cycle_status == CycleStatus.FAILED:
            locked.packages.update(assembly_status=AssemblyStatus.QUARANTINED)

        record_audit_event(
            request=request,
            actor_user=actor,
            action=f"cssd.batch.cycle.{cycle_status}",
            module_code="FR-CSSD",
            resource_type="SterilizationBatch",
            resource_id=locked.id,
            before_snapshot={"cycle_status": prev_status},
            after_snapshot={
                "cycle_status": locked.cycle_status,
                "physical_params_ok": locked.physical_params_ok,
                "chemical_indicator": locked.chemical_indicator_result,
                "biological_indicator": locked.biological_indicator_result,
            },
        )
    return locked


def release_or_reject_batch(
    *,
    request,
    batch: SterilizationBatch,
    decision: str,
    remarks: str = "",
    rejection_reason: str = "",
) -> SterilizationBatch:
    actor = request.user
    now = timezone.now()
    if decision not in {CycleStatus.RELEASED, CycleStatus.REJECTED}:
        raise ValidationError({"decision": "Decision must be 'released' or 'rejected'."})

    with transaction.atomic():
        locked = SterilizationBatch.objects.select_for_update().get(id=batch.id)
        if locked.cycle_status in {CycleStatus.RELEASED, CycleStatus.REJECTED, CycleStatus.RECALLED}:
            raise ValidationError({"decision": "Batch has already been finalized."})

        if decision == CycleStatus.RELEASED:
            if locked.cycle_status not in {
                CycleStatus.COMPLETED,
                CycleStatus.MONITORING_PENDING,
                CycleStatus.PASSED,
            }:
                raise ValidationError(
                    {
                        "decision": (
                            f"Batch in '{locked.cycle_status}' state cannot be released; complete sterilization and monitoring first."
                        )
                    }
                )
            if not locked.physical_params_ok:
                raise ValidationError(
                    {"physical_params_ok": "Physical cycle parameters must be verified before release."}
                )
            if locked.chemical_indicator_result != IndicatorResult.PASS:
                raise ValidationError(
                    {"chemical_indicator_result": "Chemical indicator must PASS before release."}
                )
            if locked.biological_indicator_result not in {
                IndicatorResult.PASS,
                IndicatorResult.NOT_REQUIRED,
            }:
                raise ValidationError(
                    {
                        "biological_indicator_result": (
                            "Biological indicator must PASS (or be marked not required) before release."
                        )
                    }
                )
            today = timezone.localdate()
            if locked.packages.filter(expiry_date__lt=today).exists():
                raise ValidationError(
                    {"decision": "Batch contains expired packages and cannot be released."}
                )
            locked.cycle_status = CycleStatus.RELEASED
            locked.released_by_id = actor.id
            locked.released_at = now
            locked.release_remarks = remarks
            locked.packages.update(assembly_status=AssemblyStatus.STERILE_STORED)
        else:
            if not rejection_reason.strip():
                raise ValidationError({"rejection_reason": "Rejection reason is required."})
            locked.cycle_status = CycleStatus.REJECTED
            locked.released_by_id = actor.id
            locked.released_at = now
            locked.rejection_reason = rejection_reason.strip()
            locked.packages.update(assembly_status=AssemblyStatus.QUARANTINED)
            eq = SterilizationEquipment.objects.select_for_update().get(id=locked.equipment_id)
            if eq.operational_status == EquipmentStatus.IN_USE:
                eq.operational_status = EquipmentStatus.AVAILABLE
                eq.save(update_fields=["operational_status", "updated_at"])

        locked.updated_by_id = actor.id
        locked.save()

        record_audit_event(
            request=request,
            actor_user=actor,
            action=f"cssd.batch.{decision}",
            module_code="FR-CSSD",
            resource_type="SterilizationBatch",
            resource_id=locked.id,
            after_snapshot={
                "cycle_status": locked.cycle_status,
                "released_by_id": str(actor.id),
            },
        )
    return locked


def expire_package(*, request, package: SetAssemblyPackage) -> SetAssemblyPackage:
    actor = request.user
    hospital_id = resolve_cssd_hospital_id(request)
    with transaction.atomic():
        locked = (
            SetAssemblyPackage.objects.select_for_update(of=("self",))
            .select_related("decontamination_order__receipt__source_department")
            .get(id=package.id)
        )
        if (
            hospital_id is not None
            and locked.decontamination_order is not None
            and locked.decontamination_order.receipt.source_department.hospital_id != hospital_id
        ):
            raise PermissionDenied("Package belongs to a different hospital.")
        if locked.assembly_status == AssemblyStatus.RECALLED:
            raise ValidationError({"assembly_status": "Recalled packages cannot be marked expired."})
        if locked.assembly_status == AssemblyStatus.IN_CYCLE:
            raise ValidationError({"assembly_status": "Packages inside an active cycle cannot be expired."})
        prev_status = locked.assembly_status
        locked.assembly_status = AssemblyStatus.EXPIRED
        locked.updated_by_id = actor.id
        locked.save(update_fields=["assembly_status", "updated_by_id", "updated_at"])
        record_audit_event(
            request=request,
            actor_user=actor,
            action="cssd.package.expired",
            module_code="FR-CSSD",
            resource_type="SetAssemblyPackage",
            resource_id=locked.id,
            before_snapshot={"assembly_status": prev_status},
            after_snapshot={"assembly_status": locked.assembly_status},
        )
    return locked


def distribute_sterile_package(*, request, validated_data: dict) -> SterileDistribution:
    actor = request.user
    hospital_id = resolve_cssd_hospital_id(request)
    dest_dept = validated_data["destination_department"]
    _assert_department_scope(hospital_id, dest_dept, label="Destination department")
    _assert_employee_scope(hospital_id, validated_data.get("issued_by"), label="Issued by")

    with transaction.atomic():
        pkg = (
            SetAssemblyPackage.objects.select_for_update(of=("self",))
            .select_related("decontamination_order__receipt__source_department")
            .get(id=validated_data["package"].id)
        )
        batch = SterilizationBatch.objects.select_for_update().get(id=validated_data["batch"].id)

        if (
            hospital_id is not None
            and pkg.decontamination_order is not None
            and pkg.decontamination_order.receipt.source_department.hospital_id != hospital_id
        ):
            raise PermissionDenied("Package belongs to a different hospital.")
        if batch.cycle_status != CycleStatus.RELEASED or batch.recalls.exists():
            raise ValidationError(
                {"batch": f"Cannot distribute from unreleased/recalled batch ({batch.cycle_status})."}
            )
        if not batch.packages.filter(id=pkg.id).exists():
            raise ValidationError(
                {"batch": f"Package {pkg.package_code} was not sterilized in batch {batch.batch_code}."}
            )
        if pkg.assembly_status != AssemblyStatus.STERILE_STORED:
            raise ValidationError(
                {"package": f"Package {pkg.package_code} is '{pkg.assembly_status}', not in sterile storage."}
            )
        if pkg.expiry_date is None:
            raise ValidationError(
                {"package": f"Package {pkg.package_code} has no recorded expiry date."}
            )
        if pkg.expiry_date < timezone.localdate():
            raise ValidationError({"package": f"Package {pkg.package_code} has expired."})

        dist_code, _, _ = allocate_sequence_number(
            "CSSD_DIST", default_prefix="CDIS", default_padding=5
        )
        dist = SterileDistribution(
            distribution_code=dist_code,
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        _full_clean_drf(dist)
        dist.save()

        pkg.assembly_status = AssemblyStatus.ISSUED
        pkg.updated_by_id = actor.id
        pkg.save(update_fields=["assembly_status", "updated_by_id", "updated_at"])

        record_audit_event(
            request=request,
            actor_user=actor,
            action="cssd.distribution.issued",
            module_code="FR-CSSD",
            resource_type="SterileDistribution",
            resource_id=dist.id,
            after_snapshot={
                "distribution_code": dist.distribution_code,
                "package_code": pkg.package_code,
                "batch_code": batch.batch_code,
                "department_id": str(dist.destination_department_id),
            },
        )
    return dist


def acknowledge_distribution(
    *, request, distribution: SterileDistribution, received_by=None, remarks: str = ""
) -> SterileDistribution:
    actor = request.user
    hospital_id = resolve_cssd_hospital_id(request)
    _assert_employee_scope(hospital_id, received_by, label="Received by")
    now = timezone.now()
    with transaction.atomic():
        locked = (
            SterileDistribution.objects.select_for_update(of=("self",))
            .select_related("destination_department", "package", "batch")
            .get(id=distribution.id)
        )
        if hospital_id is not None and locked.destination_department.hospital_id != hospital_id:
            raise PermissionDenied("Distribution belongs to a different hospital.")
        if locked.acknowledged_at is not None:
            raise ValidationError({"distribution": "Distribution has already been acknowledged."})
        if (
            locked.batch.cycle_status == CycleStatus.RECALLED
            or locked.package.assembly_status == AssemblyStatus.RECALLED
        ):
            raise ValidationError(
                {"distribution": "Recalled distribution cannot be acknowledged for clinical use."}
            )
        locked.acknowledged_at = now
        if received_by is not None:
            locked.received_by = received_by
        if remarks.strip():
            locked.remarks = (
                f"{locked.remarks}\nAck: {remarks.strip()}".strip()
                if locked.remarks
                else remarks.strip()
            )
        locked.updated_by_id = actor.id
        locked.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="cssd.distribution.acknowledged",
            module_code="FR-CSSD",
            resource_type="SterileDistribution",
            resource_id=locked.id,
            after_snapshot={
                "distribution_code": locked.distribution_code,
                "acknowledged_at": locked.acknowledged_at.isoformat(),
            },
        )
    return locked


def record_return_and_reprocess(*, request, validated_data: dict) -> CssdReturn:
    actor = request.user
    hospital_id = resolve_cssd_hospital_id(request)
    ret_dept = validated_data["returning_department"]
    _assert_department_scope(hospital_id, ret_dept, label="Returning department")

    with transaction.atomic():
        pkg = (
            SetAssemblyPackage.objects.select_for_update(of=("self",))
            .select_related("decontamination_order__receipt__source_department")
            .get(id=validated_data["package"].id)
        )
        if (
            hospital_id is not None
            and pkg.decontamination_order is not None
            and pkg.decontamination_order.receipt.source_department.hospital_id != hospital_id
        ):
            raise PermissionDenied("Package belongs to a different hospital.")
        if pkg.assembly_status not in {
            AssemblyStatus.ISSUED,
            AssemblyStatus.RECALLED,
            AssemblyStatus.EXPIRED,
            AssemblyStatus.STERILE_STORED,
        }:
            raise ValidationError(
                {
                    "package": (
                        f"Package {pkg.package_code} in status '{pkg.assembly_status}' cannot be returned."
                    )
                }
            )
        ret_code, _, _ = allocate_sequence_number(
            "CSSD_RET", default_prefix="CRET", default_padding=5
        )
        ret = CssdReturn(
            return_code=ret_code,
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        _full_clean_drf(ret)
        ret.save()

        # Returned instruments always enter quarantine — never sterile storage directly
        pkg.assembly_status = AssemblyStatus.QUARANTINED
        pkg.updated_by_id = actor.id
        pkg.save(update_fields=["assembly_status", "updated_by_id", "updated_at"])

        if ret.reprocessing_triggered:
            receive_dirty_instruments(
                request=request,
                validated_data={
                    "source_department": ret.returning_department,
                    "source_location": "Returned for Reprocessing",
                    "received_at": ret.returned_at,
                    "instrument_set": pkg.instrument_set,
                    "expected_quantity": 1,
                    "received_quantity": 1,
                    "condition_on_receipt": ret.return_condition,
                    "remarks": f"Reprocessing triggered by return {ret.return_code}: {ret.reason}",
                },
            )

        record_audit_event(
            request=request,
            actor_user=actor,
            action="cssd.return.recorded",
            module_code="FR-CSSD",
            resource_type="CssdReturn",
            resource_id=ret.id,
            after_snapshot={"return_code": ret.return_code, "package_code": pkg.package_code},
        )
    return ret


def initiate_recall(*, request, batch: SterilizationBatch, reason: str) -> CssdRecall:
    actor = request.user
    now = timezone.now()
    if not reason.strip():
        raise ValidationError({"reason": "Recall reason is required."})

    with transaction.atomic():
        locked_batch = SterilizationBatch.objects.select_for_update().get(id=batch.id)
        if locked_batch.cycle_status == CycleStatus.RECALLED or locked_batch.recalls.exists():
            raise ValidationError({"batch": f"Batch {locked_batch.batch_code} has already been recalled."})
        locked_batch.cycle_status = CycleStatus.RECALLED
        locked_batch.updated_by_id = actor.id
        locked_batch.save(update_fields=["cycle_status", "updated_by_id", "updated_at"])

        locked_batch.packages.update(assembly_status=AssemblyStatus.RECALLED)
        eq = SterilizationEquipment.objects.select_for_update().get(id=locked_batch.equipment_id)
        if eq.operational_status == EquipmentStatus.IN_USE:
            eq.operational_status = EquipmentStatus.AVAILABLE
            eq.save(update_fields=["operational_status", "updated_at"])

        affected_depts = list(
            SterileDistribution.objects.filter(batch=locked_batch)
            .values_list("destination_department__name", flat=True)
            .distinct()
        )

        recall_code, _, _ = allocate_sequence_number(
            "CSSD_REC_CALL", default_prefix="RCAL", default_padding=5
        )
        recall = CssdRecall.objects.create(
            recall_code=recall_code,
            batch=locked_batch,
            reason=reason.strip(),
            initiated_by_id=actor.id,
            initiated_at=now,
            status=RecallStatus.NOTIFIED if affected_depts else RecallStatus.QUARANTINED,
            affected_departments=affected_depts,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )

        record_audit_event(
            request=request,
            actor_user=actor,
            action="cssd.batch.recalled",
            module_code="FR-CSSD",
            resource_type="CssdRecall",
            resource_id=recall.id,
            after_snapshot={
                "recall_code": recall.recall_code,
                "batch_code": locked_batch.batch_code,
                "affected_departments": affected_depts,
            },
        )
    return recall


def advance_recall(
    *, request, recall: CssdRecall, status: str, disposition_notes: str = ""
) -> CssdRecall:
    actor = request.user
    with transaction.atomic():
        locked = (
            CssdRecall.objects.select_for_update(of=("self",))
            .select_related("batch")
            .get(id=recall.id)
        )
        prev_status = locked.status
        if status not in ALLOWED_RECALL_TRANSITIONS.get(prev_status, set()):
            raise ValidationError(
                {"status": f"Invalid recall transition from '{prev_status}' to '{status}'."}
            )
        if status == RecallStatus.CLOSED:
            unquarantined = locked.batch.packages.exclude(
                assembly_status__in=[
                    AssemblyStatus.RECALLED,
                    AssemblyStatus.QUARANTINED,
                    AssemblyStatus.EXPIRED,
                ]
            ).exists()
            if unquarantined:
                raise ValidationError(
                    {
                        "status": (
                            "All recalled packages must be returned or quarantined before closing the recall."
                        )
                    }
                )
            if not disposition_notes.strip() and not locked.disposition_notes.strip():
                raise ValidationError(
                    {"disposition_notes": "Disposition notes are required when closing a recall."}
                )
        if disposition_notes.strip():
            locked.disposition_notes = disposition_notes.strip()
        locked.status = status
        locked.updated_by_id = actor.id
        locked.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action=f"cssd.recall.{status}",
            module_code="FR-CSSD",
            resource_type="CssdRecall",
            resource_id=locked.id,
            before_snapshot={"status": prev_status},
            after_snapshot={"status": locked.status},
        )
    return locked
