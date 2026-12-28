from django.db import migrations, models


FORWARD_SQL = """
CREATE OR REPLACE FUNCTION fin_prevent_bank_direction_change_after_match() RETURNS trigger AS $$
BEGIN
    IF OLD.statement_debit_journal_side IS DISTINCT FROM NEW.statement_debit_journal_side
       AND EXISTS (
            SELECT 1 FROM fin_bank_statement_lines
             WHERE bank_account_id = OLD.id AND status IN ('matched', 'reconciled')
       ) THEN
        RAISE EXCEPTION 'Finance bank statement direction cannot change after matching history exists';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_bank_direction_immutable
BEFORE UPDATE OF statement_debit_journal_side ON fin_bank_accounts
FOR EACH ROW EXECUTE FUNCTION fin_prevent_bank_direction_change_after_match();

CREATE OR REPLACE FUNCTION fin_validate_bank_statement_direction() RETURNS trigger AS $$
DECLARE mapped_debit_side varchar(8);
DECLARE expected_journal_side varchar(8);
DECLARE journal_date date;
DECLARE journal_debit numeric;
DECLARE journal_credit numeric;
DECLARE statement_amount numeric;
BEGIN
    IF NEW.status = 'unmatched' AND NEW.matched_journal_line_id IS NOT NULL THEN
        RAISE EXCEPTION 'Unmatched Finance statement lines cannot reference a journal line';
    END IF;
    IF NEW.matched_journal_line_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT statement_debit_journal_side INTO mapped_debit_side
      FROM fin_bank_accounts WHERE id = NEW.bank_account_id FOR UPDATE;
    IF mapped_debit_side NOT IN ('debit', 'credit') THEN
        RAISE EXCEPTION 'Approved Finance bank statement direction mapping is required before matching';
    END IF;
    SELECT e.entry_date, l.debit, l.credit
      INTO journal_date, journal_debit, journal_credit
      FROM fin_journal_lines l JOIN fin_journal_entries e ON e.id = l.entry_id
      WHERE l.id = NEW.matched_journal_line_id;
    IF NEW.transaction_date IS DISTINCT FROM journal_date THEN
        RAISE EXCEPTION 'Finance bank statement match date must match the posted journal date';
    END IF;
    IF NEW.debit > 0 THEN
        expected_journal_side := mapped_debit_side;
        statement_amount := NEW.debit;
    ELSE
        expected_journal_side := CASE mapped_debit_side WHEN 'debit' THEN 'credit' ELSE 'debit' END;
        statement_amount := NEW.credit;
    END IF;
    IF expected_journal_side = 'debit' AND statement_amount IS DISTINCT FROM journal_debit THEN
        RAISE EXCEPTION 'Finance bank statement debit/credit direction does not match the configured journal debit side';
    END IF;
    IF expected_journal_side = 'credit' AND statement_amount IS DISTINCT FROM journal_credit THEN
        RAISE EXCEPTION 'Finance bank statement debit/credit direction does not match the configured journal credit side';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_bank_statement_direction
BEFORE INSERT OR UPDATE OF bank_account_id, debit, credit, transaction_date, status, matched_journal_line_id
ON fin_bank_statement_lines
FOR EACH ROW EXECUTE FUNCTION fin_validate_bank_statement_direction();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS fin_bank_statement_direction ON fin_bank_statement_lines;
DROP FUNCTION IF EXISTS fin_validate_bank_statement_direction();
DROP TRIGGER IF EXISTS fin_bank_direction_immutable ON fin_bank_accounts;
DROP FUNCTION IF EXISTS fin_prevent_bank_direction_change_after_match();
"""


def prevent_direction_mapping_data_loss(apps, schema_editor):
    FinanceBankAccount = apps.get_model("finance", "FinanceBankAccount")
    FinanceBankStatementImport = apps.get_model("finance", "FinanceBankStatementImport")
    if (
        FinanceBankAccount.objects.exclude(statement_debit_journal_side="").exists()
        or FinanceBankStatementImport.objects.exists()
    ):
        raise RuntimeError(
            "Cannot reverse Finance bank direction migration while mappings or statement imports exist."
        )


class Migration(migrations.Migration):
    dependencies = [("finance", "0008_bank_statement_import")]

    operations = [
        migrations.AddField(
            model_name="financebankaccount",
            name="statement_debit_journal_side",
            field=models.CharField(
                blank=True,
                choices=[("debit", "Journal debit"), ("credit", "Journal credit")],
                default="",
                max_length=8,
            ),
        ),
        migrations.AddConstraint(
            model_name="financebankaccount",
            constraint=models.CheckConstraint(
                condition=models.Q(statement_debit_journal_side__in=["", "debit", "credit"]),
                name="ck_fin_bank_debit_direction",
            ),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
        migrations.RunPython(migrations.RunPython.noop, prevent_direction_mapping_data_loss),
    ]
