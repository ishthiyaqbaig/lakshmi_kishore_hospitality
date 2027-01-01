import uuid

from apps.finance.migration_compat import make_compatible
import django.db.models.deletion
from django.db import migrations, models

from apps.finance.migration_compat import make_compatible

APPEND_ONLY_GUARD_SQL = r"""
CREATE OR REPLACE FUNCTION fin_protect_expense_approval_history() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Finance expense approval history is append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS fin_expense_attempt_append_only ON fin_expense_approval_attempts;
CREATE TRIGGER fin_expense_attempt_append_only
BEFORE UPDATE OR DELETE ON fin_expense_approval_attempts
FOR EACH ROW EXECUTE FUNCTION fin_protect_expense_approval_history();

DROP TRIGGER IF EXISTS fin_expense_decision_append_only ON fin_expense_approval_decisions;
CREATE TRIGGER fin_expense_decision_append_only
BEFORE UPDATE OR DELETE ON fin_expense_approval_decisions
FOR EACH ROW EXECUTE FUNCTION fin_protect_expense_approval_history();
"""

REVERSE_APPEND_ONLY_GUARD_SQL = r"""
DROP TRIGGER IF EXISTS fin_expense_decision_append_only ON fin_expense_approval_decisions;
DROP TRIGGER IF EXISTS fin_expense_attempt_append_only ON fin_expense_approval_attempts;
DROP FUNCTION IF EXISTS fin_protect_expense_approval_history();
"""

EXPENSE_DRAFT_LIFECYCLE_SQL = r"""
CREATE OR REPLACE FUNCTION fin_protect_expense_draft() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Finance expense draft history cannot be deleted';
    END IF;
    IF TG_OP = 'UPDATE' AND (
       NEW.id IS DISTINCT FROM OLD.id
       OR NEW.hospital_id IS DISTINCT FROM OLD.hospital_id
       OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
    ) THEN
        RAISE EXCEPTION 'Finance expense identity and hospital scope are immutable';
    END IF;
    IF NEW.status NOT IN ('draft', 'submitted', 'department_approved', 'approved', 'rejected')
       OR NEW.currency_code <> 'INR' OR NOT NEW.is_active THEN
        RAISE EXCEPTION 'Finance expense lifecycle state or currency is invalid';
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.status IS DISTINCT FROM OLD.status THEN
        IF NOT (
            (OLD.status IN ('draft', 'rejected') AND NEW.status = 'submitted')
            OR (OLD.status = 'submitted' AND NEW.status IN ('department_approved', 'rejected'))
            OR (OLD.status = 'department_approved' AND NEW.status IN ('approved', 'rejected'))
        ) OR current_setting('nextcare.finance.expense_transition', true)
             IS DISTINCT FROM NEW.id::text || ':' || NEW.status THEN
            RAISE EXCEPTION 'Finance expense status transition is invalid or unauthorized';
        END IF;
    END IF;
    IF NEW.cost_centre_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM fin_cost_centres c
        WHERE c.id = NEW.cost_centre_id AND c.hospital_id = NEW.hospital_id AND c.is_active
    ) THEN
        RAISE EXCEPTION 'Finance expense cost centre must be active in the same hospital';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

REVERSE_EXPENSE_DRAFT_LIFECYCLE_SQL = r"""
CREATE OR REPLACE FUNCTION fin_protect_expense_draft() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Finance expense draft history cannot be deleted';
    END IF;
    IF TG_OP = 'UPDATE' AND (
       NEW.id IS DISTINCT FROM OLD.id OR NEW.hospital_id IS DISTINCT FROM OLD.hospital_id
       OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id OR NEW.created_at IS DISTINCT FROM OLD.created_at
    ) THEN
        RAISE EXCEPTION 'Finance expense draft identity and hospital scope are immutable';
    END IF;
    IF NEW.status <> 'draft' OR NEW.currency_code <> 'INR' OR NOT NEW.is_active THEN
        RAISE EXCEPTION 'Finance expense drafts are draft-only INR records';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

POLICY_SCOPE_GUARD_SQL = r"""
CREATE OR REPLACE FUNCTION fin_guard_expense_evidence_policy_scope() RETURNS trigger AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM fin_expense_categories c
        WHERE c.id = NEW.category_id AND c.hospital_id = NEW.hospital_id
    ) THEN
        RAISE EXCEPTION 'Expense evidence policy category must belong to the same hospital';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_expense_evidence_policy_scope
BEFORE INSERT OR UPDATE ON fin_expense_evidence_policies
FOR EACH ROW EXECUTE FUNCTION fin_guard_expense_evidence_policy_scope();

CREATE OR REPLACE FUNCTION fin_guard_expense_approval_authority_scope() RETURNS trigger AS $$
BEGIN
    IF NEW.department_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM departments d
        WHERE d.id = NEW.department_id AND d.hospital_id = NEW.hospital_id
    ) THEN
        RAISE EXCEPTION 'Expense approver department must belong to the same hospital';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_expense_approval_authority_scope
BEFORE INSERT OR UPDATE ON fin_expense_approval_authorities
FOR EACH ROW EXECUTE FUNCTION fin_guard_expense_approval_authority_scope();
"""

REVERSE_POLICY_SCOPE_GUARD_SQL = r"""
DROP TRIGGER IF EXISTS fin_expense_approval_authority_scope ON fin_expense_approval_authorities;
DROP FUNCTION IF EXISTS fin_guard_expense_approval_authority_scope();
DROP TRIGGER IF EXISTS fin_expense_evidence_policy_scope ON fin_expense_evidence_policies;
DROP FUNCTION IF EXISTS fin_guard_expense_evidence_policy_scope();
"""


def reject_duplicate_expense_references(apps, schema_editor):
    Expense = apps.get_model("finance", "FinanceExpenseDraft")
    duplicate = (
        Expense.objects.exclude(reference_number="")
        .values("hospital_id", "reference_number")
        .annotate(total=models.Count("id"))
        .filter(total__gt=1)
        .order_by("hospital_id", "reference_number")
        .first()
    )
    if duplicate:
        raise RuntimeError(
            "Finance expense submission migration found duplicate nonempty source references "
            f"within hospital {duplicate['hospital_id']}; reconcile these records before migration."
        )


class Migration(migrations.Migration):
    dependencies = [
        ("administration", "0001_initial"),
        ("finance", "0018_finance_petty_cash_funds"),
        ("iam", "0006_finance_expense_workflow_permissions"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="financeexpensedraft",
            name="ck_fin_expense_draft_status_draft",
        ),
        migrations.AlterField(
            model_name="financeexpensedraft",
            name="status",
            field=models.CharField(choices=[("draft", "Draft"), ("submitted", "Submitted for department approval"), ("department_approved", "Department approved"), ("approved", "Finance approved"), ("rejected", "Rejected")], default="draft", max_length=24),
        ),
        migrations.AddConstraint(
            model_name="financeexpensedraft",
            constraint=models.CheckConstraint(
                condition=models.Q(status__in=["draft", "submitted", "department_approved", "approved", "rejected"]),
                name="ck_fin_expense_draft_status_draft",
            ),
        ),
        make_compatible(migrations.AddField(
            model_name="financeexpensedraft",
            name="settlement_method",
            field=models.CharField(blank=True, choices=[("bank_transfer", "Bank transfer"), ("cheque", "Cheque"), ("cash", "Cash")], default="", max_length=24),
        )),
        make_compatible(migrations.AddConstraint(
            model_name="financeexpensedraft",
            constraint=models.CheckConstraint(condition=models.Q(settlement_method="") | models.Q(settlement_method__in=["bank_transfer", "cheque", "cash"]), name="ck_fin_exp_settlement_method"),
        )),
        migrations.RunPython(reject_duplicate_expense_references, migrations.RunPython.noop),
        make_compatible(migrations.AddConstraint(
            model_name="financeexpensedraft",
            constraint=models.UniqueConstraint(condition=~models.Q(reference_number=""), fields=("hospital", "reference_number"), name="uq_fin_exp_hospital_reference"),
        )),
        migrations.RunSQL(EXPENSE_DRAFT_LIFECYCLE_SQL, REVERSE_EXPENSE_DRAFT_LIFECYCLE_SQL),
        make_compatible(migrations.AddIndex(
            model_name="financeexpensedraft",
            index=models.Index(fields=["hospital", "status", "expense_date"], name="idx_fin_exp_hosp_status_date"),
        )),
        make_compatible(migrations.CreateModel(
            name="FinanceExpenseEvidencePolicy",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("evidence_type", models.CharField(choices=[("supplier_invoice_bill", "Supplier invoice or bill"), ("employee_receipt", "Employee original receipt"), ("employee_claim_details", "Employee claim details"), ("petty_cash_receipt", "Petty cash receipt"), ("petty_cash_exception_justification", "Petty cash exception justification"), ("recurring_period_invoice", "Recurring period invoice"), ("approved_advance_request", "Approved advance request"), ("advance_settlement", "Advance settlement evidence"), ("emergency_expense_evidence", "Emergency expense evidence")], max_length=40)),
                ("category", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="evidence_policies", to="finance.financeexpensecategory")),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="expense_evidence_policies", to="administration.hospitalprofile")),
            ],
            options={"db_table": "fin_expense_evidence_policies"},
        )),
        make_compatible(migrations.AddConstraint(
            model_name="financeexpenseevidencepolicy",
            constraint=models.UniqueConstraint(fields=("hospital", "category", "evidence_type"), name="uq_fin_exp_evidence_policy_type"),
        )),
        make_compatible(migrations.AddIndex(
            model_name="financeexpenseevidencepolicy",
            index=models.Index(fields=["hospital", "category", "is_active"], name="idx_fin_exp_ev_policy_active"),
        )),
        make_compatible(migrations.CreateModel(
            name="FinanceExpenseApprovalAuthority",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("stage", models.CharField(choices=[("department", "Department"), ("finance", "Finance")], max_length=20)),
                ("maximum_amount", models.DecimalField(decimal_places=2, max_digits=18)),
                ("approver", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="finance_expense_authorities", to="iam.user")),
                ("department", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="finance_expense_approval_authorities", to="administration.department")),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="expense_approval_authorities", to="administration.hospitalprofile")),
            ],
            options={"db_table": "fin_expense_approval_authorities"},
        )),
        make_compatible(migrations.AddConstraint(
            model_name="financeexpenseapprovalauthority",
            constraint=models.CheckConstraint(condition=models.Q(maximum_amount__gt=0), name="ck_fin_exp_authority_limit_positive"),
        )),
        make_compatible(migrations.AddConstraint(
            model_name="financeexpenseapprovalauthority",
            constraint=models.CheckConstraint(condition=(models.Q(stage="department", department__isnull=False) | models.Q(stage="finance", department__isnull=True)), name="ck_fin_exp_authority_stage_scope"),
        )),
        make_compatible(migrations.AddConstraint(
            model_name="financeexpenseapprovalauthority",
            constraint=models.UniqueConstraint(condition=models.Q(department__isnull=False, is_active=True), fields=("hospital", "approver", "stage", "department"), name="uq_fin_exp_authority_department"),
        )),
        make_compatible(migrations.AddConstraint(
            model_name="financeexpenseapprovalauthority",
            constraint=models.UniqueConstraint(condition=models.Q(stage="finance", is_active=True), fields=("hospital", "approver", "stage"), name="uq_fin_exp_authority_finance"),
        )),
        make_compatible(migrations.AddIndex(
            model_name="financeexpenseapprovalauthority",
            index=models.Index(fields=["hospital", "approver", "stage", "is_active"], name="idx_fin_exp_auth_user_stage"),
        )),
        make_compatible(migrations.AddIndex(
            model_name="financeexpenseapprovalauthority",
            index=models.Index(fields=["hospital", "department", "stage", "is_active"], name="idx_fin_exp_auth_dept_stage"),
        )),
        make_compatible(migrations.CreateModel(
            name="FinanceExpenseApprovalAttempt",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("attempt_number", models.PositiveIntegerField()),
                ("submitted_by_id", models.UUIDField(db_index=True)),
                ("submitted_at", models.DateTimeField()),
                ("evidence_exception_reason", models.CharField(blank=True, default="", max_length=1000)),
                ("expense", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="approval_attempts", to="finance.financeexpensedraft")),
            ],
            options={"db_table": "fin_expense_approval_attempts"},
        )),
        make_compatible(migrations.AddConstraint(
            model_name="financeexpenseapprovalattempt",
            constraint=models.UniqueConstraint(fields=("expense", "attempt_number"), name="uq_fin_exp_attempt_number"),
        )),
        make_compatible(migrations.AddConstraint(
            model_name="financeexpenseapprovalattempt",
            constraint=models.CheckConstraint(condition=models.Q(attempt_number__gt=0), name="ck_fin_exp_attempt_positive"),
        )),
        make_compatible(migrations.CreateModel(
            name="FinanceExpenseApprovalDecision",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("stage", models.CharField(choices=[("department", "Department"), ("finance", "Finance")], max_length=20)),
                ("decision", models.CharField(choices=[("approved", "Approved"), ("rejected", "Rejected")], max_length=20)),
                ("decided_by_id", models.UUIDField(db_index=True)),
                ("decided_at", models.DateTimeField()),
                ("reason", models.CharField(blank=True, default="", max_length=1000)),
                ("attempt", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="decisions", to="finance.financeexpenseapprovalattempt")),
            ],
            options={"db_table": "fin_expense_approval_decisions"},
        )),
        make_compatible(migrations.AddConstraint(
            model_name="financeexpenseapprovaldecision",
            constraint=models.UniqueConstraint(fields=("attempt", "stage"), name="uq_fin_exp_decision_stage"),
        )),
        make_compatible(migrations.AddConstraint(
            model_name="financeexpenseapprovaldecision",
            constraint=models.CheckConstraint(condition=(models.Q(decision="approved") | ~models.Q(reason="")), name="ck_fin_exp_rejection_reason_required"),
        )),
        migrations.RunSQL(APPEND_ONLY_GUARD_SQL, REVERSE_APPEND_ONLY_GUARD_SQL),
        migrations.RunSQL(POLICY_SCOPE_GUARD_SQL, REVERSE_POLICY_SCOPE_GUARD_SQL),
    ]

    # The independent 0021 expense branch can be applied before this one.
    operations = [make_compatible(operation) for operation in operations]
