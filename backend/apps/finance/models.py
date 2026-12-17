from decimal import Decimal

from django.db import models

from apps.administration.models import HospitalProfile
from apps.common.models import DecoupledAuditableModel


class AccountType(models.TextChoices):
    ASSET = "asset", "Asset"
    LIABILITY = "liability", "Liability"
    EQUITY = "equity", "Equity"
    REVENUE = "revenue", "Revenue"
    EXPENSE = "expense", "Expense"


class FinancialPeriodStatus(models.TextChoices):
    OPEN = "open", "Open"
    CLOSED = "closed", "Closed"


class JournalEntryStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    POSTED = "posted", "Posted"


class FinanceVoucherType(models.TextChoices):
    RECEIPT = "receipt", "Receipt"
    PAYMENT = "payment", "Payment"
    CONTRA = "contra", "Contra"


class FinanceVoucherStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    POSTED = "posted", "Posted"
    CANCELLED = "cancelled", "Cancelled"


class FinanceAccount(DecoupledAuditableModel):
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="finance_accounts"
    )
    code = models.CharField(max_length=64)
    name = models.CharField(max_length=200)
    account_type = models.CharField(max_length=16, choices=AccountType.choices)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children"
    )
    is_postable = models.BooleanField(default=True)

    class Meta:
        db_table = "fin_accounts"
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "code"], name="uq_fin_account_hospital_code"
            )
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            previous = (
                type(self)
                .objects.filter(pk=self.pk)
                .values("code", "account_type", "name")
                .first()
            )
            if previous and JournalLine.objects.filter(account_id=self.pk).exists():
                changed = any(
                    previous[field] != getattr(self, field) for field in previous
                )
                if changed:
                    raise PermissionError(
                        "An account referenced by journal lines cannot be renamed or reclassified."
                    )
        return super().save(*args, **kwargs)


class FinancePostingMapping(DecoupledAuditableModel):
    """Hospital-owned account pair for an explicitly configured source component."""

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="finance_posting_mappings",
    )
    source_system = models.CharField(max_length=40)
    component = models.CharField(max_length=80)
    debit_account = models.ForeignKey(
        FinanceAccount, on_delete=models.PROTECT, related_name="debit_posting_mappings"
    )
    credit_account = models.ForeignKey(
        FinanceAccount, on_delete=models.PROTECT, related_name="credit_posting_mappings"
    )

    class Meta:
        db_table = "fin_posting_mappings"
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "source_system", "component"],
                name="uq_fin_posting_mapping_component",
            ),
            models.CheckConstraint(
                condition=~models.Q(debit_account=models.F("credit_account")),
                name="ck_fin_posting_mapping_distinct_accounts",
            ),
        ]


class FinancialPeriod(DecoupledAuditableModel):
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="financial_periods"
    )
    name = models.CharField(max_length=120)
    starts_on = models.DateField()
    ends_on = models.DateField()
    status = models.CharField(
        max_length=12,
        choices=FinancialPeriodStatus.choices,
        default=FinancialPeriodStatus.OPEN,
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "fin_periods"
        ordering = ["-starts_on"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "name"], name="uq_fin_period_hospital_name"
            ),
            models.CheckConstraint(
                condition=models.Q(ends_on__gte=models.F("starts_on")),
                name="ck_fin_period_dates",
            ),
        ]


class JournalEntry(DecoupledAuditableModel):
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="finance_journal_entries",
    )
    entry_number = models.CharField(max_length=80)
    period = models.ForeignKey(
        FinancialPeriod, on_delete=models.PROTECT, related_name="entries"
    )
    entry_date = models.DateField()
    description = models.CharField(max_length=500)
    source_system = models.CharField(max_length=60, blank=True, default="manual")
    source_reference = models.CharField(max_length=160, blank=True, default="")
    reversal_of = models.OneToOneField(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="reversal_entry",
    )
    reversal_reason = models.CharField(max_length=500, blank=True, default="")
    status = models.CharField(
        max_length=12,
        choices=JournalEntryStatus.choices,
        default=JournalEntryStatus.DRAFT,
    )
    total_debit = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    total_credit = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    posted_at = models.DateTimeField(null=True, blank=True)
    posted_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "fin_journal_entries"
        ordering = ["-entry_date", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "entry_number"], name="uq_fin_entry_hospital_number"
            ),
            models.UniqueConstraint(
                fields=["hospital", "source_system", "source_reference"],
                condition=~models.Q(source_reference=""),
                name="uq_fin_entry_source_ref",
            ),
            models.CheckConstraint(
                condition=models.Q(total_debit__gte=0) & models.Q(total_credit__gte=0),
                name="ck_fin_entry_totals_nonnegative",
            ),
        ]

    def delete(self, *args, **kwargs):
        if self.status == JournalEntryStatus.POSTED:
            raise PermissionError("Posted journal entries cannot be deleted.")
        return super().delete(*args, **kwargs)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            previous = (
                type(self)
                .objects.filter(pk=self.pk)
                .values_list("status", flat=True)
                .first()
            )
            if previous == JournalEntryStatus.POSTED:
                raise PermissionError("Posted journal entries are immutable.")
        return super().save(*args, **kwargs)


class JournalLine(DecoupledAuditableModel):
    entry = models.ForeignKey(
        JournalEntry, on_delete=models.PROTECT, related_name="lines"
    )
    account = models.ForeignKey(
        FinanceAccount, on_delete=models.PROTECT, related_name="journal_lines"
    )
    description = models.CharField(max_length=300, blank=True, default="")
    debit = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    credit = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )

    class Meta:
        db_table = "fin_journal_lines"
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(debit__gt=0, credit=0) | models.Q(credit__gt=0, debit=0)
                ),
                name="ck_fin_line_exactly_one_side",
            ),
        ]

    def delete(self, *args, **kwargs):
        if self.entry.status == JournalEntryStatus.POSTED:
            raise PermissionError("Lines for posted journal entries cannot be deleted.")
        return super().delete(*args, **kwargs)

    def save(self, *args, **kwargs):
        if (
            self.entry_id
            and JournalEntry.objects.filter(
                id=self.entry_id, status=JournalEntryStatus.POSTED
            ).exists()
        ):
            raise PermissionError("Lines for posted journal entries are immutable.")
        return super().save(*args, **kwargs)


class FinanceVoucher(DecoupledAuditableModel):
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="finance_vouchers"
    )
    voucher_number = models.CharField(max_length=80)
    voucher_type = models.CharField(max_length=12, choices=FinanceVoucherType.choices)
    voucher_date = models.DateField()
    period = models.ForeignKey(
        FinancialPeriod, on_delete=models.PROTECT, related_name="vouchers"
    )
    counterparty = models.CharField(max_length=200, blank=True, default="")
    payment_mode = models.CharField(max_length=80, blank=True, default="")
    reference_number = models.CharField(max_length=120, blank=True, default="")
    purpose = models.CharField(max_length=500)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    debit_account = models.ForeignKey(
        FinanceAccount, on_delete=models.PROTECT, related_name="debit_vouchers"
    )
    credit_account = models.ForeignKey(
        FinanceAccount, on_delete=models.PROTECT, related_name="credit_vouchers"
    )
    status = models.CharField(
        max_length=12,
        choices=FinanceVoucherStatus.choices,
        default=FinanceVoucherStatus.DRAFT,
    )
    journal_entry = models.OneToOneField(
        JournalEntry,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="voucher",
    )
    posted_at = models.DateTimeField(null=True, blank=True)
    posted_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "fin_vouchers"
        ordering = ["-voucher_date", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "voucher_number"],
                name="uq_fin_voucher_hospital_number",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="ck_fin_voucher_amount_positive"
            ),
            models.CheckConstraint(
                condition=~models.Q(debit_account=models.F("credit_account")),
                name="ck_fin_voucher_accounts_distinct",
            ),
        ]

    def save(self, *args, **kwargs):
        if (
            not self._state.adding
            and type(self)
            .objects.filter(pk=self.pk, status=FinanceVoucherStatus.POSTED)
            .exists()
        ):
            raise PermissionError("Posted Finance vouchers are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.status == FinanceVoucherStatus.POSTED:
            raise PermissionError("Posted Finance vouchers cannot be deleted.")
        return super().delete(*args, **kwargs)


class SubledgerStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    APPROVED = "approved", "Approved"
    POSTED = "posted", "Posted"
    PARTIAL = "partial", "Partially settled"
    PAID = "paid", "Paid"
    OVERDUE = "overdue", "Overdue"
    CANCELLED = "cancelled", "Cancelled"
    SUBMITTED = "submitted", "Submitted"
    REJECTED = "rejected", "Rejected"


class DebtorAccount(DecoupledAuditableModel):
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="finance_debtors"
    )
    code = models.CharField(max_length=60)
    name = models.CharField(max_length=200)
    email = models.EmailField(blank=True, default="")
    phone = models.CharField(max_length=30, blank=True, default="")
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "fin_debtor_accounts"
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "code"], name="uq_fin_debtor_hospital_code"
            )
        ]


class ReceivableInvoice(DecoupledAuditableModel):
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="finance_receivables"
    )
    debtor = models.ForeignKey(
        DebtorAccount, on_delete=models.PROTECT, related_name="invoices"
    )
    invoice_number = models.CharField(max_length=80)
    invoice_date = models.DateField()
    due_date = models.DateField()
    description = models.CharField(max_length=500)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    currency = models.CharField(max_length=3, default="INR")
    source_system = models.CharField(max_length=60, default="manual_demo")
    source_reference = models.CharField(max_length=160, blank=True, default="")
    status = models.CharField(
        max_length=16, choices=SubledgerStatus.choices, default=SubledgerStatus.DRAFT
    )
    journal_entry = models.OneToOneField(
        JournalEntry,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="receivable_invoice",
    )

    class Meta:
        db_table = "fin_receivable_invoices"
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "invoice_number"], name="uq_fin_ar_hospital_invoice"
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="ck_fin_ar_amount_positive"
            ),
        ]

    def save(self, *args, **kwargs):
        if (
            not self._state.adding
            and type(self)
            .objects.filter(pk=self.pk, journal_entry__isnull=False)
            .exists()
        ):
            previous = (
                type(self)
                .objects.filter(pk=self.pk)
                .values(
                    "debtor_id",
                    "invoice_number",
                    "invoice_date",
                    "due_date",
                    "description",
                    "amount",
                    "currency",
                    "source_system",
                    "source_reference",
                )
                .first()
            )
            if previous and any(
                previous[field] != getattr(self, field) for field in previous
            ):
                raise PermissionError(
                    "Posted receivable invoice details are immutable."
                )
        return super().save(*args, **kwargs)


class PayableInvoice(DecoupledAuditableModel):
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="finance_payables"
    )
    supplier = models.ForeignKey(
        "procurement.Supplier",
        on_delete=models.PROTECT,
        related_name="finance_payable_invoices",
    )
    invoice_number = models.CharField(max_length=80)
    invoice_date = models.DateField()
    due_date = models.DateField()
    description = models.CharField(max_length=500)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    currency = models.CharField(max_length=3, default="INR")
    source_system = models.CharField(max_length=60, default="manual_demo")
    source_reference = models.CharField(max_length=160, blank=True, default="")
    status = models.CharField(
        max_length=16, choices=SubledgerStatus.choices, default=SubledgerStatus.DRAFT
    )
    rejection_reason = models.CharField(max_length=500, blank=True, default="")
    journal_entry = models.OneToOneField(
        JournalEntry,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="payable_invoice",
    )

    class Meta:
        db_table = "fin_payable_invoices"
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "supplier", "invoice_number"],
                name="uq_fin_ap_supplier_invoice",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="ck_fin_ap_amount_positive"
            ),
        ]

    def save(self, *args, **kwargs):
        if (
            not self._state.adding
            and type(self)
            .objects.filter(pk=self.pk, journal_entry__isnull=False)
            .exists()
        ):
            previous = (
                type(self)
                .objects.filter(pk=self.pk)
                .values(
                    "supplier_id",
                    "invoice_number",
                    "invoice_date",
                    "due_date",
                    "description",
                    "amount",
                    "currency",
                    "source_system",
                    "source_reference",
                )
                .first()
            )
            if previous and any(
                previous[field] != getattr(self, field) for field in previous
            ):
                raise PermissionError("Posted payable invoice details are immutable.")
        return super().save(*args, **kwargs)


class SubledgerInvoiceLine(DecoupledAuditableModel):
    receivable_invoice = models.ForeignKey(
        ReceivableInvoice,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="lines",
    )
    payable_invoice = models.ForeignKey(
        PayableInvoice,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="lines",
    )
    line_number = models.PositiveSmallIntegerField()
    description = models.CharField(max_length=300)
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    unit_price = models.DecimalField(max_digits=18, decimal_places=2)
    line_total = models.DecimalField(max_digits=18, decimal_places=2)

    class Meta:
        db_table = "fin_subledger_invoice_lines"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        receivable_invoice__isnull=False, payable_invoice__isnull=True
                    )
                    | models.Q(
                        receivable_invoice__isnull=True, payable_invoice__isnull=False
                    )
                ),
                name="ck_fin_invoice_line_one_parent",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0),
                name="ck_fin_invoice_line_qty_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(unit_price__gt=0),
                name="ck_fin_invoice_line_price_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(line_total__gt=0),
                name="ck_fin_invoice_line_total_positive",
            ),
            models.UniqueConstraint(
                fields=["receivable_invoice", "line_number"],
                condition=models.Q(receivable_invoice__isnull=False),
                name="uq_fin_ar_invoice_line",
            ),
            models.UniqueConstraint(
                fields=["payable_invoice", "line_number"],
                condition=models.Q(payable_invoice__isnull=False),
                name="uq_fin_ap_invoice_line",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            previous = (
                type(self)
                .objects.filter(pk=self.pk)
                .values(
                    "receivable_invoice_id",
                    "payable_invoice_id",
                    "line_number",
                    "description",
                    "quantity",
                    "unit_price",
                    "line_total",
                )
                .first()
            )
            if previous and previous["receivable_invoice_id"]:
                parent = ReceivableInvoice.objects.get(
                    pk=previous["receivable_invoice_id"]
                )
            elif previous and previous["payable_invoice_id"]:
                parent = PayableInvoice.objects.get(pk=previous["payable_invoice_id"])
            else:
                parent = None
            if parent and parent.journal_entry_id:
                raise PermissionError("Posted invoice lines are immutable.")
            if previous and any(
                previous[field] != getattr(self, field) for field in previous
            ):
                raise PermissionError(
                    "Invoice line history is immutable; cancel and re-enter an unposted invoice."
                )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        parent = (
            self.receivable_invoice
            if self.receivable_invoice_id
            else self.payable_invoice
        )
        if parent and parent.journal_entry_id:
            raise PermissionError("Posted invoice lines cannot be deleted.")
        return super().delete(*args, **kwargs)


class SubledgerAllocation(DecoupledAuditableModel):
    RECEIVABLE = "receivable"
    PAYABLE = "payable"
    SIDE_CHOICES = [(RECEIVABLE, "Receivable"), (PAYABLE, "Payable")]
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="finance_subledger_allocations",
    )
    side = models.CharField(max_length=12, choices=SIDE_CHOICES)
    voucher = models.ForeignKey(
        FinanceVoucher, on_delete=models.PROTECT, related_name="subledger_allocations"
    )
    receivable_invoice = models.ForeignKey(
        ReceivableInvoice,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="allocations",
    )
    payable_invoice = models.ForeignKey(
        PayableInvoice,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="allocations",
    )
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    idempotency_key = models.UUIDField(null=True, blank=True)
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversal_reason = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        db_table = "fin_subledger_allocations"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="ck_fin_allocation_positive"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        side="receivable",
                        receivable_invoice__isnull=False,
                        payable_invoice__isnull=True,
                    )
                    | models.Q(
                        side="payable",
                        payable_invoice__isnull=False,
                        receivable_invoice__isnull=True,
                    )
                ),
                name="ck_fin_allocation_side_invoice",
            ),
            models.UniqueConstraint(
                fields=["hospital", "idempotency_key"],
                condition=models.Q(idempotency_key__isnull=False),
                name="uq_fin_allocation_hospital_idem",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            previous = (
                type(self)
                .objects.filter(pk=self.pk)
                .values(
                    "hospital_id",
                    "side",
                    "voucher_id",
                    "receivable_invoice_id",
                    "payable_invoice_id",
                    "amount",
                    "idempotency_key",
                    "reversed_at",
                )
                .first()
            )
            if previous:
                immutable = (
                    "hospital_id",
                    "side",
                    "voucher_id",
                    "receivable_invoice_id",
                    "payable_invoice_id",
                    "amount",
                    "idempotency_key",
                )
                if any(previous[field] != getattr(self, field) for field in immutable):
                    raise PermissionError(
                        "Subledger allocation details are immutable; use an audited reversal."
                    )
                if (
                    previous["reversed_at"] is not None
                    and self.reversed_at != previous["reversed_at"]
                ):
                    raise PermissionError(
                        "A reversed allocation cannot be reactivated."
                    )
        return super().save(*args, **kwargs)
