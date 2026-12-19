import uuid
from decimal import Decimal

import django.db.models.deletion
from django.db import migrations, models


FORWARD_SQL = """
CREATE OR REPLACE FUNCTION fin_validate_bank_account_scope() RETURNS trigger AS $$
DECLARE account_hospital uuid;
BEGIN
    IF TG_OP = 'UPDATE' AND OLD.hospital_id IS DISTINCT FROM NEW.hospital_id
       AND (EXISTS (SELECT 1 FROM fin_bank_statement_lines WHERE bank_account_id = OLD.id)
            OR EXISTS (SELECT 1 FROM fin_bank_statement_imports WHERE bank_account_id = OLD.id)) THEN
        RAISE EXCEPTION 'Finance bank account hospital cannot change after import history exists';
    END IF;
    SELECT hospital_id INTO account_hospital FROM fin_accounts WHERE id = NEW.finance_account_id;
    IF account_hospital IS DISTINCT FROM NEW.hospital_id THEN
        RAISE EXCEPTION 'Finance bank account ledger account must belong to the same hospital';
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.finance_account_id IS DISTINCT FROM NEW.finance_account_id
       AND EXISTS (SELECT 1 FROM fin_bank_statement_lines WHERE bank_account_id = OLD.id) THEN
        RAISE EXCEPTION 'Finance bank account ledger mapping cannot change after statement history exists';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_bank_account_scope
BEFORE INSERT OR UPDATE OF hospital_id, finance_account_id ON fin_bank_accounts
FOR EACH ROW EXECUTE FUNCTION fin_validate_bank_account_scope();

CREATE OR REPLACE FUNCTION fin_validate_bank_import_scope() RETURNS trigger AS $$
DECLARE bank_hospital uuid;
BEGIN
    SELECT hospital_id INTO bank_hospital FROM fin_bank_accounts WHERE id = NEW.bank_account_id;
    IF bank_hospital IS DISTINCT FROM NEW.hospital_id THEN
        RAISE EXCEPTION 'Finance bank import and bank account must belong to the same hospital';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_bank_import_scope
BEFORE INSERT OR UPDATE OF hospital_id, bank_account_id ON fin_bank_statement_imports
FOR EACH ROW EXECUTE FUNCTION fin_validate_bank_import_scope();

CREATE OR REPLACE FUNCTION fin_validate_bank_statement_scope() RETURNS trigger AS $$
DECLARE bank_hospital uuid;
DECLARE batch_hospital uuid;
DECLARE batch_bank_account uuid;
DECLARE bank_gl_account uuid;
DECLARE journal_hospital uuid;
DECLARE journal_status varchar(12);
DECLARE journal_account uuid;
DECLARE journal_date date;
DECLARE journal_debit numeric;
DECLARE journal_credit numeric;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF OLD.status = 'reconciled' AND (
            NEW.bank_account_id IS DISTINCT FROM OLD.bank_account_id OR
            NEW.import_batch_id IS DISTINCT FROM OLD.import_batch_id OR
            NEW.transaction_date IS DISTINCT FROM OLD.transaction_date OR
            NEW.reference IS DISTINCT FROM OLD.reference OR
            NEW.description IS DISTINCT FROM OLD.description OR
            NEW.debit IS DISTINCT FROM OLD.debit OR
            NEW.credit IS DISTINCT FROM OLD.credit OR
            NEW.row_sha256 IS DISTINCT FROM OLD.row_sha256 OR
            NEW.matched_journal_line_id IS DISTINCT FROM OLD.matched_journal_line_id OR
            NEW.matched_at IS DISTINCT FROM OLD.matched_at OR
            NEW.matched_by_id IS DISTINCT FROM OLD.matched_by_id OR
            NEW.reconciled_at IS DISTINCT FROM OLD.reconciled_at OR
            NEW.reconciled_by_id IS DISTINCT FROM OLD.reconciled_by_id OR
            NEW.reconciliation_reason IS DISTINCT FROM OLD.reconciliation_reason OR
            NEW.is_active IS DISTINCT FROM OLD.is_active OR
            NEW.status <> 'reconciled'
        ) THEN
            RAISE EXCEPTION 'Reconciled Finance bank statement lines are immutable';
        END IF;
        IF (OLD.status = 'unmatched' AND NEW.status NOT IN ('unmatched', 'matched')) OR
           (OLD.status = 'matched' AND NEW.status NOT IN ('matched', 'reconciled')) OR
           (OLD.status = 'reconciled' AND NEW.status <> 'reconciled') THEN
            RAISE EXCEPTION 'Invalid Finance bank statement workflow transition';
        END IF;
    END IF;
    SELECT hospital_id, finance_account_id INTO bank_hospital, bank_gl_account
      FROM fin_bank_accounts WHERE id = NEW.bank_account_id;
    SELECT hospital_id, bank_account_id INTO batch_hospital, batch_bank_account
      FROM fin_bank_statement_imports WHERE id = NEW.import_batch_id;
    IF bank_hospital IS DISTINCT FROM NEW.hospital_id OR batch_hospital IS DISTINCT FROM NEW.hospital_id
       OR batch_bank_account IS DISTINCT FROM NEW.bank_account_id THEN
        RAISE EXCEPTION 'Finance bank statement, batch and bank account must belong to the same hospital';
    END IF;
    IF NEW.matched_journal_line_id IS NOT NULL THEN
        SELECT e.hospital_id, e.status, l.account_id, e.entry_date, l.debit, l.credit
          INTO journal_hospital, journal_status, journal_account, journal_date, journal_debit, journal_credit
          FROM fin_journal_lines l JOIN fin_journal_entries e ON e.id = l.entry_id
          WHERE l.id = NEW.matched_journal_line_id;
        IF journal_hospital IS DISTINCT FROM NEW.hospital_id OR journal_status IS DISTINCT FROM 'posted'
           OR journal_account IS DISTINCT FROM bank_gl_account OR journal_date IS DISTINCT FROM NEW.transaction_date
           OR (NEW.debit IS DISTINCT FROM journal_debit AND NEW.debit IS DISTINCT FROM journal_credit)
           OR (NEW.credit IS DISTINCT FROM journal_debit AND NEW.credit IS DISTINCT FROM journal_credit) THEN
            RAISE EXCEPTION 'Finance bank statement match must reference a posted line for its linked ledger account';
        END IF;
    END IF;
    IF NEW.status IN ('matched', 'reconciled') AND NEW.matched_journal_line_id IS NULL THEN
        RAISE EXCEPTION 'Matched Finance bank statement lines require a journal line';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_bank_statement_scope
BEFORE INSERT OR UPDATE ON fin_bank_statement_lines
FOR EACH ROW EXECUTE FUNCTION fin_validate_bank_statement_scope();

CREATE OR REPLACE FUNCTION fin_prevent_bank_history_delete() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Finance bank statement history cannot be deleted';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_bank_account_no_delete BEFORE DELETE ON fin_bank_accounts
FOR EACH ROW EXECUTE FUNCTION fin_prevent_bank_history_delete();
CREATE TRIGGER fin_bank_import_no_delete BEFORE DELETE ON fin_bank_statement_imports
FOR EACH ROW EXECUTE FUNCTION fin_prevent_bank_history_delete();
CREATE TRIGGER fin_bank_statement_line_no_delete BEFORE DELETE ON fin_bank_statement_lines
FOR EACH ROW EXECUTE FUNCTION fin_prevent_bank_history_delete();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS fin_bank_statement_scope ON fin_bank_statement_lines;
DROP FUNCTION IF EXISTS fin_validate_bank_statement_scope();
DROP TRIGGER IF EXISTS fin_bank_import_scope ON fin_bank_statement_imports;
DROP FUNCTION IF EXISTS fin_validate_bank_import_scope();
DROP TRIGGER IF EXISTS fin_bank_statement_line_no_delete ON fin_bank_statement_lines;
DROP TRIGGER IF EXISTS fin_bank_import_no_delete ON fin_bank_statement_imports;
DROP TRIGGER IF EXISTS fin_bank_account_no_delete ON fin_bank_accounts;
DROP FUNCTION IF EXISTS fin_prevent_bank_history_delete();
DROP TRIGGER IF EXISTS fin_bank_account_scope ON fin_bank_accounts;
DROP FUNCTION IF EXISTS fin_validate_bank_account_scope();
"""


def prevent_bank_history_data_loss(apps, schema_editor):
    FinanceBankAccount = apps.get_model("finance", "FinanceBankAccount")
    FinanceBankStatementImport = apps.get_model("finance", "FinanceBankStatementImport")
    FinanceBankStatementLine = apps.get_model("finance", "FinanceBankStatementLine")
    if any(model.objects.exists() for model in (FinanceBankAccount, FinanceBankStatementImport, FinanceBankStatementLine)):
        raise RuntimeError(
            "Cannot reverse Finance bank-statement migration while bank configuration or statement history exists."
        )


class Migration(migrations.Migration):
    dependencies = [("finance", "0007_strict_fiscal_year_range")]

    operations = [
        migrations.CreateModel(
            name="FinanceBankAccount",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("code", models.CharField(max_length=40)),
                ("name", models.CharField(max_length=160)),
                ("bank_name", models.CharField(blank=True, default="", max_length=160)),
                ("masked_reference", models.CharField(blank=True, default="", max_length=40)),
                ("finance_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="bank_account_links", to="finance.financeaccount")),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="finance_bank_accounts", to="administration.hospitalprofile")),
            ],
            options={"db_table": "fin_bank_accounts", "ordering": ["code"]},
        ),
        migrations.AddConstraint(
            model_name="financebankaccount",
            constraint=models.UniqueConstraint(fields=("hospital", "code"), name="uq_fin_bank_account_hospital_code"),
        ),
        migrations.CreateModel(
            name="FinanceBankStatementImport",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("original_filename", models.CharField(max_length=255)),
                ("file_sha256", models.CharField(max_length=64)),
                ("imported_at", models.DateTimeField(auto_now_add=True)),
                ("row_count", models.PositiveIntegerField(default=0)),
                ("imported_count", models.PositiveIntegerField(default=0)),
                ("duplicate_count", models.PositiveIntegerField(default=0)),
                ("bank_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="statement_imports", to="finance.financebankaccount")),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="finance_bank_statement_imports", to="administration.hospitalprofile")),
            ],
            options={"db_table": "fin_bank_statement_imports"},
        ),
        migrations.AddConstraint(
            model_name="financebankstatementimport",
            constraint=models.UniqueConstraint(fields=("bank_account", "file_sha256"), name="uq_fin_bank_import_file"),
        ),
        migrations.CreateModel(
            name="FinanceBankStatementLine",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("transaction_date", models.DateField()),
                ("reference", models.CharField(blank=True, default="", max_length=160)),
                ("description", models.CharField(max_length=500)),
                ("debit", models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=18)),
                ("credit", models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=18)),
                ("row_sha256", models.CharField(max_length=64)),
                ("status", models.CharField(choices=[("unmatched", "Unmatched"), ("matched", "Matched"), ("reconciled", "Reconciled")], default="unmatched", max_length=16)),
                ("matched_at", models.DateTimeField(blank=True, null=True)),
                ("matched_by_id", models.UUIDField(blank=True, null=True)),
                ("reconciled_at", models.DateTimeField(blank=True, null=True)),
                ("reconciled_by_id", models.UUIDField(blank=True, null=True)),
                ("reconciliation_reason", models.CharField(blank=True, default="", max_length=500)),
                ("bank_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="statement_lines", to="finance.financebankaccount")),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="finance_bank_statement_lines", to="administration.hospitalprofile")),
                ("import_batch", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="lines", to="finance.financebankstatementimport")),
                ("matched_journal_line", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="bank_statement_match", to="finance.journalline")),
            ],
            options={"db_table": "fin_bank_statement_lines", "ordering": ["transaction_date", "id"]},
        ),
        migrations.AddConstraint(
            model_name="financebankstatementline",
            constraint=models.UniqueConstraint(fields=("bank_account", "row_sha256"), name="uq_fin_bank_statement_row"),
        ),
        migrations.AddConstraint(
            model_name="financebankstatementline",
            constraint=models.CheckConstraint(condition=(models.Q(("credit", 0), ("debit__gt", 0)) | models.Q(("credit__gt", 0), ("debit", 0))), name="ck_fin_bank_statement_one_side"),
        ),
        migrations.AddConstraint(
            model_name="financebankstatementline",
            constraint=models.CheckConstraint(condition=(~models.Q(("status", "reconciled")) | models.Q(("matched_journal_line__isnull", False))), name="ck_fin_reconciled_line_has_match"),
        ),
        migrations.AddConstraint(
            model_name="financebankstatementline",
            constraint=models.CheckConstraint(condition=models.Q(status__in=["unmatched", "matched", "reconciled"]), name="ck_fin_bank_statement_status"),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
        migrations.RunPython(migrations.RunPython.noop, prevent_bank_history_data_loss),
    ]
