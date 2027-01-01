"""Recheck canonical clinical records before issuing an invoice."""
from django.apps import apps


def source_valid(charge, lock=False):
    def rows(model):
        query = apps.get_model(model).objects.all()
        return query.select_for_update() if lock else query

    module = charge.source_module
    key = charge.source_record_id
    scope = {"hospital_id": charge.hospital_id, "patient_id": charge.patient_id}
    if module == "FR-OPD":
        return key == charge.encounter_id and rows("opd.Encounter").filter(
            pk=key, patient_id=charge.patient_id, department__hospital_id=charge.hospital_id,
        ).exists()
    if module == "FR-IPD":
        return key == charge.admission_id and rows("ipd.AdmissionChargeRecord").filter(
            admission_id=key, is_reversed=False, admission__hospital_id=charge.hospital_id,
            admission__cancelled_at__isnull=True, patient_id=charge.patient_id,
            charge_key=charge.charge_key, service_id=charge.service_id, quantity=charge.quantity,
        ).exists()
    if module == "FR-NUR":
        return rows("nursing.NursingCareTask").filter(
            pk=key, admission_id=charge.admission_id, admission__hospital_id=charge.hospital_id,
            admission__patient_id=charge.patient_id, status="completed", completed_at__isnull=False,
        ).exists()
    if module in ("FR-LAB", "FR-RAD"):
        context = {"order__hospital_id": charge.hospital_id, "order__patient_id": charge.patient_id,
                   "order__encounter_id": charge.encounter_id, "order__cancelled_at__isnull": True}
        if module == "FR-LAB":
            return rows("laboratory.LabOrderItem").filter(
                pk=key, test__service_id=charge.service_id, **context
            ).exclude(status="cancelled").exists()
        return rows("radiology.ImagingReport").filter(
            pk=key, hospital_id=charge.hospital_id, order__procedure__service_id=charge.service_id, **context
        ).exists()
    if module in ("FR-OT", "FR-ER"):
        model = "operation_theatre.OtSurgery" if module == "FR-OT" else "emergency.EmergencyStatOrder"
        return rows(model).filter(pk=key, encounter_id=charge.encounter_id, **scope).exclude(
            status="cancelled"
        ).exists()
    if module == "FR-PHM":
        from apps.inventory.models import StockMovementType

        movement = rows("inventory.StockMovement").filter(
            pk=key, hospital_id=charge.hospital_id, source_module=module,
            reference_type="Dispensation", movement_type=StockMovementType.ISSUE,
            quantity_delta=-charge.quantity,
        ).first()
        return bool(movement and rows("prescriptions.PrescriptionItem").filter(
            pk=movement.reference_id, prescription__patient_id=charge.patient_id,
            prescription__encounter_id=charge.encounter_id,
        ).exists())
    return True
