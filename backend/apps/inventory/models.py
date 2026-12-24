import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.administration.models import Department, HospitalProfile


class NonDeletableInventoryQuerySet(models.QuerySet):
    """Block bulk hard deletion on authoritative FR-INV masters and operational records."""

    def delete(self):
        raise PermissionError(
            f"{self.model.__name__} records cannot be hard-deleted (FR-INV)."
        )


class NonDeletableInventoryManager(models.Manager):
    def get_queryset(self):
        return NonDeletableInventoryQuerySet(self.model, using=self._db)


class AppendOnlyInventoryQuerySet(NonDeletableInventoryQuerySet):
    """Block bulk updates and deletes on append-only stock movement ledger rows."""

    def update(self, **kwargs):
        raise PermissionError(
            f"{self.model.__name__} records are append-only and cannot be updated (FR-INV)."
        )


class AppendOnlyInventoryManager(models.Manager):
    def get_queryset(self):
        return AppendOnlyInventoryQuerySet(self.model, using=self._db)


class NonDeletableInventoryModel(models.Model):
    objects = NonDeletableInventoryManager()

    class Meta:
        abstract = True

    def delete(self, *args, **kwargs):
        raise PermissionError(
            f"{self.__class__.__name__} records cannot be hard-deleted (FR-INV)."
        )


class StoreType(models.TextChoices):
    PHARMACY = "pharmacy", "Pharmacy"
    GENERAL = "general", "General"
    CENTRAL = "central", "Central"
    DEPARTMENT = "department", "Department"


class StockBatchStatus(models.TextChoices):
    AVAILABLE = "available", "Available"
    QUARANTINED = "quarantined", "Quarantined"
    EXPIRED = "expired", "Expired"
    BLOCKED = "blocked", "Blocked"
    DISPOSED = "disposed", "Disposed"


class StockMovementType(models.TextChoices):
    OPENING_STOCK = "opening_stock", "Opening Stock"
    RECEIPT = "receipt", "Receipt"
    RESERVATION = "reservation", "Reservation"
    RESERVATION_RELEASE = "reservation_release", "Reservation Release"
    ISSUE = "issue", "Issue"
    CONSUMPTION = "consumption", "Consumption"
    TRANSFER_OUT = "transfer_out", "Transfer Out"
    TRANSFER_IN = "transfer_in", "Transfer In"
    RETURN_IN = "return_in", "Return In"
    RETURN_OUT = "return_out", "Return Out (Supplier)"
    QUARANTINE = "quarantine", "Quarantine"
    QUARANTINE_RELEASE = "quarantine_release", "Quarantine Release"
    DISPOSAL = "disposal", "Disposal"
    ADJUSTMENT_GAIN = "adjustment_gain", "Adjustment Gain"
    ADJUSTMENT_LOSS = "adjustment_loss", "Adjustment Loss"

class TransferStatus(models.TextChoices):
    COMPLETED = "completed", "Completed (legacy)"
    DISPATCHED = "dispatched", "Dispatched / in transit"
    PARTIALLY_RECEIVED = "partially_received", "Partially received"
    DISCREPANCY = "discrepancy", "Discrepancy pending"


class TransferDiscrepancyKind(models.TextChoices):
    DAMAGED = "damaged", "Damaged"
    MISSING = "missing", "Missing"


class TransferDiscrepancyStatus(models.TextChoices):
    OPEN = "open", "Open"
    RESOLVED = "resolved", "Resolved"


class TransferDiscrepancyResolution(models.TextChoices):
    RETURN_TO_SOURCE = "return_to_source", "Return to source"
    QUARANTINE = "quarantine", "Quarantine"
    DISPOSAL = "disposal", "Dispose"


class ReservationStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    PARTIALLY_FULFILLED = "partially_fulfilled", "Partially Fulfilled"
    FULFILLED = "fulfilled", "Fulfilled"
    RELEASED = "released", "Released"
    EXPIRED = "expired", "Expired"


class IssueRequestStatus(models.TextChoices):
    SUBMITTED = "submitted", "Submitted"
    PARTIALLY_ISSUED = "partially_issued", "Partially Issued"
    ISSUED = "issued", "Issued"
    REJECTED = "rejected", "Rejected"
    CANCELLED = "cancelled", "Cancelled"


class IssueRequestPriority(models.TextChoices):
    NORMAL = "normal", "Normal"
    URGENT = "urgent", "Urgent"


class ReturnSource(models.TextChoices):
    DEPARTMENT = "department", "Department"
    PHARMACY = "pharmacy", "Pharmacy"
    OT = "ot", "Operation Theatre"
    WARD = "ward", "Ward / Nursing"


class ReturnDisposition(models.TextChoices):
    RESTOCK = "restock", "Restock"
    QUARANTINE = "quarantine", "Quarantine"
    DISPOSE = "dispose", "Dispose"


class VerificationStatus(models.TextChoices):
    SCHEDULED = "scheduled", "Scheduled"
    IN_PROGRESS = "in_progress", "In Progress"
    SUBMITTED = "submitted", "Submitted"
    RECOUNT_REQUIRED = "recount_required", "Recount Required"
    UNDER_REVIEW = "under_review", "Under Review"
    ADJUSTMENTS_PENDING = "adjustments_pending", "Adjustments Pending"
    COMPLETED = "completed", "Completed"

class VerificationType(models.TextChoices):
    AD_HOC = "ad_hoc", "Ad hoc"
    SCHEDULED = "scheduled", "Scheduled"


class AdjustmentType(models.TextChoices):
    GAIN = "gain", "Positive Adjustment"
    LOSS = "loss", "Negative Adjustment"
    WRITE_OFF = "write_off", "Damaged / Expiry Write-Off"


class AdjustmentStatus(models.TextChoices):
    PENDING_APPROVAL = "pending_approval", "Pending Approval"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"


class InventoryCategory(NonDeletableInventoryModel):
    """Master inventory item category metadata (FR-INV)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="inventory_categories",
    )
    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=255, blank=True, default="")
    default_is_batch_tracked = models.BooleanField(default=True)
    default_is_expiry_tracked = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_inventory_categories",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_categories"
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.code} — {self.name}"


class Store(NonDeletableInventoryModel):
    """Hospital physical or departmental store (FR-INV)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="inventory_stores",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="inventory_stores",
    )
    store_code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=120)
    location_description = models.CharField(max_length=200, blank=True, null=True)
    store_type = models.CharField(max_length=40, choices=StoreType.choices)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "stores"
        ordering = ["store_code"]

    def __str__(self) -> str:
        return f"{self.store_code} — {self.name}"


class StoreUserAssignment(NonDeletableInventoryModel):
    """Explicit operator store assignment enforcing R-13 store isolation (FR-INV)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    store = models.ForeignKey(
        Store,
        on_delete=models.PROTECT,
        related_name="user_assignments",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="inventory_store_assignments",
    )
    can_view = models.BooleanField(default=True)
    can_transact = models.BooleanField(default=True)
    can_approve_adjustment = models.BooleanField(default=False)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="assigned_inventory_store_users",
    )
    assigned_at = models.DateTimeField(default=timezone.now)
    revoked_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    notes = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_store_user_assignments"
        ordering = ["store__store_code", "user__username"]
        constraints = [
            models.UniqueConstraint(
                fields=["store", "user"],
                condition=Q(is_active=True, revoked_at__isnull=True),
                name="uq_inv_active_store_user",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.store.store_code}:{self.user_id}"


class InventoryItem(NonDeletableInventoryModel):
    """Canonical inventory SKU master (FR-INV)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    item_code = models.CharField(max_length=60, unique=True)
    item_name = models.CharField(max_length=180)
    category = models.CharField(max_length=60)
    category_ref = models.ForeignKey(
        InventoryCategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="items",
    )
    unit_of_measure = models.CharField(max_length=30)
    reorder_level = models.DecimalField(max_digits=12, decimal_places=3)
    maximum_level = models.DecimalField(
        max_digits=12, decimal_places=3, null=True, blank=True
    )
    fefo_enabled = models.BooleanField(default=True)
    is_batch_tracked = models.BooleanField(default=False)
    is_expiry_tracked = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_items"
        ordering = ["item_code"]
        constraints = [
            models.CheckConstraint(
                condition=Q(reorder_level__gte=0),
                name="ck_inventory_item_reorder_nonneg",
            ),
            models.CheckConstraint(
                condition=Q(maximum_level__isnull=True)
                | Q(maximum_level__gte=F("reorder_level")),
                name="ck_inventory_item_max_gte_reorder",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_code} — {self.item_name}"


class StockBatch(NonDeletableInventoryModel):
    """Batch/lot balance per store & SKU with reserved-quantity concurrency protection."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    inventory_item = models.ForeignKey(
        InventoryItem, on_delete=models.PROTECT, related_name="stock_batches"
    )
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="stock_batches")
    batch_number = models.CharField(max_length=80, blank=True, null=True)
    received_at = models.DateTimeField()
    expiry_date = models.DateField(blank=True, null=True)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=2)
    quantity_on_hand = models.DecimalField(max_digits=12, decimal_places=3)
    reserved_quantity = models.DecimalField(
        max_digits=12, decimal_places=3, default=Decimal("0.000")
    )
    status = models.CharField(
        max_length=20,
        choices=StockBatchStatus.choices,
        default=StockBatchStatus.AVAILABLE,
    )
    vendor_reference = models.CharField(max_length=80, blank=True, default="")
    grn_reference = models.CharField(max_length=80, blank=True, default="")
    quarantine_reason = models.CharField(max_length=255, blank=True, default="")
    quarantined_at = models.DateTimeField(null=True, blank=True)
    quarantined_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quarantined_stock_batches",
    )
    disposed_reason = models.CharField(max_length=255, blank=True, default="")
    disposed_at = models.DateTimeField(null=True, blank=True)
    disposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="disposed_stock_batches",
    )

    class Meta:
        db_table = "stock_batches"
        ordering = ["expiry_date", "batch_number", "id"]
        indexes = [
            models.Index(
                fields=["store", "inventory_item", "status", "expiry_date"],
                name="idx_stock_batch_fefo",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(unit_cost__gte=0), name="ck_stock_batch_cost_nonneg"
            ),
            models.CheckConstraint(
                condition=Q(quantity_on_hand__gte=0),
                name="ck_stock_batch_qty_nonneg",
            ),
            models.CheckConstraint(
                condition=Q(reserved_quantity__gte=0),
                name="ck_stock_batch_reserved_nonneg",
            ),
            models.CheckConstraint(
                condition=Q(reserved_quantity__lte=F("quantity_on_hand")),
                name="ck_stock_batch_reserved_lte_qoh",
            ),
        ]

    @property
    def available_quantity(self) -> Decimal:
        return (self.quantity_on_hand or Decimal("0.000")) - (
            self.reserved_quantity or Decimal("0.000")
        )

    def __str__(self) -> str:
        return f"{self.inventory_item.item_code} / {self.batch_number or self.pk}"


class StockMovement(models.Model):
    """Append-only immutable stock movement ledger guarantees 1:1 batch reconciliation."""

    objects = AppendOnlyInventoryManager()

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    movement_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="inventory_movements",
    )
    store = models.ForeignKey(
        Store, on_delete=models.PROTECT, related_name="stock_movements"
    )
    counterparty_store = models.ForeignKey(
        Store,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="counterparty_stock_movements",
    )
    inventory_item = models.ForeignKey(
        InventoryItem, on_delete=models.PROTECT, related_name="stock_movements"
    )
    stock_batch = models.ForeignKey(
        StockBatch, on_delete=models.PROTECT, related_name="stock_movements"
    )
    movement_type = models.CharField(
        max_length=32, choices=StockMovementType.choices
    )
    quantity_delta = models.DecimalField(max_digits=12, decimal_places=3)
    reserved_delta = models.DecimalField(
        max_digits=12, decimal_places=3, default=Decimal("0.000")
    )
    quantity_on_hand_after = models.DecimalField(max_digits=12, decimal_places=3)
    reserved_quantity_after = models.DecimalField(max_digits=12, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=2)
    total_value = models.DecimalField(max_digits=16, decimal_places=2)
    source_module = models.CharField(max_length=24, blank=True, default="FR-INV")
    reference_type = models.CharField(max_length=60, blank=True, default="")
    reference_id = models.UUIDField(null=True, blank=True, db_index=True)
    reference_number = models.CharField(max_length=80, blank=True, default="")
    reason = models.CharField(max_length=255, blank=True, default="")
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="performed_stock_movements",
    )
    correlation_id = models.UUIDField(db_index=True)
    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "stock_movements"
        ordering = ["-occurred_at", "-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["store", "inventory_item", "occurred_at"],
                name="idx_stock_mov_store_item_dt",
            ),
            models.Index(
                fields=["stock_batch", "occurred_at"],
                name="idx_stock_mov_batch_dt",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(unit_cost__gte=0),
                name="ck_stock_mov_unit_cost_nonneg",
            ),
            models.CheckConstraint(
                condition=Q(quantity_on_hand_after__gte=0),
                name="ck_stock_mov_qoh_after_nonneg",
            ),
            models.CheckConstraint(
                condition=Q(reserved_quantity_after__gte=0)
                & Q(reserved_quantity_after__lte=F("quantity_on_hand_after")),
                name="ck_stock_mov_res_after_bounds",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError(
                "StockMovement records are immutable and cannot be modified (FR-INV)."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "StockMovement records cannot be deleted (FR-INV)."
        )

    def __str__(self) -> str:
        return f"{self.movement_number} ({self.movement_type})"


class StockReservation(NonDeletableInventoryModel):
    """Explicit stock reservation holding batch quantity against over-allocation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reservation_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="inventory_reservations",
    )
    store = models.ForeignKey(
        Store, on_delete=models.PROTECT, related_name="stock_reservations"
    )
    inventory_item = models.ForeignKey(
        InventoryItem, on_delete=models.PROTECT, related_name="stock_reservations"
    )
    stock_batch = models.ForeignKey(
        StockBatch, on_delete=models.PROTECT, related_name="stock_reservations"
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="stock_reservations",
    )
    source_module = models.CharField(max_length=24, default="FR-INV")
    reference_type = models.CharField(max_length=60, blank=True, default="")
    reference_id = models.UUIDField(null=True, blank=True, db_index=True)
    reference_number = models.CharField(max_length=80, blank=True, default="")
    reserved_quantity = models.DecimalField(max_digits=12, decimal_places=3)
    fulfilled_quantity = models.DecimalField(
        max_digits=12, decimal_places=3, default=Decimal("0.000")
    )
    released_quantity = models.DecimalField(
        max_digits=12, decimal_places=3, default=Decimal("0.000")
    )
    status = models.CharField(
        max_length=24,
        choices=ReservationStatus.choices,
        default=ReservationStatus.ACTIVE,
    )
    expires_at = models.DateTimeField(null=True, blank=True)
    reserved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_stock_reservations",
    )
    released_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="released_stock_reservations",
    )
    released_at = models.DateTimeField(null=True, blank=True)
    notes = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_stock_reservations"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(reserved_quantity__gt=0),
                name="ck_inv_res_qty_pos",
            ),
            models.CheckConstraint(
                condition=Q(fulfilled_quantity__gte=0) & Q(released_quantity__gte=0),
                name="ck_inv_res_settled_nonneg",
            ),
            models.CheckConstraint(
                condition=Q(reserved_quantity__gte=F("fulfilled_quantity") + F("released_quantity")),
                name="ck_inv_res_settled_lte_res",
            ),
        ]

    @property
    def remaining_quantity(self) -> Decimal:
        return self.reserved_quantity - self.fulfilled_quantity - self.released_quantity


class DepartmentIssueRequest(NonDeletableInventoryModel):
    """Departmental requisition awaiting storekeeper issue or rejection."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="inventory_issue_requests",
    )
    store = models.ForeignKey(
        Store, on_delete=models.PROTECT, related_name="issue_requests"
    )
    requesting_department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="inventory_issue_requests",
    )
    inventory_item = models.ForeignKey(
        InventoryItem, on_delete=models.PROTECT, related_name="issue_requests"
    )
    requested_quantity = models.DecimalField(max_digits=12, decimal_places=3)
    issued_quantity = models.DecimalField(
        max_digits=12, decimal_places=3, default=Decimal("0.000")
    )
    priority = models.CharField(
        max_length=16,
        choices=IssueRequestPriority.choices,
        default=IssueRequestPriority.NORMAL,
    )
    status = models.CharField(
        max_length=24,
        choices=IssueRequestStatus.choices,
        default=IssueRequestStatus.SUBMITTED,
    )
    justification = models.CharField(max_length=255, blank=True, default="")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="submitted_inventory_requests",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_inventory_requests",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    recount_requested_at = models.DateTimeField(null=True, blank=True)
    recount_reason = models.CharField(max_length=255, blank=True, default="")
    rejection_reason = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_department_requests"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(requested_quantity__gt=0),
                name="ck_inv_req_qty_pos",
            ),
            models.CheckConstraint(
                condition=Q(issued_quantity__gte=0)
                & Q(issued_quantity__lte=F("requested_quantity")),
                name="ck_inv_req_issued_bounds",
            ),
        ]


class StockTransfer(NonDeletableInventoryModel):
    """Atomic inter-store stock transfer header linked to TRANSFER_OUT and TRANSFER_IN."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    transfer_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="inventory_transfers",
    )
    source_store = models.ForeignKey(
        Store, on_delete=models.PROTECT, related_name="outgoing_transfers"
    )
    destination_store = models.ForeignKey(
        Store, on_delete=models.PROTECT, related_name="incoming_transfers"
    )
    inventory_item = models.ForeignKey(
        InventoryItem, on_delete=models.PROTECT, related_name="stock_transfers"
    )
    source_batch = models.ForeignKey(
        StockBatch, on_delete=models.PROTECT, related_name="outgoing_transfers"
    )
    destination_batch = models.ForeignKey(
        StockBatch, on_delete=models.PROTECT, related_name="incoming_transfers", null=True, blank=True
    )
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    received_quantity = models.DecimalField(max_digits=12, decimal_places=3, default=Decimal("0.000"))
    damaged_quantity = models.DecimalField(max_digits=12, decimal_places=3, default=Decimal("0.000"))
    missing_quantity = models.DecimalField(max_digits=12, decimal_places=3, default=Decimal("0.000"))
    status = models.CharField(max_length=24, choices=TransferStatus.choices, default=TransferStatus.COMPLETED)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="received_stock_transfers")
    received_at = models.DateTimeField(null=True, blank=True)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=2)
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="performed_stock_transfers",
    )
    notes = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "inventory_stock_transfers"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0), name="ck_inv_trf_qty_pos"
            ),
            models.CheckConstraint(
                condition=~Q(source_store=F("destination_store")),
                name="ck_inv_trf_distinct_stores",
            ),
        ]


class StockTransferReceipt(NonDeletableInventoryModel):
    """Append-only destination receipt history for a dispatched transfer."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    transfer = models.ForeignKey(StockTransfer, on_delete=models.PROTECT, related_name="receipts")
    accepted_quantity = models.DecimalField(max_digits=12, decimal_places=3)
    damaged_quantity = models.DecimalField(max_digits=12, decimal_places=3, default=Decimal("0.000"))
    missing_quantity = models.DecimalField(max_digits=12, decimal_places=3, default=Decimal("0.000"))
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="stock_transfer_receipts")
    notes = models.CharField(max_length=255, blank=True, default="")
    idempotency_key = models.CharField(max_length=128, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        db_table = "inventory_stock_transfer_receipts"
        constraints = [models.CheckConstraint(condition=Q(accepted_quantity__gte=0) & Q(damaged_quantity__gte=0) & Q(missing_quantity__gte=0), name="ck_inv_trf_receipt_nonneg")]


class StockTransferDiscrepancy(NonDeletableInventoryModel):
    """Explicit unresolved loss/damage record; resolution never edits ledger history."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    transfer = models.ForeignKey(StockTransfer, on_delete=models.PROTECT, related_name="discrepancies")
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    receipt = models.ForeignKey(
        StockTransferReceipt,
        on_delete=models.PROTECT,
        related_name="discrepancies",
        null=True,
        blank=True,
    )
    kind = models.CharField(max_length=16, choices=TransferDiscrepancyKind.choices)
    status = models.CharField(
        max_length=16,
        choices=TransferDiscrepancyStatus.choices,
        default=TransferDiscrepancyStatus.OPEN,
    )
    investigation_reference = models.CharField(max_length=100, blank=True, default="")
    resolution = models.CharField(
        max_length=24,
        choices=TransferDiscrepancyResolution.choices,
        blank=True,
        default="",
    )
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="resolved_stock_transfer_discrepancies")
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        db_table = "inventory_stock_transfer_discrepancies"
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name="ck_inv_trf_discrepancy_positive")]


class StockReturn(NonDeletableInventoryModel):
    """Recorded stock return from ward, OT, pharmacy, or department (FR-INV)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    return_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="inventory_returns",
    )
    store = models.ForeignKey(
        Store, on_delete=models.PROTECT, related_name="stock_returns"
    )
    inventory_item = models.ForeignKey(
        InventoryItem, on_delete=models.PROTECT, related_name="stock_returns"
    )
    stock_batch = models.ForeignKey(
        StockBatch, on_delete=models.PROTECT, related_name="stock_returns"
    )
    return_source = models.CharField(
        max_length=24, choices=ReturnSource.choices, default=ReturnSource.DEPARTMENT
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="inventory_returns",
    )
    disposition = models.CharField(
        max_length=24,
        choices=ReturnDisposition.choices,
        default=ReturnDisposition.RESTOCK,
    )
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=2)
    reference_number = models.CharField(max_length=80, blank=True, default="")
    reason = models.CharField(max_length=255, blank=True, default="")
    original_movement = models.ForeignKey(
        StockMovement,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="returns",
    )
    returned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="recorded_stock_returns",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "inventory_stock_returns"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0), name="ck_inv_ret_qty_pos"
            ),
        ]


class PhysicalVerificationCount(NonDeletableInventoryModel):
    """Physical stock verification sheet per store (FR-INV)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    verification_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="inventory_verifications",
    )
    store = models.ForeignKey(
        Store, on_delete=models.PROTECT, related_name="physical_verifications"
    )
    status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.IN_PROGRESS,
    )
    verification_type = models.CharField(max_length=16, choices=VerificationType.choices, default=VerificationType.AD_HOC)
    scheduled_for = models.DateTimeField(null=True, blank=True)
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="assigned_inventory_verification_sheets")
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="assigned_inventory_verifications")
    baseline_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="reviewed_inventory_verifications")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    recount_requested_at = models.DateTimeField(null=True, blank=True)
    recount_reason = models.CharField(max_length=255, blank=True, default="")
    counted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="counted_inventory_verifications",
    )
    submitted_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    notes = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_physical_verifications"
        ordering = ["-created_at", "-id"]


class PhysicalVerificationLine(NonDeletableInventoryModel):
    """Batch-level variance captured during physical verification (FR-INV)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    verification = models.ForeignKey(
        PhysicalVerificationCount,
        on_delete=models.PROTECT,
        related_name="lines",
    )
    inventory_item = models.ForeignKey(
        InventoryItem,
        on_delete=models.PROTECT,
        related_name="verification_lines",
    )
    stock_batch = models.ForeignKey(
        StockBatch,
        on_delete=models.PROTECT,
        related_name="verification_lines",
    )
    system_quantity = models.DecimalField(max_digits=12, decimal_places=3)
    counted_quantity = models.DecimalField(max_digits=12, decimal_places=3)
    expected_quantity = models.DecimalField(max_digits=12, decimal_places=3, default=Decimal("0.000"))
    variance_quantity = models.DecimalField(max_digits=12, decimal_places=3)
    remarks = models.CharField(max_length=255, blank=True, default="")
    recount_quantity = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    recount_remarks = models.CharField(max_length=255, blank=True, default="")
    intervening_movement_quantity = models.DecimalField(max_digits=12, decimal_places=3, default=Decimal("0.000"))
    expected_quantity = models.DecimalField(max_digits=12, decimal_places=3, default=Decimal("0.000"))

    class Meta:
        db_table = "inventory_physical_verification_lines"
        constraints = [
            models.UniqueConstraint(
                fields=["verification", "stock_batch"],
                name="uq_inv_verification_line_batch",
            ),
            models.CheckConstraint(
                condition=Q(counted_quantity__gte=0) & Q(system_quantity__gte=0),
                name="ck_inv_ver_line_nonneg",
            ),
        ]


class StockAdjustmentRequest(NonDeletableInventoryModel):
    """Dual-control inventory adjustment request (approved_by != requested_by)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    adjustment_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="inventory_adjustments",
    )
    store = models.ForeignKey(
        Store, on_delete=models.PROTECT, related_name="adjustment_requests"
    )
    inventory_item = models.ForeignKey(
        InventoryItem, on_delete=models.PROTECT, related_name="adjustment_requests"
    )
    stock_batch = models.ForeignKey(
        StockBatch, on_delete=models.PROTECT, related_name="adjustment_requests"
    )
    verification = models.ForeignKey(
        PhysicalVerificationCount,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="adjustment_requests",
    )
    adjustment_type = models.CharField(
        max_length=20, choices=AdjustmentType.choices
    )
    quantity_delta = models.DecimalField(max_digits=12, decimal_places=3)
    reason = models.CharField(max_length=255)
    status = models.CharField(
        max_length=24,
        choices=AdjustmentStatus.choices,
        default=AdjustmentStatus.PENDING_APPROVAL,
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="requested_stock_adjustments",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="decided_stock_adjustments",
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_notes = models.CharField(max_length=255, blank=True, default="")
    applied_movement = models.ForeignKey(
        StockMovement,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="applied_adjustment_requests",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_adjustment_requests"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True)
                | ~Q(approved_by=F("requested_by")),
                name="ck_inv_adj_dual_control",
            ),
            models.CheckConstraint(
                condition=~Q(quantity_delta=Decimal("0.000")),
                name="ck_inv_adj_nonzero_delta",
            ),
        ]
