import uuid

from django.db import migrations, models
import django.db.models.deletion


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION fin_guard_petty_cash_transaction() RETURNS trigger AS $$
DECLARE fund_hospital uuid;
DECLARE cash_account uuid;
DECLARE debit_hospital uuid;
DECLARE credit_hospital uuid;
DECLARE debit_type varchar(16);
DECLARE credit_type varchar(16);
DECLARE debit_active boolean;
DECLARE credit_active boolean;
DECLARE debit_postable boolean;
DECLARE credit_postable boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Petty cash transaction history cannot be deleted';
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.status = 'posted' THEN
        RAISE EXCEPTION 'Posted petty cash transactions are immutable';
    END IF;
    SELECT hospital_id, cash_account_id INTO fund_hospital, cash_account
      FROM fin_petty_cash_funds WHERE id = NEW.fund_id;
    SELECT hospital_id, account_type, is_active, is_postable
      INTO debit_hospital, debit_type, debit_active, debit_postable
      FROM fin_accounts WHERE id = NEW.debit_account_id;
    SELECT hospital_id, account_type, is_active, is_postable
      INTO credit_hospital, credit_type, credit_active, credit_postable
      FROM fin_accounts WHERE id = NEW.credit_account_id;
    IF fund_hospital IS DISTINCT FROM NEW.hospital_id
       OR debit_hospital IS DISTINCT FROM NEW.hospital_id
       OR credit_hospital IS DISTINCT FROM NEW.hospital_id
       OR NOT debit_active OR NOT credit_active
       OR NOT debit_postable OR NOT credit_postable THEN
        RAISE EXCEPTION 'Petty cash fund and accounts must be active, postable and hospital-scoped';
    END IF;
    IF cash_account IS NULL THEN
        RAISE EXCEPTION 'Petty cash fund must have a cash account before transactions';
    END IF;
    IF NEW.transaction_type = 'expense' THEN
        IF NEW.credit_account_id IS DISTINCT FROM cash_account OR debit_type <> 'expense' THEN
            RAISE EXCEPTION 'Petty cash expense must debit expense and credit fund cash';
        END IF;
    ELSE
        IF NEW.debit_account_id IS DISTINCT FROM cash_account OR credit_type <> 'asset' THEN
            RAISE EXCEPTION 'Petty cash funding/return must debit fund cash and credit an asset';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_petty_cash_transaction_guard
BEFORE INSERT OR UPDATE OR DELETE ON fin_petty_cash_transactions
FOR EACH ROW EXECUTE FUNCTION fin_guard_petty_cash_transaction();

CREATE OR REPLACE FUNCTION fin_guard_petty_cash_reconciliation() RETURNS trigger AS $$
DECLARE fund_hospital uuid;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Petty cash reconciliation history cannot be deleted';
    END IF;
    SELECT hospital_id INTO fund_hospital FROM fin_petty_cash_funds WHERE id = NEW.fund_id;
    IF fund_hospital IS DISTINCT FROM NEW.hospital_id THEN
        RAISE EXCEPTION 'Petty cash reconciliation fund must belong to the same hospital';
    END IF;
    IF TG_OP = 'UPDATE' AND (
        NEW.hospital_id IS DISTINCT FROM OLD.hospital_id OR
        NEW.fund_id IS DISTINCT FROM OLD.fund_id OR
        NEW.count_date IS DISTINCT FROM OLD.count_date OR
        NEW.expected_amount IS DISTINCT FROM OLD.expected_amount OR
        NEW.counted_amount IS DISTINCT FROM OLD.counted_amount OR
        NEW.variance_amount IS DISTINCT FROM OLD.variance_amount OR
        NEW.notes IS DISTINCT FROM OLD.notes OR
        NEW.submitted_by_id IS DISTINCT FROM OLD.submitted_by_id OR
        NEW.submitted_at IS DISTINCT FROM OLD.submitted_at OR
        OLD.status <> 'submitted'
    ) THEN
        RAISE EXCEPTION 'Petty cash reconciliation count snapshot is immutable';
    END IF;
    IF NEW.variance_amount <> NEW.counted_amount - NEW.expected_amount THEN
        RAISE EXCEPTION 'Petty cash reconciliation variance does not match count and expected balance';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_petty_cash_reconciliation_guard
BEFORE INSERT OR UPDATE OR DELETE ON fin_petty_cash_reconciliations
FOR EACH ROW EXECUTE FUNCTION fin_guard_petty_cash_reconciliation();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS fin_petty_cash_reconciliation_guard ON fin_petty_cash_reconciliations;
DROP FUNCTION IF EXISTS fin_guard_petty_cash_reconciliation();
DROP TRIGGER IF EXISTS fin_petty_cash_transaction_guard ON fin_petty_cash_transactions;
DROP FUNCTION IF EXISTS fin_guard_petty_cash_transaction();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0021_merge_20261224_1155"),
        ("iam", "0009_finance_petty_cash_workflow_permissions"),
    ]

    operations = [
        migrations.CreateModel(
            name="FinancePettyCashTransaction",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("transaction_number", models.CharField(max_length=80)),
                ("transaction_type", models.CharField(choices=[("funding", "Fund issue"), ("expense", "Petty cash expense"), ("replenishment", "Replenishment"), ("return", "Cash return")], max_length=20)),
                ("transaction_date", models.DateField()),
                ("amount", models.DecimalField(decimal_places=2, max_digits=18)),
                ("payee_or_source", models.CharField(max_length=200)),
                ("purpose", models.CharField(max_length=500)),
                ("reference_number", models.CharField(blank=True, default="", max_length=120)),
                ("status", models.CharField(choices=[("draft", "Draft"), ("submitted", "Submitted"), ("approved", "Approved"), ("rejected", "Rejected"), ("posted", "Posted")], default="draft", max_length=16)),
                ("submitted_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("submitted_at", models.DateTimeField(blank=True, null=True)),
                ("approved_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("rejected_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("rejected_at", models.DateTimeField(blank=True, null=True)),
                ("rejection_reason", models.CharField(blank=True, default="", max_length=500)),
                ("posted_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("posted_at", models.DateTimeField(blank=True, null=True)),
                ("credit_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="petty_cash_credit_transactions", to="finance.financeaccount")),
                ("debit_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="petty_cash_debit_transactions", to="finance.financeaccount")),
                ("fund", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="transactions", to="finance.financepettycashfund")),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="petty_cash_transactions", to="administration.hospitalprofile")),
                ("journal_entry", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="petty_cash_transaction", to="finance.journalentry")),
            ],
            options={"db_table": "fin_petty_cash_transactions", "ordering": ["-transaction_date", "-created_at"]},
        ),
        migrations.AddConstraint(model_name="financepettycashtransaction", constraint=models.UniqueConstraint(fields=("hospital", "transaction_number"), name="uq_fin_petty_tx_hospital_number")),
        migrations.AddConstraint(model_name="financepettycashtransaction", constraint=models.CheckConstraint(condition=models.Q(("amount__gt", 0)), name="ck_fin_petty_tx_amount")),
        migrations.AddConstraint(model_name="financepettycashtransaction", constraint=models.CheckConstraint(condition=models.Q(("status__in", ["draft", "submitted", "approved", "rejected", "posted"])), name="ck_fin_petty_tx_status")),
        migrations.AddConstraint(model_name="financepettycashtransaction", constraint=models.CheckConstraint(condition=models.Q(models.Q(("debit_account", models.F("credit_account"))), _negated=True), name="ck_fin_petty_tx_accounts_distinct")),
        migrations.AddIndex(model_name="financepettycashtransaction", index=models.Index(fields=["hospital", "fund", "transaction_date"], name="idx_fin_petty_tx_date")),
        migrations.AddIndex(model_name="financepettycashtransaction", index=models.Index(fields=["hospital", "status", "transaction_date"], name="idx_fin_petty_tx_status")),
        migrations.CreateModel(
            name="FinancePettyCashReconciliation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("count_date", models.DateField()),
                ("expected_amount", models.DecimalField(decimal_places=2, max_digits=18)),
                ("counted_amount", models.DecimalField(decimal_places=2, max_digits=18)),
                ("variance_amount", models.DecimalField(decimal_places=2, max_digits=18)),
                ("notes", models.CharField(blank=True, default="", max_length=1000)),
                ("status", models.CharField(choices=[("submitted", "Submitted"), ("approved", "Approved"), ("rejected", "Rejected")], default="submitted", max_length=16)),
                ("submitted_by_id", models.UUIDField(db_index=True)),
                ("submitted_at", models.DateTimeField()),
                ("reviewed_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("rejection_reason", models.CharField(blank=True, default="", max_length=500)),
                ("fund", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="reconciliations", to="finance.financepettycashfund")),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="petty_cash_reconciliations", to="administration.hospitalprofile")),
            ],
            options={"db_table": "fin_petty_cash_reconciliations", "ordering": ["-count_date", "-created_at"]},
        ),
        migrations.AddConstraint(model_name="financepettycashreconciliation", constraint=models.CheckConstraint(condition=models.Q(("expected_amount__gte", 0)), name="ck_fin_petty_rec_expected")),
        migrations.AddConstraint(model_name="financepettycashreconciliation", constraint=models.CheckConstraint(condition=models.Q(("counted_amount__gte", 0)), name="ck_fin_petty_rec_counted")),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
