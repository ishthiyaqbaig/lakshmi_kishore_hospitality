from decimal import Decimal
from uuid import uuid4

from django.db import models

from apps.administration.models import Department, HospitalProfile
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


class FiscalYearStatus(models.TextChoices):
    OPEN = "open", "Open"
    CLOSED = "closed", "Closed"


class AccountNormalBalance(models.TextChoices):
    DEBIT = "debit", "Debit"
    CREDIT = "credit", "Credit"


class BankStatementStatus(models.TextChoices):
    UNMATCHED = "unmatched", "Unmatched"
    MATCHED = "matched", "Matched"
    RECONCILED = "reconciled", "Reconciled"


class BankStatementDebitJournalSide(models.TextChoices):
    DEBIT = "debit", "Journal debit"
    CREDIT = "credit", "Journal credit"


class FinanceAttachmentStatus(models.TextChoices):
    QUARANTINED = "quarantined", "Quarantined"
    SAFE = "safe", "Safe"
    REJECTED = "rejected", "Rejected"


def private_finance_journal_attachment_path(instance, filename):
    extension = filename.rsplit(".", 1)[-1].lower()[:10] if "." in filename else ""
    suffix = f".{extension}" if extension else ""
    return f"private/finance/journals/{instance.entry_id}/{uuid4().hex}{suffix}"


def private_finance_expense_evidence_path(instance, filename):
    extension = filename.rsplit(".", 1)[-1].lower()[:10] if "." in filename else ""
    suffix = f".{extension}" if extension else ""
    return f"private/finance/expenses/{instance.expense_id}/{uuid4().hex}{suffix}"


class JournalEntryStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SUBMITTED = "submitted", "Submitted"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    POSTED = "posted", "Posted"


class FinanceReceiptVoucherStatus(models.TextChoices):
    DRAFT = "draft", "Draft"


class FinancePaymentVoucherStatus(models.TextChoices):
    DRAFT = "draft", "Draft"


class FinanceContraVoucherStatus(models.TextChoices):
    DRAFT = "draft", "Draft"


class FinanceExpenseDraftStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SUBMITTED = "submitted", "Submitted for department approval"
    DEPARTMENT_APPROVED = "department_approved", "Department approved"
    APPROVED = "approved", "Finance approved"
    REJECTED = "rejected", "Rejected"


class FinanceExpenseApprovalStage(models.TextChoices):
    DEPARTMENT = "department", "Department"
    FINANCE = "finance", "Finance"


class FinanceExpenseDecision(models.TextChoices):
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"


class FinanceExpenseSettlementMethod(models.TextChoices):
    BANK_TRANSFER = "bank_transfer", "Bank transfer"
    CHEQUE = "cheque", "Cheque"
    CASH = "cash", "Cash"


class FinanceExpenseAuthorityAction(models.TextChoices):
    NOMINATE = "nominate", "Nominate authority"
    CHANGE_LIMIT = "change_limit", "Change authority limit"
    REVOKE = "revoke", "Revoke authority"
    REACTIVATE = "reactivate", "Reactivate authority"


class FinanceExpenseAuthorityRequestStatus(models.TextChoices):
    PENDING = "pending", "Pending independent review"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"


class FinanceExpensePayoutStatus(models.TextChoices):
    QUEUED = "queued", "Queued for payment"
    SUBMITTED = "submitted", "Submitted to payment provider"
    PAID = "paid", "Paid"
    FAILED = "failed", "Failed"
    RECONCILED = "reconciled", "Reconciled"


class FinanceExpenseType(models.TextChoices):
    VENDOR = "vendor_expense", "Vendor expense"
    EMPLOYEE_REIMBURSEMENT = "employee_reimbursement", "Employee reimbursement"
    PETTY_CASH = "petty_cash_expense", "Petty cash expense"
    RECURRING = "recurring_expense", "Recurring expense"
    ADVANCE = "advance_expense", "Advance expense"
    EMERGENCY = "emergency_operational_expense", "Emergency operational expense"


class FinanceExpenseEvidenceType(models.TextChoices):
    SUPPLIER_INVOICE_BILL = "supplier_invoice_bill", "Supplier invoice or bill"
    EMPLOYEE_RECEIPT = "employee_receipt", "Employee original receipt"
    EMPLOYEE_CLAIM_DETAILS = "employee_claim_details", "Employee claim details"
    PETTY_CASH_RECEIPT = "petty_cash_receipt", "Petty cash receipt"
    PETTY_CASH_EXCEPTION = "petty_cash_exception_justification", "Petty cash exception justification"
    RECURRING_PERIOD_INVOICE = "recurring_period_invoice", "Recurring period invoice"
    APPROVED_ADVANCE_REQUEST = "approved_advance_request", "Approved advance request"
    ADVANCE_SETTLEMENT = "advance_settlement", "Advance settlement evidence"
    EMERGENCY_EXPENSE = "emergency_expense_evidence", "Emergency expense evidence"


class FinanceAccount(DecoupledAuditableModel):
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="finance_accounts"
    )
    code = models.CharField(max_length=64)
    name = models.CharField(max_length=200)
    account_type = models.CharField(max_length=16, choices=AccountType.choices)
    classification = models.CharField(max_length=100, blank=True, default="")
    description = models.CharField(max_length=500, blank=True, default="")
    normal_balance = models.CharField(
        max_length=8, choices=AccountNormalBalance.choices, blank=True, default=""
    )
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
            ),
            models.CheckConstraint(
                condition=models.Q(normal_balance__in=["", "debit", "credit"]),
                name="ck_fin_account_normal_balance",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.parent_id:
            current_id = self.parent_id
            visited = set()
            while current_id:
                if current_id == self.pk or current_id in visited:
                    raise PermissionError(
                        "Finance account hierarchies cannot contain cycles."
                    )
                visited.add(current_id)
                parent = (
                    type(self)
                    .objects.filter(pk=current_id)
                    .values("hospital_id", "parent_id")
                    .first()
                )
                if parent is None or parent["hospital_id"] != self.hospital_id:
                    raise PermissionError(
                        "Finance account parent must belong to the same hospital."
                    )
                current_id = parent["parent_id"]
        if not self._state.adding:
            previous = (
                type(self)
                .objects.filter(pk=self.pk)
                .values("code", "account_type", "name", "normal_balance")
                .first()
            )
            if previous and JournalLine.objects.filter(account_id=self.pk).exists():
                changed = any(
                    previous[field] != getattr(self, field) for field in previous
                )
                if changed:
                    raise PermissionError(
                        "An account used by journal lines cannot change its code, name, type, or normal balance."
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


class FinanceCostCentre(DecoupledAuditableModel):
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="finance_cost_centres"
    )
    department = models.ForeignKey(
        Department,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="finance_cost_centres",
    )
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    description = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        db_table = "fin_cost_centres"
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "code"], name="uq_fin_cost_centre_hospital_code"
            )
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            previous = (
                type(self).objects.filter(pk=self.pk).values("code", "name").first()
            )
            if (
                previous
                and JournalLine.objects.filter(cost_centre_id=self.pk).exists()
                and any(
                    previous[field] != getattr(self, field)
                    for field in ("code", "name")
                )
            ):
                raise PermissionError(
                    "A cost centre used by journal lines cannot change its code or name."
                )
        return super().save(*args, **kwargs)


class FinanceBankAccount(DecoupledAuditableModel):
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="finance_bank_accounts"
    )
    finance_account = models.ForeignKey(
        "FinanceAccount", on_delete=models.PROTECT, related_name="bank_account_links"
    )
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    bank_name = models.CharField(max_length=160, blank=True, default="")
    masked_reference = models.CharField(max_length=40, blank=True, default="")
    statement_debit_journal_side = models.CharField(
        max_length=8,
        choices=BankStatementDebitJournalSide.choices,
        blank=True,
        default="",
    )

    class Meta:
        db_table = "fin_bank_accounts"
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "code"], name="uq_fin_bank_account_hospital_code"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    statement_debit_journal_side__in=["", "debit", "credit"]
                ),
                name="ck_fin_bank_debit_direction",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("Finance bank account history cannot be hard-deleted.")


class FinanceBankStatementImport(DecoupledAuditableModel):
    column_mapping = models.JSONField(default=dict, blank=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="finance_bank_statement_imports",
    )
    bank_account = models.ForeignKey(
        FinanceBankAccount, on_delete=models.PROTECT, related_name="statement_imports"
    )
    original_filename = models.CharField(max_length=255)
    file_sha256 = models.CharField(max_length=64)
    imported_at = models.DateTimeField(auto_now_add=True)
    row_count = models.PositiveIntegerField(default=0)
    imported_count = models.PositiveIntegerField(default=0)
    duplicate_count = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "fin_bank_statement_imports"
        constraints = [
            models.UniqueConstraint(
                fields=["bank_account", "file_sha256"], name="uq_fin_bank_import_file"
            )
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("Finance bank import history cannot be hard-deleted.")


class FinanceBankStatementLine(DecoupledAuditableModel):
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="finance_bank_statement_lines",
    )
    bank_account = models.ForeignKey(
        FinanceBankAccount, on_delete=models.PROTECT, related_name="statement_lines"
    )
    import_batch = models.ForeignKey(
        FinanceBankStatementImport, on_delete=models.PROTECT, related_name="lines"
    )
    transaction_date = models.DateField()
    reference = models.CharField(max_length=160, blank=True, default="")
    description = models.CharField(max_length=500)
    debit = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    credit = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    row_sha256 = models.CharField(max_length=64)
    status = models.CharField(
        max_length=16,
        choices=BankStatementStatus.choices,
        default=BankStatementStatus.UNMATCHED,
    )
    matched_journal_line = models.OneToOneField(
        "JournalLine",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="bank_statement_match",
    )
    matched_at = models.DateTimeField(null=True, blank=True)
    matched_by_id = models.UUIDField(null=True, blank=True)
    reconciled_at = models.DateTimeField(null=True, blank=True)
    reconciled_by_id = models.UUIDField(null=True, blank=True)
    reconciliation_reason = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        db_table = "fin_bank_statement_lines"
        ordering = ["transaction_date", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["bank_account", "row_sha256"], name="uq_fin_bank_statement_row"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(credit=0, debit__gt=0) | models.Q(debit=0, credit__gt=0)
                ),
                name="ck_fin_bank_statement_one_side",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(status="reconciled")
                    | models.Q(matched_journal_line__isnull=False)
                ),
                name="ck_fin_reconciled_line_has_match",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=BankStatementStatus.values),
                name="ck_fin_bank_statement_status",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "Imported Finance statement history cannot be hard-deleted."
        )


class FiscalYear(DecoupledAuditableModel):
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="fiscal_years"
    )
    name = models.CharField(max_length=120)
    starts_on = models.DateField()
    ends_on = models.DateField()
    status = models.CharField(
        max_length=12, choices=FiscalYearStatus.choices, default=FiscalYearStatus.OPEN
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "fin_fiscal_years"
        ordering = ["-starts_on"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "name"], name="uq_fin_fiscal_year_hospital_name"
            ),
            models.CheckConstraint(
                condition=models.Q(ends_on__gt=models.F("starts_on")),
                name="ck_fin_fiscal_year_dates",
            ),
        ]


class FinancialPeriod(DecoupledAuditableModel):
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="financial_periods"
    )
    fiscal_year = models.ForeignKey(
        FiscalYear,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="periods",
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
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by_id = models.UUIDField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by_id = models.UUIDField(null=True, blank=True)
    rejected_at = models.DateTimeField(null=True, blank=True)
    rejected_by_id = models.UUIDField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True, default="")
    reversal_of = models.OneToOneField(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="reversal_entry",
    )
    reversal_reason = models.CharField(max_length=500, blank=True, default="")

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
            models.CheckConstraint(
                condition=models.Q(status__in=JournalEntryStatus.values),
                name="ck_fin_journal_status",
            ),
        ]

    def delete(self, *args, **kwargs):
        if self.status != JournalEntryStatus.DRAFT:
            raise PermissionError(
                "Submitted or posted journal entries cannot be hard-deleted."
            )
        return super().delete(*args, **kwargs)

    def save(self, *args, **kwargs):
        if self._state.adding and self.status != JournalEntryStatus.DRAFT:
            raise PermissionError("Finance journal entries must be created as drafts.")
        if not self._state.adding:
            previous = (
                type(self)
                .objects.filter(pk=self.pk)
                .values(
                    "status",
                    "hospital_id",
                    "period_id",
                    "entry_number",
                    "entry_date",
                    "description",
                    "source_system",
                    "source_reference",
                    "reversal_of_id",
                    "reversal_reason",
                    "created_by_id",
                    "submitted_at",
                    "submitted_by_id",
                    "approved_at",
                    "approved_by_id",
                    "rejected_at",
                    "rejected_by_id",
                    "rejection_reason",
                    "posted_at",
                    "posted_by_id",
                    "total_debit",
                    "total_credit",
                )
                .first()
            )
            if previous and previous["status"] == JournalEntryStatus.POSTED:
                raise PermissionError("Posted journal entries are immutable.")
            if previous:
                allowed_transitions = {
                    JournalEntryStatus.DRAFT: {
                        JournalEntryStatus.SUBMITTED,
                        JournalEntryStatus.POSTED,
                    },
                    JournalEntryStatus.SUBMITTED: {
                        JournalEntryStatus.APPROVED,
                        JournalEntryStatus.REJECTED,
                    },
                    JournalEntryStatus.APPROVED: {JournalEntryStatus.POSTED},
                    JournalEntryStatus.REJECTED: set(),
                }
                if self.status != previous[
                    "status"
                ] and self.status not in allowed_transitions.get(
                    previous["status"], set()
                ):
                    raise PermissionError("Invalid journal workflow transition.")
                if (
                    previous["status"] == JournalEntryStatus.DRAFT
                    and self.status == JournalEntryStatus.POSTED
                    and self.source_system
                    not in {
                        "FR-PRL",
                        "FR-INS",
                        "FR-GOV",
                        "FR-FIN-VOUCHER",
                        "FR-FIN-SUBLEDGER",
                    }
                ):
                    raise PermissionError(
                        "Manual journals must be approved before posting."
                    )
                content_fields = (
                    "hospital_id",
                    "period_id",
                    "entry_number",
                    "entry_date",
                    "description",
                    "source_system",
                    "source_reference",
                    "reversal_of_id",
                    "reversal_reason",
                )
                if previous["status"] != JournalEntryStatus.DRAFT and any(
                    previous[field] != getattr(self, field) for field in content_fields
                ):
                    raise PermissionError(
                        "Submitted journal content cannot be changed."
                    )
                if previous["created_by_id"] != self.created_by_id:
                    raise PermissionError("Journal creator identity cannot be changed.")
                transition_fields = {
                    (JournalEntryStatus.DRAFT, JournalEntryStatus.DRAFT): {
                        "total_debit",
                        "total_credit",
                    },
                    (JournalEntryStatus.DRAFT, JournalEntryStatus.SUBMITTED): {
                        "submitted_at",
                        "submitted_by_id",
                    },
                    (JournalEntryStatus.SUBMITTED, JournalEntryStatus.APPROVED): {
                        "approved_at",
                        "approved_by_id",
                    },
                    (JournalEntryStatus.SUBMITTED, JournalEntryStatus.REJECTED): {
                        "rejected_at",
                        "rejected_by_id",
                        "rejection_reason",
                    },
                    (JournalEntryStatus.APPROVED, JournalEntryStatus.POSTED): {
                        "posted_at",
                        "posted_by_id",
                        "total_debit",
                        "total_credit",
                    },
                    (JournalEntryStatus.DRAFT, JournalEntryStatus.POSTED): {
                        "posted_at",
                        "posted_by_id",
                        "total_debit",
                        "total_credit",
                    },
                }
                allowed_metadata = transition_fields.get(
                    (previous["status"], self.status), set()
                )
                metadata_fields = (
                    "submitted_at",
                    "submitted_by_id",
                    "approved_at",
                    "approved_by_id",
                    "rejected_at",
                    "rejected_by_id",
                    "rejection_reason",
                    "posted_at",
                    "posted_by_id",
                    "total_debit",
                    "total_credit",
                )
                if any(
                    field not in allowed_metadata
                    and previous[field] != getattr(self, field)
                    for field in metadata_fields
                ):
                    raise PermissionError(
                        "Journal workflow metadata and totals cannot be changed outside their lifecycle transition."
                    )
        return super().save(*args, **kwargs)


class JournalLine(DecoupledAuditableModel):
    entry = models.ForeignKey(
        JournalEntry, on_delete=models.PROTECT, related_name="lines"
    )
    account = models.ForeignKey(
        FinanceAccount, on_delete=models.PROTECT, related_name="journal_lines"
    )
    cost_centre = models.ForeignKey(
        FinanceCostCentre,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="journal_lines",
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
        if self.entry.status != JournalEntryStatus.DRAFT:
            raise PermissionError(
                "Lines can only be deleted from draft journal entries."
            )
        return super().delete(*args, **kwargs)

    def save(self, *args, **kwargs):
        if (
            self.entry_id
            and JournalEntry.objects.filter(id=self.entry_id)
            .exclude(status=JournalEntryStatus.DRAFT)
            .exists()
        ):
            raise PermissionError(
                "Journal lines can only be changed while their entry is a draft."
            )
        return super().save(*args, **kwargs)


class FinanceJournalAttachment(DecoupledAuditableModel):
    """Append-only private evidence file for a Finance journal."""

    entry = models.ForeignKey(
        JournalEntry, on_delete=models.PROTECT, related_name="attachments"
    )
    file = models.FileField(
        upload_to=private_finance_journal_attachment_path, max_length=500
    )
    original_filename = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=120)
    file_size_bytes = models.PositiveBigIntegerField()
    sha256_checksum = models.CharField(max_length=64)
    status = models.CharField(
        max_length=16,
        choices=FinanceAttachmentStatus.choices,
        default=FinanceAttachmentStatus.QUARANTINED,
    )
    uploaded_by_id = models.UUIDField(db_index=True)
    scanned_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "fin_journal_attachments"
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(file_size_bytes__gt=0),
                name="ck_fin_attachment_size_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=FinanceAttachmentStatus.values),
                name="ck_fin_attachment_status",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError(
                "Finance journal attachments are immutable; upload a new versioned evidence file."
            )
        if (
            self.status != FinanceAttachmentStatus.QUARANTINED
            or self.scanned_at is not None
        ):
            raise PermissionError(
                "Finance journal attachments must be created in quarantine."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "Finance journal attachments are append-only and cannot be deleted."
        )


class FinanceExpenseEvidence(DecoupledAuditableModel):
    """Append-only quarantined evidence attached to a Finance expense draft."""

    expense = models.ForeignKey(
        "FinanceExpenseDraft", on_delete=models.PROTECT, related_name="evidence_files"
    )
    file = models.FileField(
        upload_to=private_finance_expense_evidence_path, max_length=500
    )
    original_filename = models.CharField(max_length=255)
    document_reference = models.CharField(max_length=120)
    evidence_type = models.CharField(
        max_length=40, choices=FinanceExpenseEvidenceType.choices, null=True, blank=True
    )
    mime_type = models.CharField(max_length=120)
    file_size_bytes = models.PositiveBigIntegerField()
    sha256_checksum = models.CharField(max_length=64)
    status = models.CharField(
        max_length=16,
        choices=FinanceAttachmentStatus.choices,
        default=FinanceAttachmentStatus.QUARANTINED,
    )
    uploaded_by_id = models.UUIDField(db_index=True)
    scanned_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "fin_expense_evidence"
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(file_size_bytes__gt=0),
                name="ck_fin_exp_evidence_size",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=FinanceAttachmentStatus.values),
                name="ck_fin_exp_evidence_status",
            ),
            models.CheckConstraint(
                condition=~models.Q(document_reference=""),
                name="ck_fin_exp_evidence_reference",
            ),
            models.CheckConstraint(
                condition=models.Q(evidence_type__isnull=True)
                | models.Q(evidence_type__in=FinanceExpenseEvidenceType.values),
                name="ck_fin_exp_evidence_type",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError(
                "Finance expense evidence is immutable; upload a new evidence file."
            )
        if (
            self.status != FinanceAttachmentStatus.QUARANTINED
            or self.scanned_at is not None
        ):
            raise PermissionError(
                "Finance expense evidence must be created in quarantine."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "Finance expense evidence is append-only and cannot be deleted."
        )


class FinanceReceiptVoucher(DecoupledAuditableModel):
    """Receipt draft linked to Finance approval after explicit account mapping."""

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="finance_receipt_vouchers",
    )
    received_from = models.CharField(max_length=200)
    received_on = models.DateField()
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    payment_mode = models.CharField(max_length=40)
    reference_number = models.CharField(max_length=120, blank=True, default="")
    narration = models.CharField(max_length=500, blank=True, default="")
    status = models.CharField(
        max_length=12,
        choices=FinanceReceiptVoucherStatus.choices,
        default=FinanceReceiptVoucherStatus.DRAFT,
    )
    journal_entry = models.OneToOneField(
        JournalEntry,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="receipt_voucher",
    )
    workflow_voucher = models.OneToOneField(
        "FinanceVoucher", null=True, blank=True, on_delete=models.PROTECT,
        related_name="receipt_draft_source",
    )

    class Meta:
        db_table = "fin_receipt_vouchers"
        ordering = ["-received_on", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="ck_fin_receipt_amount_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(status=FinanceReceiptVoucherStatus.DRAFT),
                name="ck_fin_receipt_status_draft_only",
            ),
            models.CheckConstraint(
                condition=models.Q(journal_entry__isnull=True),
                name="ck_fin_receipt_no_journal_yet",
            ),
        ]
        indexes = [
            models.Index(
                fields=["hospital", "received_on"],
                name="idx_fin_receipt_hosp_date",
            )
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("Finance receipt voucher history cannot be deleted.")


class FinancePaymentVoucher(DecoupledAuditableModel):
    """Proposed payment capture only; it never executes or posts a payment."""

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="finance_payment_vouchers",
    )
    payee_name = models.CharField(max_length=200)
    payee_type = models.CharField(max_length=40, blank=True, default="")
    supplier = models.ForeignKey(
        "procurement.Supplier",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="finance_payment_vouchers",
    )
    payment_date = models.DateField()
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    currency_code = models.CharField(max_length=3, default="INR")
    payment_mode = models.CharField(max_length=24, blank=True, default="")
    reference_number = models.CharField(max_length=120, blank=True, default="")
    narration = models.CharField(max_length=500, blank=True, default="")
    cost_centre = models.ForeignKey(
        FinanceCostCentre,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="payment_vouchers",
    )
    status = models.CharField(
        max_length=12,
        choices=FinancePaymentVoucherStatus.choices,
        default=FinancePaymentVoucherStatus.DRAFT,
    )
    workflow_voucher = models.OneToOneField(
        "FinanceVoucher", null=True, blank=True, on_delete=models.PROTECT,
        related_name="payment_draft_source",
    )

    class Meta:
        db_table = "fin_payment_vouchers"
        ordering = ["-payment_date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="ck_fin_payment_voucher_amount_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(status=FinancePaymentVoucherStatus.DRAFT),
                name="ck_fin_payment_voucher_draft_only",
            ),
            models.CheckConstraint(
                condition=models.Q(currency_code="INR"),
                name="ck_fin_payment_voucher_currency_inr",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    payment_mode__in=["", "bank_transfer", "cheque", "cash"]
                ),
                name="ck_fin_payment_voucher_mode",
            ),
        ]
        indexes = [
            models.Index(
                fields=["hospital", "payment_date"], name="idx_fin_payment_voucher_date"
            )
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("Finance payment voucher history cannot be deleted.")


class FinanceContraVoucher(DecoupledAuditableModel):
    """Proposed bank-to-bank transfer capture only; no transfer is performed."""

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="finance_contra_vouchers",
    )
    transfer_date = models.DateField()
    source_bank_account = models.ForeignKey(
        FinanceBankAccount,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="contra_vouchers_as_source",
    )
    destination_bank_account = models.ForeignKey(
        FinanceBankAccount,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="contra_vouchers_as_destination",
    )
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    currency_code = models.CharField(max_length=3, default="INR")
    reference_number = models.CharField(max_length=120, blank=True, default="")
    narration = models.CharField(max_length=500, blank=True, default="")
    status = models.CharField(
        max_length=12,
        choices=FinanceContraVoucherStatus.choices,
        default=FinanceContraVoucherStatus.DRAFT,
    )
    workflow_voucher = models.OneToOneField(
        "FinanceVoucher", null=True, blank=True, on_delete=models.PROTECT,
        related_name="contra_draft_source",
    )

    class Meta:
        db_table = "fin_contra_vouchers"
        ordering = ["-transfer_date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="ck_fin_contra_voucher_amount_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(status=FinanceContraVoucherStatus.DRAFT),
                name="ck_fin_contra_voucher_draft_only",
            ),
            models.CheckConstraint(
                condition=models.Q(currency_code="INR"),
                name="ck_fin_contra_voucher_currency_inr",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        source_bank_account__isnull=True,
                        destination_bank_account__isnull=True,
                    )
                    | models.Q(
                        source_bank_account__isnull=False,
                        destination_bank_account__isnull=False,
                    )
                ),
                name="ck_fin_contra_voucher_accounts_paired",
            ),
            models.CheckConstraint(
                condition=models.Q(source_bank_account__isnull=True)
                | ~models.Q(source_bank_account=models.F("destination_bank_account")),
                name="ck_fin_contra_voucher_accounts_distinct",
            ),
        ]
        indexes = [
            models.Index(
                fields=["hospital", "transfer_date"], name="idx_fin_contra_voucher_date"
            )
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("Finance contra voucher history cannot be deleted.")


class FinanceExpenseDraft(DecoupledAuditableModel):
    """Capture and track an expense through approval; payment/posting stay separate."""

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="finance_expense_drafts",
    )
    expense_date = models.DateField()
    payee_name = models.CharField(max_length=200)
    description = models.CharField(max_length=500)
    expense_type = models.CharField(
        max_length=40, choices=FinanceExpenseType.choices, null=True, blank=True
    )
    employee_claim_details = models.CharField(max_length=1000, blank=True, default="")
    emergency_justification = models.CharField(max_length=1000, blank=True, default="")
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    currency_code = models.CharField(max_length=3, default="INR")
    settlement_method = models.CharField(max_length=24, choices=FinanceExpenseSettlementMethod.choices, blank=True, default="")
    reference_number = models.CharField(max_length=120, blank=True, default="")
    cost_centre = models.ForeignKey(
        FinanceCostCentre,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="expense_drafts",
    )
    category = models.ForeignKey(
        "FinanceExpenseCategory",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="expense_drafts",
    )
    subcategory = models.ForeignKey(
        "FinanceExpenseCategory",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="subcategory_expense_drafts",
    )
    status = models.CharField(
        max_length=24,
        choices=FinanceExpenseDraftStatus.choices,
        default=FinanceExpenseDraftStatus.DRAFT,
    )

    class Meta:
        db_table = "fin_expense_drafts"
        ordering = ["-expense_date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="ck_fin_expense_draft_amount_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=FinanceExpenseDraftStatus.values),
                name="ck_fin_expense_draft_status_draft",
            ),
            models.CheckConstraint(
                condition=models.Q(currency_code="INR"),
                name="ck_fin_expense_draft_currency_inr",
            ),
            models.CheckConstraint(
                condition=models.Q(settlement_method="") | models.Q(settlement_method__in=FinanceExpenseSettlementMethod.values),
                name="ck_fin_exp_settlement_method",
            ),
            models.UniqueConstraint(
                fields=["hospital", "reference_number"],
                condition=~models.Q(reference_number=""),
                name="uq_fin_exp_hospital_reference",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(category__isnull=True, subcategory__isnull=True)
                    | models.Q(category__isnull=False, subcategory__isnull=False)
                ),
                name="ck_fin_exp_draft_category_pair",
            ),
            models.CheckConstraint(
                condition=models.Q(expense_type__isnull=True)
                | models.Q(expense_type__in=FinanceExpenseType.values),
                name="ck_fin_exp_draft_type",
            ),
            models.CheckConstraint(
                condition=models.Q(expense_type__isnull=True)
                | ~models.Q(expense_type="employee_reimbursement")
                | ~models.Q(employee_claim_details=""),
                name="ck_fin_exp_employee_claim_details",
            ),
            models.CheckConstraint(
                condition=models.Q(expense_type__isnull=True)
                | ~models.Q(expense_type="emergency_operational_expense")
                | ~models.Q(emergency_justification=""),
                name="ck_fin_exp_emergency_justification",
            ),
        ]
        indexes = [
            models.Index(
                fields=["hospital", "expense_date"],
                name="idx_fin_exp_hosp_date",
            ),
            models.Index(
                fields=["hospital", "status", "expense_date"],
                name="idx_fin_exp_hosp_status_date",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("Finance expense draft history cannot be deleted.")


class FinanceExpenseCategory(DecoupledAuditableModel):
    """Hospital-managed expense category or subcategory master record."""

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="finance_expense_categories",
    )
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="subcategories",
    )
    name = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "fin_expense_categories"
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "name"],
                condition=models.Q(parent__isnull=True),
                name="uq_fin_exp_cat_root_name",
            ),
            models.UniqueConstraint(
                fields=["hospital", "parent", "name"],
                condition=models.Q(parent__isnull=False),
                name="uq_fin_exp_cat_child_name",
            ),
            models.CheckConstraint(
                condition=~models.Q(name=""), name="ck_fin_exp_cat_name_nonempty"
            ),
        ]
        indexes = [
            models.Index(
                fields=["hospital", "is_active", "name"], name="idx_fin_exp_cat_active"
            )
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "Finance expense category history cannot be deleted; deactivate it instead."
        )


class FinanceExpenseEvidencePolicy(DecoupledAuditableModel):
    """A configured required evidence type for one hospital expense category."""

    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="expense_evidence_policies"
    )
    category = models.ForeignKey(
        FinanceExpenseCategory, on_delete=models.PROTECT, related_name="evidence_policies"
    )
    evidence_type = models.CharField(max_length=40, choices=FinanceExpenseEvidenceType.choices)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "fin_expense_evidence_policies"
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "category", "evidence_type"],
                name="uq_fin_exp_evidence_policy_type",
            ),
        ]
        indexes = [
            models.Index(fields=["hospital", "category", "is_active"], name="idx_fin_exp_ev_policy_active"),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("Expense evidence policy history cannot be deleted; deactivate it instead.")


class FinanceExpenseApprovalAuthority(DecoupledAuditableModel):
    """Configured named approver and maximum amount for a required approval stage."""

    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="expense_approval_authorities"
    )
    approver = models.ForeignKey(
        "iam.User", on_delete=models.PROTECT, related_name="finance_expense_authorities"
    )
    stage = models.CharField(max_length=20, choices=FinanceExpenseApprovalStage.choices)
    department = models.ForeignKey(
        Department, null=True, blank=True, on_delete=models.PROTECT,
        related_name="finance_expense_approval_authorities",
    )
    maximum_amount = models.DecimalField(max_digits=18, decimal_places=2)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "fin_expense_approval_authorities"
        constraints = [
            models.CheckConstraint(condition=models.Q(maximum_amount__gt=0), name="ck_fin_exp_authority_limit_positive"),
            models.CheckConstraint(
                condition=(
                    models.Q(stage=FinanceExpenseApprovalStage.DEPARTMENT, department__isnull=False)
                    | models.Q(stage=FinanceExpenseApprovalStage.FINANCE, department__isnull=True)
                ),
                name="ck_fin_exp_authority_stage_scope",
            ),
            models.UniqueConstraint(
                fields=["hospital", "approver", "stage", "department"],
                condition=models.Q(department__isnull=False, is_active=True),
                name="uq_fin_exp_authority_department",
            ),
            models.UniqueConstraint(
                fields=["hospital", "approver", "stage"],
                condition=models.Q(stage=FinanceExpenseApprovalStage.FINANCE, is_active=True),
                name="uq_fin_exp_authority_finance",
            ),
        ]
        indexes = [
            models.Index(fields=["hospital", "approver", "stage", "is_active"], name="idx_fin_exp_auth_user_stage"),
            models.Index(fields=["hospital", "department", "stage", "is_active"], name="idx_fin_exp_auth_dept_stage"),
        ]


class FinanceExpenseAuthorityRequest(DecoupledAuditableModel):
    """Immutable nomination/change request awaiting an independent Finance review."""

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="expense_authority_requests",
    )
    authority = models.ForeignKey(
        FinanceExpenseApprovalAuthority,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="change_requests",
    )
    action = models.CharField(max_length=20, choices=FinanceExpenseAuthorityAction.choices)
    stage = models.CharField(max_length=20, choices=FinanceExpenseApprovalStage.choices)
    department = models.ForeignKey(
        Department,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="finance_expense_authority_requests",
    )
    approver = models.ForeignKey(
        "iam.User", on_delete=models.PROTECT, related_name="expense_authority_requests"
    )
    maximum_amount = models.DecimalField(max_digits=18, decimal_places=2)
    requested_by_id = models.UUIDField(db_index=True)
    status = models.CharField(
        max_length=16,
        choices=FinanceExpenseAuthorityRequestStatus.choices,
        default=FinanceExpenseAuthorityRequestStatus.PENDING,
    )
    reviewed_by_id = models.UUIDField(null=True, blank=True, db_index=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_reason = models.CharField(max_length=1000, blank=True, default="")

    class Meta:
        db_table = "fin_expense_authority_requests"
        ordering = ["-created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(maximum_amount__gt=0),
                name="ck_fin_exp_auth_request_limit_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        stage=FinanceExpenseApprovalStage.DEPARTMENT,
                        department__isnull=False,
                    )
                    | models.Q(
                        stage=FinanceExpenseApprovalStage.FINANCE,
                        department__isnull=True,
                    )
                ),
                name="ck_fin_exp_auth_request_stage_scope",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=FinanceExpenseAuthorityRequestStatus.values),
                name="ck_fin_exp_auth_request_status",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        status=FinanceExpenseAuthorityRequestStatus.PENDING,
                        reviewed_by_id__isnull=True,
                        reviewed_at__isnull=True,
                    )
                    | models.Q(
                        status__in=[
                            FinanceExpenseAuthorityRequestStatus.APPROVED,
                            FinanceExpenseAuthorityRequestStatus.REJECTED,
                        ],
                        reviewed_by_id__isnull=False,
                        reviewed_at__isnull=False,
                    )
                ),
                name="ck_fin_exp_auth_request_review_meta",
            ),
        ]
        indexes = [
            models.Index(
                fields=["hospital", "status", "created_at"],
                name="idx_fin_exp_auth_req_status",
            )
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            previous = type(self).objects.filter(pk=self.pk).values(
                "hospital_id",
                "authority_id",
                "action",
                "stage",
                "department_id",
                "approver_id",
                "maximum_amount",
                "requested_by_id",
            ).first()
            if previous and any(
                previous[field] != getattr(self, field)
                for field in previous
            ):
                raise PermissionError("Expense authority request terms are immutable after nomination.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Expense authority request history cannot be deleted.")


class FinanceExpenseAuthorityReview(DecoupledAuditableModel):
    request = models.OneToOneField(
        FinanceExpenseAuthorityRequest,
        on_delete=models.PROTECT,
        related_name="review_record",
    )
    decision = models.CharField(max_length=16, choices=FinanceExpenseAuthorityRequestStatus.choices)
    reviewer_id = models.UUIDField(db_index=True)
    reason = models.CharField(max_length=1000, blank=True, default="")
    reviewed_at = models.DateTimeField()

    class Meta:
        db_table = "fin_expense_authority_reviews"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    decision__in=[
                        FinanceExpenseAuthorityRequestStatus.APPROVED,
                        FinanceExpenseAuthorityRequestStatus.REJECTED,
                    ]
                ),
                name="ck_fin_exp_auth_review_decision",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(decision=FinanceExpenseAuthorityRequestStatus.APPROVED)
                    | ~models.Q(reason="")
                ),
                name="ck_fin_exp_auth_review_rejection_reason",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Expense authority review history is append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Expense authority review history cannot be deleted.")


class FinanceExpenseApprovalAttempt(DecoupledAuditableModel):
    """One submission cycle; later resubmissions create a new attempt."""

    expense = models.ForeignKey(
        FinanceExpenseDraft, on_delete=models.PROTECT, related_name="approval_attempts"
    )
    attempt_number = models.PositiveIntegerField()
    submitted_by_id = models.UUIDField(db_index=True)
    submitted_at = models.DateTimeField()
    evidence_exception_reason = models.CharField(max_length=1000, blank=True, default="")

    class Meta:
        db_table = "fin_expense_approval_attempts"
        constraints = [
            models.UniqueConstraint(fields=["expense", "attempt_number"], name="uq_fin_exp_attempt_number"),
            models.CheckConstraint(condition=models.Q(attempt_number__gt=0), name="ck_fin_exp_attempt_positive"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Expense approval attempts are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Expense approval attempts cannot be deleted.")


class FinanceExpenseApprovalDecision(DecoupledAuditableModel):
    """Append-only decision made at one stage of an approval attempt."""

    attempt = models.ForeignKey(
        FinanceExpenseApprovalAttempt, on_delete=models.PROTECT, related_name="decisions"
    )
    stage = models.CharField(max_length=20, choices=FinanceExpenseApprovalStage.choices)
    decision = models.CharField(max_length=20, choices=FinanceExpenseDecision.choices)
    decided_by_id = models.UUIDField(db_index=True)
    decided_at = models.DateTimeField()
    reason = models.CharField(max_length=1000, blank=True, default="")

    class Meta:
        db_table = "fin_expense_approval_decisions"
        constraints = [
            models.UniqueConstraint(fields=["attempt", "stage"], name="uq_fin_exp_decision_stage"),
            models.CheckConstraint(
                condition=(models.Q(decision=FinanceExpenseDecision.APPROVED) | ~models.Q(reason="")),
                name="ck_fin_exp_rejection_reason_required",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Expense approval decisions are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Expense approval decisions cannot be deleted.")


class FinanceExpensePayout(DecoupledAuditableModel):
    """External payout request and reconciliation state for an approved expense."""

    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="finance_expense_payouts"
    )
    expense = models.ForeignKey(
        FinanceExpenseDraft, on_delete=models.PROTECT, related_name="payout_attempts"
    )
    attempt_number = models.PositiveIntegerField()
    payout_reference = models.UUIDField(default=uuid4, unique=True, editable=False)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    settlement_method = models.CharField(max_length=24, choices=FinanceExpenseSettlementMethod.choices)
    status = models.CharField(
        max_length=16,
        choices=FinanceExpensePayoutStatus.choices,
        default=FinanceExpensePayoutStatus.QUEUED,
    )
    provider_reference = models.CharField(max_length=160, blank=True, default="")
    failure_reason = models.CharField(max_length=1000, blank=True, default="")
    payment_journal = models.OneToOneField(
        JournalEntry,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="expense_payout",
    )
    bank_statement_line = models.OneToOneField(
        FinanceBankStatementLine,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="expense_payout",
    )
    requested_by_id = models.UUIDField(db_index=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    reconciled_at = models.DateTimeField(null=True, blank=True)
    reconciled_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "fin_expense_payouts"
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["expense", "attempt_number"],
                name="uq_fin_exp_payout_attempt",
            ),
            models.UniqueConstraint(
                fields=["hospital", "provider_reference"],
                condition=~models.Q(provider_reference=""),
                name="uq_fin_exp_payout_provider_ref",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="ck_fin_exp_payout_amount_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=FinanceExpensePayoutStatus.values),
                name="ck_fin_exp_payout_status",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        status=FinanceExpensePayoutStatus.QUEUED,
                        submitted_at__isnull=True,
                        paid_at__isnull=True,
                        reconciled_at__isnull=True,
                    )
                    | models.Q(
                        status=FinanceExpensePayoutStatus.SUBMITTED,
                        submitted_at__isnull=False,
                        paid_at__isnull=True,
                        reconciled_at__isnull=True,
                    )
                    | models.Q(
                        status=FinanceExpensePayoutStatus.PAID,
                        submitted_at__isnull=False,
                        paid_at__isnull=False,
                        reconciled_at__isnull=True,
                    )
                    | models.Q(
                        status=FinanceExpensePayoutStatus.FAILED,
                        submitted_at__isnull=False,
                        paid_at__isnull=True,
                        reconciled_at__isnull=True,
                    )
                    | models.Q(
                        status=FinanceExpensePayoutStatus.RECONCILED,
                        submitted_at__isnull=False,
                        paid_at__isnull=False,
                        reconciled_at__isnull=False,
                    )
                ),
                name="ck_fin_exp_payout_lifecycle_meta",
            ),
        ]
        indexes = [
            models.Index(
                fields=["hospital", "status", "created_at"],
                name="idx_fin_exp_payout_status",
            )
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("Finance expense payout history cannot be deleted.")


class FinancePettyCashFund(DecoupledAuditableModel):
    """Hospital-scoped fund setup; operational cash movements are separate workflows."""

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="finance_petty_cash_funds",
    )
    ledger_account = models.ForeignKey(
        FinanceAccount,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="petty_cash_funds",
        db_column="cash_account_id",
    )
    cost_centre = models.ForeignKey(
        FinanceCostCentre,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="petty_cash_funds",
    )
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "fin_petty_cash_funds"
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "code"], name="uq_fin_petty_fund_code"
            ),
            models.CheckConstraint(
                condition=~models.Q(code=""), name="ck_fin_petty_fund_code"
            ),
            models.CheckConstraint(
                condition=~models.Q(name=""), name="ck_fin_petty_fund_name"
            ),
        ]
        indexes = [
            models.Index(
                fields=["hospital", "is_active", "code"],
                name="idx_fin_petty_fund_active",
            )
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "Petty cash fund history cannot be deleted; deactivate it instead."
        )


class FinancePettyCashTransactionType(models.TextChoices):
    FUNDING = "funding", "Fund issue"
    EXPENSE = "expense", "Petty cash expense"
    REPLENISHMENT = "replenishment", "Replenishment"
    RETURN = "return", "Cash return"


class FinancePettyCashTransactionStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SUBMITTED = "submitted", "Submitted"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    POSTED = "posted", "Posted"


class FinancePettyCashTransaction(DecoupledAuditableModel):
    """Append-preserving, approved and journal-backed petty-cash movement."""

    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="petty_cash_transactions"
    )
    fund = models.ForeignKey(
        FinancePettyCashFund, on_delete=models.PROTECT, related_name="transactions"
    )
    transaction_number = models.CharField(max_length=80)
    transaction_type = models.CharField(
        max_length=20, choices=FinancePettyCashTransactionType.choices
    )
    transaction_date = models.DateField()
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    payee_or_source = models.CharField(max_length=200)
    purpose = models.CharField(max_length=500)
    reference_number = models.CharField(max_length=120, blank=True, default="")
    debit_account = models.ForeignKey(
        FinanceAccount, on_delete=models.PROTECT, related_name="petty_cash_debit_transactions"
    )
    credit_account = models.ForeignKey(
        FinanceAccount, on_delete=models.PROTECT, related_name="petty_cash_credit_transactions"
    )
    status = models.CharField(
        max_length=16,
        choices=FinancePettyCashTransactionStatus.choices,
        default=FinancePettyCashTransactionStatus.DRAFT,
    )
    submitted_by_id = models.UUIDField(null=True, blank=True, db_index=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_by_id = models.UUIDField(null=True, blank=True, db_index=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    rejected_by_id = models.UUIDField(null=True, blank=True, db_index=True)
    rejected_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True, default="")
    journal_entry = models.OneToOneField(
        JournalEntry, null=True, blank=True, on_delete=models.PROTECT,
        related_name="petty_cash_transaction",
    )
    posted_by_id = models.UUIDField(null=True, blank=True, db_index=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "fin_petty_cash_transactions"
        ordering = ["-transaction_date", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "transaction_number"],
                name="uq_fin_petty_tx_hospital_number",
            ),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="ck_fin_petty_tx_amount"),
            models.CheckConstraint(
                condition=models.Q(status__in=FinancePettyCashTransactionStatus.values),
                name="ck_fin_petty_tx_status",
            ),
            models.CheckConstraint(
                condition=~models.Q(debit_account=models.F("credit_account")),
                name="ck_fin_petty_tx_accounts_distinct",
            ),
        ]
        indexes = [
            models.Index(fields=["hospital", "fund", "transaction_date"], name="idx_fin_petty_tx_date"),
            models.Index(fields=["hospital", "status", "transaction_date"], name="idx_fin_petty_tx_status"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            previous = type(self).objects.filter(pk=self.pk).values("status").first()
            if previous and previous["status"] == FinancePettyCashTransactionStatus.POSTED:
                raise PermissionError("Posted petty-cash transactions are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Petty-cash transaction history cannot be deleted.")


class FinancePettyCashReconciliationStatus(models.TextChoices):
    SUBMITTED = "submitted", "Submitted"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"


class FinancePettyCashReconciliation(DecoupledAuditableModel):
    """A physical cash count and immutable expected-balance snapshot."""

    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="petty_cash_reconciliations"
    )
    fund = models.ForeignKey(
        FinancePettyCashFund, on_delete=models.PROTECT, related_name="reconciliations"
    )
    count_date = models.DateField()
    expected_amount = models.DecimalField(max_digits=18, decimal_places=2)
    counted_amount = models.DecimalField(max_digits=18, decimal_places=2)
    variance_amount = models.DecimalField(max_digits=18, decimal_places=2)
    notes = models.CharField(max_length=1000, blank=True, default="")
    status = models.CharField(
        max_length=16, choices=FinancePettyCashReconciliationStatus.choices,
        default=FinancePettyCashReconciliationStatus.SUBMITTED,
    )
    submitted_by_id = models.UUIDField(db_index=True)
    submitted_at = models.DateTimeField()
    reviewed_by_id = models.UUIDField(null=True, blank=True, db_index=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        db_table = "fin_petty_cash_reconciliations"
        ordering = ["-count_date", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(expected_amount__gte=0), name="ck_fin_petty_rec_expected"),
            models.CheckConstraint(condition=models.Q(counted_amount__gte=0), name="ck_fin_petty_rec_counted"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            previous = type(self).objects.filter(pk=self.pk).values(
                "hospital_id", "fund_id", "count_date", "expected_amount",
                "counted_amount", "variance_amount", "notes", "submitted_by_id",
                "submitted_at",
            ).first()
            if previous and any(previous[field] != getattr(self, field) for field in previous):
                raise PermissionError("Petty-cash reconciliation count snapshots are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Petty-cash reconciliation history cannot be deleted.")


class FinancePettyCashMovementType(models.TextChoices):
    OPENING = "opening_balance", "Opening balance"
    ISSUE = "issue", "Cash issue or advance"
    SETTLEMENT = "settlement", "Expense claim settlement"
    RETURN = "return", "Cash return"
    REPLENISHMENT = "replenishment", "Replenishment"
    COUNT = "cash_count", "Physical cash count"
    VARIANCE = "variance", "Count variance adjustment"


class FinancePettyCashMovementStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SUBMITTED = "submitted", "Submitted"
    DEPARTMENT_APPROVED = "department_approved", "Department approved"
    APPROVED = "approved", "Finance approved"
    REJECTED = "rejected", "Rejected"
    POSTED = "posted", "Posted"


class FinancePettyCashMovement(DecoupledAuditableModel):
    """Controlled, auditable petty-cash activity. No movement is implicit."""

    advance = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="clearances")

    @property
    def posted_offset(self):
        if not self.journal_entry_id:
            return None
        offset = getattr(self.journal_entry, "reversal_entry", None)
        if offset and offset.hospital_id == self.hospital_id and offset.status == "posted":
            return offset.pk
        return None

    def outstanding_advance(self):
        used = self.clearances.filter(hospital_id=self.hospital_id, fund_id=self.fund_id,
            status="posted").exclude(journal_entry__reversal_entry__status="posted").aggregate(total=models.Sum("amount"))["total"]
        return self.amount - (used or Decimal("0.00"))

    hospital = models.ForeignKey(HospitalProfile, on_delete=models.PROTECT, related_name="finance_petty_cash_movements")
    fund = models.ForeignKey(FinancePettyCashFund, on_delete=models.PROTECT, related_name="movements")
    movement_type = models.CharField(max_length=20, choices=FinancePettyCashMovementType.choices)
    transaction_date = models.DateField()
    period = models.ForeignKey(FinancialPeriod, on_delete=models.PROTECT, related_name="petty_cash_movements")
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    physical_cash = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    variance_is_excess = models.BooleanField(null=True, blank=True)
    counterpart_account = models.ForeignKey(FinanceAccount, null=True, blank=True, on_delete=models.PROTECT, related_name="petty_cash_movements")
    custodian_assignment = models.ForeignKey("FinancePettyCashCustodianAssignment", null=True, blank=True, on_delete=models.PROTECT, related_name="movements")
    description = models.CharField(max_length=500)
    source_reference = models.CharField(max_length=160, blank=True, default="")
    status = models.CharField(max_length=20, choices=FinancePettyCashMovementStatus.choices, default=FinancePettyCashMovementStatus.DRAFT)
    department_approved_by_id = models.UUIDField(null=True, blank=True)
    department_approved_at = models.DateTimeField(null=True, blank=True)
    finance_approved_by_id = models.UUIDField(null=True, blank=True)
    finance_approved_at = models.DateTimeField(null=True, blank=True)
    rejected_by_id = models.UUIDField(null=True, blank=True)
    rejected_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True, default="")
    journal_entry = models.OneToOneField(JournalEntry, null=True, blank=True, on_delete=models.PROTECT, related_name="petty_cash_movement")
    posted_by_id = models.UUIDField(null=True, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "fin_petty_cash_movements"
        ordering = ["-transaction_date", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0) | models.Q(movement_type=FinancePettyCashMovementType.COUNT, amount=0), name="ck_fin_petty_move_amount_positive"),
            models.CheckConstraint(condition=models.Q(physical_cash__isnull=True) | models.Q(physical_cash__gte=0), name="ck_fin_petty_physical_cash_nonnegative"),
            models.UniqueConstraint(fields=["fund"], condition=models.Q(movement_type=FinancePettyCashMovementType.OPENING, status=FinancePettyCashMovementStatus.POSTED), name="uq_fin_petty_posted_opening"),
        ]
        indexes = [models.Index(fields=["hospital", "fund", "status", "transaction_date"], name="idx_fin_petty_move_queue")]

    def delete(self, *args, **kwargs):
        raise PermissionError("Petty cash movement history cannot be deleted.")


class FinanceFinancialAdjustment(DecoupledAuditableModel):
    """Immutable control record linking a posted journal correction to its source."""

    hospital = models.ForeignKey(HospitalProfile, on_delete=models.PROTECT, related_name="finance_adjustments")
    original_journal = models.ForeignKey(JournalEntry, on_delete=models.PROTECT, related_name="financial_adjustments")
    adjustment_journal = models.OneToOneField(JournalEntry, on_delete=models.PROTECT, related_name="financial_adjustment")
    reason = models.CharField(max_length=500)
    posted_by_id = models.UUIDField(null=True, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "fin_financial_adjustments"
        ordering = ["-created_at"]

    def delete(self, *args, **kwargs):
        raise PermissionError("Financial adjustment history cannot be deleted.")

class FinanceVoucherType(models.TextChoices):
    RECEIPT = "receipt", "Receipt"
    PAYMENT = "payment", "Payment"
    CONTRA = "contra", "Contra"


class FinanceVoucherStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SUBMITTED = "submitted", "Submitted"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    POSTED = "posted", "Posted"
    CANCELLED = "cancelled", "Cancelled"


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
    cost_centre = models.ForeignKey(FinanceCostCentre, null=True, blank=True, on_delete=models.PROTECT, related_name="accounting_vouchers")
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
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by_id = models.UUIDField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by_id = models.UUIDField(null=True, blank=True)
    rejected_at = models.DateTimeField(null=True, blank=True)
    rejected_by_id = models.UUIDField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True, default="")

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
    planned_payment_date = models.DateField(null=True, blank=True)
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
                condition=models.Q(planned_payment_date__isnull=True)
                | models.Q(planned_payment_date__gte=models.F("invoice_date")),
                name="ck_fin_ap_plan_after_invoice",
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
                    "planned_payment_date",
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


class PayableDocument(DecoupledAuditableModel):
    """Keep invoice evidence private and transactional, with no public media URL."""

    invoice = models.ForeignKey(PayableInvoice, on_delete=models.PROTECT, related_name="documents")
    original_filename = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=120)
    file_size_bytes = models.PositiveIntegerField()
    sha256_checksum = models.CharField(max_length=64)
    content = models.BinaryField()
    status = models.CharField(max_length=16, choices=FinanceAttachmentStatus.choices,
                              default=FinanceAttachmentStatus.QUARANTINED)
    scanned_at = models.DateTimeField(null=True)

    class Meta:
        db_table = "fin_payable_documents"
        constraints = [
            models.UniqueConstraint(fields=["invoice", "sha256_checksum"], name="uq_fin_ap_document"),
            models.CheckConstraint(condition=models.Q(file_size_bytes__range=(1, 10485760)),
                                   name="ck_fin_ap_document_size"),
            models.CheckConstraint(condition=(
                models.Q(status="quarantined", scanned_at__isnull=True)
                | models.Q(status__in=["safe", "rejected"], scanned_at__isnull=False)
            ), name="ck_fin_ap_document_scan"),
        ]


class PaymentPlanRevision(DecoupledAuditableModel):
    invoice = models.ForeignKey(PayableInvoice, on_delete=models.PROTECT, related_name="payment_plans")
    version = models.PositiveIntegerField()
    planned_date = models.DateField(null=True)
    reason = models.CharField(max_length=500)

    class Meta:
        db_table = "fin_payment_plan_revisions"
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(fields=["invoice", "version"], name="uq_fin_payment_plan_version"),
        ]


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

class FinanceCorrectionEvent(DecoupledAuditableModel):
    """Append-only requests and independent decisions bound to a specific closure."""

    hospital = models.ForeignKey(HospitalProfile, on_delete=models.PROTECT)
    year = models.ForeignKey(FiscalYear, null=True, on_delete=models.PROTECT)
    statement = models.ForeignKey(FinanceBankStatementLine, null=True, on_delete=models.PROTECT)
    original = models.OneToOneField("self", null=True, on_delete=models.PROTECT, related_name="outcome")
    recorded_at = models.DateTimeField()
    match_evidence = models.JSONField(default=dict, blank=True)
    action = models.CharField(max_length=16)
    reason = models.CharField(max_length=1000)
    authority = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(year__isnull=False,statement__isnull=True)
                           | models.Q(year__isnull=True,statement__isnull=False)),
                name="fin_correction_one_target",
            )
        ]


class FinanceReopenRequest(DecoupledAuditableModel):
    period = models.ForeignKey(FinancialPeriod, on_delete=models.PROTECT)
    closed_at = models.DateTimeField()
    reason = models.CharField(max_length=1000)
    decision = models.CharField(max_length=10, default="pending")
    reviewed_at = models.DateTimeField(null=True)
    reviewer_id = models.UUIDField(null=True)
    review_reason = models.CharField(max_length=1000, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["period"], condition=models.Q(decision="pending"),
                                    name="fin_one_pending_reopen"),
            models.CheckConstraint(condition=~models.Q(reviewer_id=models.F("created_by_id")),
                                   name="fin_reopen_independent"),
        ]


class FinancePolicyProposal(DecoupledAuditableModel):
    """Immutable proposal content. Only a separate governed release authorizes use."""

    hospital = models.ForeignKey(HospitalProfile, on_delete=models.PROTECT)
    kind = models.CharField(max_length=20, choices=[("tax", "Tax"), ("approval", "Approval"),
                                                   ("cash_flow", "Cash flow"), ("mapping", "Account mapping"),
                                                   ("numbering", "Voucher numbering"), ("binding", "Configuration release"), ("register", "Policy register")])
    name = models.CharField(max_length=120)
    version = models.PositiveIntegerField()
    effective_from = models.DateField()
    effective_until = models.DateField(null=True, blank=True)
    owner_reference = models.CharField(max_length=200)
    terms = models.JSONField()
    is_active = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["hospital", "kind", "name", "version"],
                                    name="fin_policy_unique_version"),
            models.CheckConstraint(condition=models.Q(is_active=False), name="fin_proposals_inactive"),
            models.CheckConstraint(condition=models.Q(effective_until__gte=models.F("effective_from")),
                                   name="fin_policy_dates"),
        ]


class FinancePolicyEvent(DecoupledAuditableModel):
    proposal = models.ForeignKey(FinancePolicyProposal, on_delete=models.PROTECT, related_name="events")
    sequence = models.PositiveIntegerField()
    action = models.CharField(max_length=24)
    state = models.CharField(max_length=24)
    reason = models.CharField(max_length=1000)
    authority = models.CharField(max_length=200)

    class Meta:
        ordering = ["sequence"]
        unique_together = [("proposal", "sequence"), ("proposal", "action")]


class FinanceTaxSnapshot(DecoupledAuditableModel):
    hospital = models.ForeignKey(HospitalProfile, on_delete=models.PROTECT)
    proposal = models.ForeignKey(FinancePolicyProposal, on_delete=models.PROTECT)
    source_type = models.CharField(max_length=12)
    source_id = models.UUIDField()
    source_date = models.DateField()
    credit_of = models.ForeignKey("self", null=True, on_delete=models.PROTECT, related_name="credits")
    inputs = models.JSONField()
    result = models.JSONField()

    class Meta:
        unique_together = [("hospital", "source_type", "source_id")]


class FinanceTaxException(DecoupledAuditableModel):
    hospital = models.ForeignKey(HospitalProfile, on_delete=models.PROTECT)
    source_type = models.CharField(max_length=12)
    source_id = models.UUIDField()
    source_date = models.DateField()
    reason = models.CharField(max_length=500)


class FinanceAuthorityApplication(DecoupledAuditableModel):
    request = models.OneToOneField(FinanceExpenseAuthorityRequest, on_delete=models.PROTECT)
    authority = models.ForeignKey(FinanceExpenseApprovalAuthority, on_delete=models.PROTECT)
    approval_reference = models.CharField(max_length=200)
    effective_from = models.DateTimeField()
    effective_until = models.DateTimeField(null=True)


class FinancePettyCashCustodianAssignment(DecoupledAuditableModel):
    """Append-preserving custodian assignment history for a petty cash fund."""

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="finance_petty_cash_custodian_assignments",
    )
    fund = models.ForeignKey(
        FinancePettyCashFund,
        on_delete=models.PROTECT,
        related_name="custodian_assignments",
    )
    custodian = models.ForeignKey(
        "iam.User",
        on_delete=models.PROTECT,
        related_name="petty_cash_custodian_assignments",
    )
    assigned_at = models.DateTimeField(auto_now_add=True)
    assigned_by_id = models.UUIDField(db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by_id = models.UUIDField(null=True, blank=True, db_index=True)
    revoke_reason = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        db_table = "fin_petty_cash_custodian_assignments"
        ordering = ["-assigned_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["fund"],
                condition=models.Q(revoked_at__isnull=True),
                name="uq_fin_petty_cash_active_custodian",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(revoked_at__isnull=True, revoked_by_id__isnull=True, revoke_reason="")
                    | models.Q(revoked_at__isnull=False, revoked_by_id__isnull=False, revoke_reason__gt="")
                ),
                name="ck_fin_petty_cash_custodian_revoke",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(revoked_at__isnull=True, is_active=True)
                    | models.Q(revoked_at__isnull=False, is_active=False)
                ),
                name="ck_fin_petty_cash_custodian_active",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("Petty cash custodian assignment history cannot be deleted.")


class FinanceReversalEvidence(models.Model):
    """Immutable reviewed instruction bound to the compensating journal."""
    reversal = models.OneToOneField(JournalEntry, primary_key=True, on_delete=models.PROTECT)
    hospital = models.ForeignKey(HospitalProfile, on_delete=models.PROTECT)
    digest = models.CharField(max_length=64)
    reference = models.CharField(max_length=200)
    provider_return = models.CharField(max_length=200, null=True)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["hospital", "provider_return"],
                                    name="fin_unique_provider_return"),
        ]


class FinanceTaxCategory(models.TextChoices):
    GST = "gst", "GST"
    TDS = "tds", "TDS"
    EXEMPT = "exempt", "Exempt"
    OTHER = "other", "Other Statutory Tax"


class FinanceTaxDirection(models.TextChoices):
    OUTPUT = "output", "Output Tax (Collected)"
    INPUT = "input", "Input Tax (Paid)"


class FinanceTaxConfiguration(DecoupledAuditableModel):
    """Hospital-scoped, policy-gated tax configuration (FIN-018)."""

    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="finance_tax_configs"
    )
    tax_code = models.CharField(max_length=40)
    tax_name = models.CharField(max_length=160)
    tax_category = models.CharField(
        max_length=16, choices=FinanceTaxCategory.choices, default=FinanceTaxCategory.GST
    )
    rate_percent = models.DecimalField(max_digits=7, decimal_places=4)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    is_hospital_approved = models.BooleanField(default=False)
    approved_by_id = models.UUIDField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    output_tax_account = models.ForeignKey(
        FinanceAccount,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="output_tax_configs",
    )
    input_tax_account = models.ForeignKey(
        FinanceAccount,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="input_tax_configs",
    )

    class Meta:
        db_table = "fin_tax_configurations"
        ordering = ["tax_code", "-effective_from"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "tax_code", "effective_from"],
                name="uq_fin_tax_cfg_hospital_code_from",
            ),
            models.CheckConstraint(
                condition=models.Q(rate_percent__gte=0) & models.Q(rate_percent__lte=100),
                name="ck_fin_tax_rate_0_100",
            ),
        ]


class FinanceTaxTransaction(DecoupledAuditableModel):
    """Statutory tax register entry linked to source transactions and optional GL journal (FIN-018)."""

    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="finance_tax_transactions"
    )
    tax_config = models.ForeignKey(
        FinanceTaxConfiguration, on_delete=models.PROTECT, related_name="transactions"
    )
    direction = models.CharField(
        max_length=12, choices=FinanceTaxDirection.choices, default=FinanceTaxDirection.OUTPUT
    )
    source_module = models.CharField(max_length=40)
    source_reference = models.CharField(max_length=160)
    transaction_date = models.DateField()
    taxable_amount = models.DecimalField(max_digits=18, decimal_places=2)
    tax_amount = models.DecimalField(max_digits=18, decimal_places=2)
    journal_entry = models.ForeignKey(
        JournalEntry,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="tax_transactions",
    )

    class Meta:
        db_table = "fin_tax_transactions"
        ordering = ["-transaction_date", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "tax_config", "source_module", "source_reference"],
                name="uq_fin_tax_tx_source_idempotent",
            ),
            models.CheckConstraint(
                condition=models.Q(taxable_amount__gte=0) & models.Q(tax_amount__gte=0),
                name="ck_fin_tax_tx_non_negative",
            ),
        ]
