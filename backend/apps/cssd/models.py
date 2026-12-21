from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.administration.models import Department
from apps.common.models import DecoupledAuditableModel
from apps.hr.models import Employee


class SterilizationMethod(models.TextChoices):
    STEAM = "steam", "Steam Sterilization (Autoclave)"
    ETO = "eto", "Ethylene Oxide (EtO)"
    PLASMA_H2O2 = "plasma_h2o2", "Hydrogen Peroxide Gas Plasma"
    DRY_HEAT = "dry_heat", "Dry Heat"
    CHEMICAL = "chemical", "Chemical Sterilant"


class InstrumentProcessingStatus(models.TextChoices):
    AVAILABLE_STERILE = "available_sterile", "Available Sterile"
    DIRTY_RECEIVED = "dirty_received", "Dirty Received"
    IN_DECONTAMINATION = "in_decontamination", "In Decontamination"
    INSPECTED = "inspected", "Inspected"
    ASSEMBLED = "assembled", "Assembled"
    PACKAGED = "packaged", "Packaged"
    IN_STERILIZATION = "in_sterilization", "In Sterilization"
    QUARANTINED = "quarantined", "Quarantined"
    DAMAGED = "damaged", "Damaged / Out of Service"


class EquipmentStatus(models.TextChoices):
    AVAILABLE = "available", "Available"
    IN_USE = "in_use", "In Use"
    MAINTENANCE = "maintenance", "Under Maintenance"
    OUT_OF_SERVICE = "out_of_service", "Out of Service"


class ReceiptCondition(models.TextChoices):
    GOOD = "good", "Intact / Expected Condition"
    SOILED = "soiled", "Heavily Soiled"
    DAMAGED = "damaged", "Damaged"
    INCOMPLETE = "incomplete", "Missing Items"


class ReceiptStatus(models.TextChoices):
    RECEIVED = "received", "Received"
    VERIFIED = "verified", "Verified"
    DISCREPANCY = "discrepancy", "Discrepancy Noted"


class DecontaminationStatus(models.TextChoices):
    PENDING = "pending", "Pending Decontamination"
    IN_PROGRESS = "in_progress", "In Decontamination"
    COMPLETED = "completed", "Decontamination Completed"
    INSPECTION_PASSED = "inspection_passed", "Inspection Passed"
    INSPECTION_FAILED = "inspection_failed", "Inspection Failed"
    REPROCESSING_REQUIRED = "reprocessing_required", "Reprocessing Required"


class PackagingType(models.TextChoices):
    POUCH = "pouch", "Sterilization Pouch"
    WRAP = "wrap", "CSR Wrap"
    RIGID_CONTAINER = "rigid_container", "Rigid Sterilization Container"
    TRAY = "tray", "Wrapped Instrument Tray"


class AssemblyStatus(models.TextChoices):
    ASSEMBLED = "assembled", "Assembled"
    INCOMPLETE_EXCEPTION = "incomplete_exception", "Incomplete (Approved Exception)"
    PACKAGED = "packaged", "Packaged"
    IN_CYCLE = "in_cycle", "In Sterilization Cycle"
    STERILE_STORED = "sterile_stored", "Sterile Storage"
    ISSUED = "issued", "Issued / Distributed"
    QUARANTINED = "quarantined", "Quarantined"
    RECALLED = "recalled", "Recalled"
    EXPIRED = "expired", "Expired"


class CycleStatus(models.TextChoices):
    CREATED = "created", "Created"
    LOADED = "loaded", "Loaded"
    RUNNING = "running", "Running"
    COMPLETED = "completed", "Cycle Completed"
    MONITORING_PENDING = "monitoring_pending", "Monitoring Pending"
    PASSED = "passed", "Monitoring Passed"
    FAILED = "failed", "Failed"
    RELEASED = "released", "Released for Distribution"
    REJECTED = "rejected", "Rejected"
    RECALLED = "recalled", "Recalled"


class IndicatorResult(models.TextChoices):
    PENDING = "pending", "Pending"
    PASS = "pass", "Pass"
    FAIL = "fail", "Fail"
    NOT_REQUIRED = "not_required", "Not Required"


class RecallStatus(models.TextChoices):
    OPEN = "open", "Open"
    NOTIFIED = "notified", "Departments Notified"
    QUARANTINED = "quarantined", "Quarantined"
    CLOSED = "closed", "Closed"


class CssdInstrumentCategory(DecoupledAuditableModel):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")

    class Meta:
        db_table = "cssd_instrument_categories"
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.code} - {self.name}"


class CssdInstrument(DecoupledAuditableModel):
    instrument_code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=160)
    category = models.ForeignKey(
        CssdInstrumentCategory, on_delete=models.PROTECT, related_name="instruments"
    )
    manufacturer = models.CharField(max_length=120, blank=True, default="")
    model_number = models.CharField(max_length=80, blank=True, default="")
    serial_number = models.CharField(max_length=80, blank=True, default="")
    processing_status = models.CharField(
        max_length=28,
        choices=InstrumentProcessingStatus.choices,
        default=InstrumentProcessingStatus.AVAILABLE_STERILE,
    )
    current_location = models.CharField(max_length=160, blank=True, default="CSSD Store")
    description = models.TextField(blank=True, default="")

    class Meta:
        db_table = "cssd_instruments"
        ordering = ["instrument_code"]

    def __str__(self) -> str:
        return f"{self.instrument_code} - {self.name}"


class CssdInstrumentSet(DecoupledAuditableModel):
    set_code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=160)
    category = models.ForeignKey(
        CssdInstrumentCategory, on_delete=models.PROTECT, related_name="instrument_sets"
    )
    default_sterilization_method = models.CharField(
        max_length=24, choices=SterilizationMethod.choices, default=SterilizationMethod.STEAM
    )
    description = models.TextField(blank=True, default="")

    class Meta:
        db_table = "cssd_instrument_sets"
        ordering = ["set_code"]

    def __str__(self) -> str:
        return f"{self.set_code} - {self.name}"


class CssdInstrumentSetItem(DecoupledAuditableModel):
    instrument_set = models.ForeignKey(
        CssdInstrumentSet, on_delete=models.CASCADE, related_name="items"
    )
    instrument = models.ForeignKey(
        CssdInstrument, on_delete=models.PROTECT, related_name="set_memberships"
    )
    required_quantity = models.PositiveSmallIntegerField(default=1)
    is_mandatory = models.BooleanField(default=True)

    class Meta:
        db_table = "cssd_instrument_set_items"
        constraints = [
            models.UniqueConstraint(
                fields=["instrument_set", "instrument"],
                name="uq_cssd_set_instrument",
            )
        ]


class SterilizationEquipment(DecoupledAuditableModel):
    equipment_code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=160)
    sterilization_method = models.CharField(
        max_length=24, choices=SterilizationMethod.choices, default=SterilizationMethod.STEAM
    )
    manufacturer = models.CharField(max_length=120, blank=True, default="")
    model_number = models.CharField(max_length=80, blank=True, default="")
    serial_number = models.CharField(max_length=80, blank=True, default="")
    operational_status = models.CharField(
        max_length=24,
        choices=EquipmentStatus.choices,
        default=EquipmentStatus.AVAILABLE,
        db_index=True,
    )
    last_validated_at = models.DateTimeField(null=True, blank=True)
    next_validation_date = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "cssd_equipment"
        ordering = ["equipment_code"]


class CssdReceipt(DecoupledAuditableModel):
    receipt_code = models.CharField(max_length=30, unique=True)
    source_department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="cssd_receipts"
    )
    source_location = models.CharField(max_length=160, blank=True, default="")
    source_event_id = models.CharField(max_length=120, blank=True, default="")
    sending_employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cssd_sent_receipts",
    )
    receiving_employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cssd_received_receipts",
    )
    received_at = models.DateTimeField()
    instrument_set = models.ForeignKey(
        CssdInstrumentSet,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="receipts",
    )
    instrument = models.ForeignKey(
        CssdInstrument,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="receipts",
    )
    expected_quantity = models.PositiveIntegerField(default=1)
    received_quantity = models.PositiveIntegerField(default=1)
    condition_on_receipt = models.CharField(
        max_length=24, choices=ReceiptCondition.choices, default=ReceiptCondition.SOILED
    )
    container_reference = models.CharField(max_length=80, blank=True, default="")
    remarks = models.TextField(blank=True, default="")
    status = models.CharField(
        max_length=24, choices=ReceiptStatus.choices, default=ReceiptStatus.RECEIVED
    )

    class Meta:
        db_table = "cssd_receipts"
        ordering = ["-received_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["source_event_id"],
                condition=~Q(source_event_id=""),
                name="uq_cssd_receipt_source_event",
            )
        ]

    def clean(self):
        super().clean()
        if not self.instrument_set_id and not self.instrument_id:
            raise ValidationError(
                {"instrument_set": "Either an instrument set or individual instrument is required."}
            )
        if self.expected_quantity <= 0:
            raise ValidationError({"expected_quantity": "Expected quantity must be positive."})
        if self.received_quantity <= 0:
            raise ValidationError({"received_quantity": "Received quantity must be positive."})


class DecontaminationWorkOrder(DecoupledAuditableModel):
    order_code = models.CharField(max_length=30, unique=True)
    receipt = models.ForeignKey(
        CssdReceipt, on_delete=models.PROTECT, related_name="decontamination_orders"
    )
    workstation = models.CharField(max_length=80, blank=True, default="Decon Bay 1")
    cleaning_method = models.CharField(max_length=120, blank=True, default="Ultrasonic + Washer")
    assigned_employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cssd_decon_orders",
    )
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=28,
        choices=DecontaminationStatus.choices,
        default=DecontaminationStatus.PENDING,
        db_index=True,
    )
    inspection_notes = models.TextField(blank=True, default="")
    rejection_reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "cssd_decontamination_orders"
        ordering = ["-created_at"]


class SetAssemblyPackage(DecoupledAuditableModel):
    package_code = models.CharField(max_length=30, unique=True)
    decontamination_order = models.ForeignKey(
        DecontaminationWorkOrder,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="packages",
    )
    instrument_set = models.ForeignKey(
        CssdInstrumentSet, on_delete=models.PROTECT, related_name="packages"
    )
    set_composition_snapshot = models.JSONField(default=list)
    assembled_by = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cssd_assembled_packages",
    )
    inspected_by = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cssd_inspected_packages",
    )
    packaged_by = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cssd_packaged_packages",
    )
    packaging_type = models.CharField(
        max_length=24, choices=PackagingType.choices, default=PackagingType.WRAP
    )
    indicator_strip_code = models.CharField(max_length=60, blank=True, default="")
    assembly_status = models.CharField(
        max_length=28,
        choices=AssemblyStatus.choices,
        default=AssemblyStatus.PACKAGED,
        db_index=True,
    )
    missing_items_notes = models.TextField(blank=True, default="")
    packaged_at = models.DateTimeField()
    expiry_date = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "cssd_packages"
        ordering = ["-packaged_at", "-created_at"]


class SterilizationBatch(DecoupledAuditableModel):
    batch_code = models.CharField(max_length=30, unique=True)
    equipment = models.ForeignKey(
        SterilizationEquipment, on_delete=models.PROTECT, related_name="batches"
    )
    sterilization_method = models.CharField(
        max_length=24, choices=SterilizationMethod.choices, default=SterilizationMethod.STEAM
    )
    operator = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cssd_sterilization_batches",
    )
    packages = models.ManyToManyField(
        SetAssemblyPackage, related_name="sterilization_batches", blank=True
    )
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cycle_status = models.CharField(
        max_length=28,
        choices=CycleStatus.choices,
        default=CycleStatus.CREATED,
        db_index=True,
    )
    physical_params_ok = models.BooleanField(default=False)
    chemical_indicator_result = models.CharField(
        max_length=20, choices=IndicatorResult.choices, default=IndicatorResult.PENDING
    )
    biological_indicator_result = models.CharField(
        max_length=20, choices=IndicatorResult.choices, default=IndicatorResult.PENDING
    )
    monitoring_notes = models.TextField(blank=True, default="")
    released_by_id = models.UUIDField(null=True, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)
    release_remarks = models.TextField(blank=True, default="")
    rejection_reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "cssd_sterilization_batches"
        ordering = ["-created_at"]

    def delete(self, *args, **kwargs):
        raise PermissionError("Sterilization batch records are immutable and cannot be deleted.")


class SterileDistribution(DecoupledAuditableModel):
    distribution_code = models.CharField(max_length=30, unique=True)
    package = models.ForeignKey(
        SetAssemblyPackage, on_delete=models.PROTECT, related_name="distributions"
    )
    batch = models.ForeignKey(
        SterilizationBatch, on_delete=models.PROTECT, related_name="distributions"
    )
    destination_department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="cssd_distributions"
    )
    destination_location = models.CharField(max_length=160, blank=True, default="")
    issued_by = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cssd_issued_distributions",
    )
    received_by = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cssd_received_distributions",
    )
    issued_at = models.DateTimeField()
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    remarks = models.TextField(blank=True, default="")

    class Meta:
        db_table = "cssd_distributions"
        ordering = ["-issued_at", "-created_at"]


class CssdReturn(DecoupledAuditableModel):
    return_code = models.CharField(max_length=30, unique=True)
    package = models.ForeignKey(
        SetAssemblyPackage, on_delete=models.PROTECT, related_name="returns"
    )
    returning_department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="cssd_returns"
    )
    return_condition = models.CharField(
        max_length=24, choices=ReceiptCondition.choices, default=ReceiptCondition.SOILED
    )
    reason = models.TextField()
    returned_at = models.DateTimeField()
    reprocessing_triggered = models.BooleanField(default=False)

    class Meta:
        db_table = "cssd_returns"
        ordering = ["-returned_at", "-created_at"]


class CssdRecall(DecoupledAuditableModel):
    recall_code = models.CharField(max_length=30, unique=True)
    batch = models.ForeignKey(
        SterilizationBatch, on_delete=models.PROTECT, related_name="recalls"
    )
    reason = models.TextField()
    initiated_by_id = models.UUIDField()
    initiated_at = models.DateTimeField()
    status = models.CharField(
        max_length=20, choices=RecallStatus.choices, default=RecallStatus.OPEN
    )
    affected_departments = models.JSONField(default=list)
    disposition_notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "cssd_recalls"
        ordering = ["-initiated_at", "-created_at"]
