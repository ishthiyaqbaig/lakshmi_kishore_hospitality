import uuid

import django.db.models.deletion
from django.db import migrations, models

FORWARD_SQL = """
DROP TRIGGER IF EXISTS fin_journal_line_immutable ON fin_journal_lines;
DROP TRIGGER IF EXISTS fin_journal_entry_immutable ON fin_journal_entries;

CREATE OR REPLACE FUNCTION fin_prevent_posted_entry_mutation() RETURNS trigger AS $$
DECLARE
    entry_count bigint;
    line_debit numeric;
    line_credit numeric;
    lines_valid boolean;
    period_fiscal_year uuid;
    fiscal_year_status varchar(12);
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'draft' THEN
            RAISE EXCEPTION 'Finance journal entries must be created as drafts';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.status = 'posted' THEN
        RAISE EXCEPTION 'Posted finance journal entries are immutable';
    END IF;
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' THEN
            RAISE EXCEPTION 'Submitted finance journal entries cannot be hard-deleted';
        END IF;
        RETURN OLD;
    END IF;
    IF (OLD.status = 'draft' AND NEW.status NOT IN ('draft', 'submitted', 'posted'))
       OR (OLD.status = 'submitted' AND NEW.status NOT IN ('submitted', 'approved', 'rejected'))
       OR (OLD.status = 'approved' AND NEW.status NOT IN ('approved', 'posted'))
       OR (OLD.status = 'rejected' AND NEW.status <> 'rejected') THEN
        RAISE EXCEPTION 'Invalid finance journal state transition';
    END IF;
    IF NEW.status = 'submitted' AND OLD.status = 'draft'
       AND (NEW.submitted_by_id IS NULL OR NEW.submitted_at IS NULL) THEN
        RAISE EXCEPTION 'Submitted Finance journals require submitter identity and timestamp';
    END IF;
    IF NEW.status = 'approved' AND OLD.status = 'submitted'
       AND (NEW.approved_by_id IS NULL OR NEW.approved_at IS NULL
            OR NEW.approved_by_id = NEW.created_by_id
            OR NEW.approved_by_id = NEW.submitted_by_id) THEN
        RAISE EXCEPTION 'Finance journal approval requires a separate checker identity and timestamp';
    END IF;
    IF NEW.status = 'rejected' AND OLD.status = 'submitted'
       AND (NEW.rejected_by_id IS NULL OR NEW.rejected_at IS NULL
            OR btrim(NEW.rejection_reason) = ''
            OR NEW.rejected_by_id = NEW.created_by_id
            OR NEW.rejected_by_id = NEW.submitted_by_id) THEN
        RAISE EXCEPTION 'Finance journal rejection requires a separate reviewer, timestamp and reason';
    END IF;
    IF NEW.created_by_id IS DISTINCT FROM OLD.created_by_id THEN
        RAISE EXCEPTION 'Finance journal creator identity is immutable';
    END IF;
    IF OLD.status <> 'draft' AND (
        NEW.submitted_at IS DISTINCT FROM OLD.submitted_at OR
        NEW.submitted_by_id IS DISTINCT FROM OLD.submitted_by_id
    ) THEN
        RAISE EXCEPTION 'Finance journal submission metadata is immutable';
    END IF;
    IF (NEW.approved_at IS DISTINCT FROM OLD.approved_at OR NEW.approved_by_id IS DISTINCT FROM OLD.approved_by_id)
       AND NOT (OLD.status = 'submitted' AND NEW.status = 'approved') THEN
        RAISE EXCEPTION 'Finance journal approval metadata can only be set during approval';
    END IF;
    IF (NEW.rejected_at IS DISTINCT FROM OLD.rejected_at OR NEW.rejected_by_id IS DISTINCT FROM OLD.rejected_by_id
        OR NEW.rejection_reason IS DISTINCT FROM OLD.rejection_reason)
       AND NOT (OLD.status = 'submitted' AND NEW.status = 'rejected') THEN
        RAISE EXCEPTION 'Finance journal rejection metadata can only be set during rejection';
    END IF;
    IF (NEW.posted_at IS DISTINCT FROM OLD.posted_at OR NEW.posted_by_id IS DISTINCT FROM OLD.posted_by_id)
       AND NEW.status <> 'posted' THEN
        RAISE EXCEPTION 'Finance journal posting metadata can only be set during posting';
    END IF;
    IF (NEW.total_debit IS DISTINCT FROM OLD.total_debit OR NEW.total_credit IS DISTINCT FROM OLD.total_credit)
       AND OLD.status <> 'draft' AND NEW.status <> 'posted' THEN
        RAISE EXCEPTION 'Finance journal totals cannot change after submission except during posting';
    END IF;
    IF NEW.status = 'posted' AND OLD.status <> 'posted' THEN
        IF OLD.status <> 'approved'
           AND NOT (
               OLD.status = 'draft'
               AND NEW.source_system IN (
                   'FR-PRL', 'FR-INS', 'FR-GOV',
                   'FR-FIN-VOUCHER', 'FR-FIN-SUBLEDGER'
               )
               AND current_setting('nextcare.finance.system_posting', true) IS NOT DISTINCT FROM NEW.id::text
           ) THEN
            RAISE EXCEPTION 'Manual finance journals must be approved before posting';
        END IF;
        SELECT fiscal_year_id INTO period_fiscal_year
          FROM fin_periods
         WHERE id = NEW.period_id AND hospital_id = NEW.hospital_id
           AND status = 'open' AND starts_on <= NEW.entry_date AND ends_on >= NEW.entry_date
         FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Finance journal posting requires an open period containing its date';
        END IF;
        IF period_fiscal_year IS NOT NULL THEN
            SELECT status INTO fiscal_year_status
              FROM fin_fiscal_years
             WHERE id = period_fiscal_year AND hospital_id = NEW.hospital_id
             FOR UPDATE;
            IF fiscal_year_status IS DISTINCT FROM 'open' THEN
                RAISE EXCEPTION 'Finance journal posting requires an open fiscal year';
            END IF;
        END IF;
        SELECT COUNT(*), COALESCE(SUM(line.debit), 0), COALESCE(SUM(line.credit), 0),
               COALESCE(BOOL_AND(account.hospital_id = NEW.hospital_id AND account.is_active AND account.is_postable), FALSE)
          INTO entry_count, line_debit, line_credit, lines_valid
          FROM fin_journal_lines line
          JOIN fin_accounts account ON account.id = line.account_id
         WHERE line.entry_id = NEW.id;
        IF entry_count < 2 OR line_debit <= 0 OR line_debit <> line_credit
           OR NEW.total_debit IS DISTINCT FROM line_debit
           OR NEW.total_credit IS DISTINCT FROM line_credit
           OR NOT lines_valid THEN
            RAISE EXCEPTION 'Finance journals must post with balanced totals and active same-hospital accounts';
        END IF;
        IF NEW.posted_at IS NULL THEN
            RAISE EXCEPTION 'Posted Finance journals require a posting timestamp';
        END IF;
    END IF;
    IF OLD.status <> 'draft' AND (
        NEW.hospital_id IS DISTINCT FROM OLD.hospital_id OR
        NEW.entry_number IS DISTINCT FROM OLD.entry_number OR
        NEW.period_id IS DISTINCT FROM OLD.period_id OR
        NEW.entry_date IS DISTINCT FROM OLD.entry_date OR
        NEW.description IS DISTINCT FROM OLD.description OR
        NEW.source_system IS DISTINCT FROM OLD.source_system OR
        NEW.source_reference IS DISTINCT FROM OLD.source_reference OR
        NEW.reversal_of_id IS DISTINCT FROM OLD.reversal_of_id OR
        NEW.reversal_reason IS DISTINCT FROM OLD.reversal_reason
    ) THEN
        RAISE EXCEPTION 'Finance journal content is immutable after submission';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fin_journal_entry_immutable
BEFORE INSERT OR UPDATE OR DELETE ON fin_journal_entries
FOR EACH ROW EXECUTE FUNCTION fin_prevent_posted_entry_mutation();

CREATE OR REPLACE FUNCTION fin_prevent_posted_line_mutation() RETURNS trigger AS $$
DECLARE
    old_entry_status varchar(12);
    new_entry_status varchar(12);
BEGIN
    IF TG_OP = 'INSERT' THEN
        SELECT status INTO new_entry_status
          FROM fin_journal_entries WHERE id = NEW.entry_id FOR UPDATE;
        IF new_entry_status IS DISTINCT FROM 'draft' THEN
            RAISE EXCEPTION 'Journal lines can only be inserted into draft finance journals';
        END IF;
        RETURN NEW;
    END IF;

    IF TG_OP = 'UPDATE' THEN
        PERFORM id FROM fin_journal_entries
         WHERE id IN (OLD.entry_id, NEW.entry_id) ORDER BY id FOR UPDATE;
        SELECT status INTO old_entry_status
          FROM fin_journal_entries WHERE id = OLD.entry_id;
        SELECT status INTO new_entry_status
          FROM fin_journal_entries WHERE id = NEW.entry_id;
        IF old_entry_status IS DISTINCT FROM 'draft' OR new_entry_status IS DISTINCT FROM 'draft' THEN
            RAISE EXCEPTION 'Journal lines can only be changed in draft finance journals';
        END IF;
        RETURN NEW;
    END IF;

    SELECT status INTO old_entry_status
      FROM fin_journal_entries WHERE id = OLD.entry_id FOR UPDATE;
    IF old_entry_status IS DISTINCT FROM 'draft' THEN
        RAISE EXCEPTION 'Journal lines can only be deleted from draft finance journals';
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fin_journal_line_immutable
BEFORE INSERT OR UPDATE OR DELETE ON fin_journal_lines
FOR EACH ROW EXECUTE FUNCTION fin_prevent_posted_line_mutation();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS fin_journal_line_immutable ON fin_journal_lines;
DROP TRIGGER IF EXISTS fin_journal_entry_immutable ON fin_journal_entries;
DROP FUNCTION IF EXISTS fin_prevent_posted_line_mutation();
DROP FUNCTION IF EXISTS fin_prevent_posted_entry_mutation();

CREATE OR REPLACE FUNCTION fin_prevent_posted_entry_mutation() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'posted' THEN
        RAISE EXCEPTION 'Posted finance journal entries are immutable';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fin_journal_entry_immutable
BEFORE UPDATE OR DELETE ON fin_journal_entries
FOR EACH ROW EXECUTE FUNCTION fin_prevent_posted_entry_mutation();

CREATE OR REPLACE FUNCTION fin_prevent_posted_line_mutation() RETURNS trigger AS $$
DECLARE entry_status varchar(12);
BEGIN
    SELECT status INTO entry_status FROM fin_journal_entries WHERE id = OLD.entry_id;
    IF TG_OP = 'UPDATE' AND NEW.entry_id <> OLD.entry_id THEN
        SELECT status INTO entry_status FROM fin_journal_entries WHERE id = NEW.entry_id;
    END IF;
    IF entry_status = 'posted' THEN
        RAISE EXCEPTION 'Lines for posted finance journal entries are immutable';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fin_journal_line_immutable
BEFORE UPDATE OR DELETE ON fin_journal_lines
FOR EACH ROW EXECUTE FUNCTION fin_prevent_posted_line_mutation();
"""


def prevent_finance_lifecycle_data_loss(apps, schema_editor):
    FiscalYear = apps.get_model("finance", "FiscalYear")
    JournalEntry = apps.get_model("finance", "JournalEntry")
    workflow_metadata_exists = JournalEntry.objects.exclude(
        submitted_at__isnull=True,
        submitted_by_id__isnull=True,
        approved_at__isnull=True,
        approved_by_id__isnull=True,
        rejected_at__isnull=True,
        rejected_by_id__isnull=True,
        rejection_reason="",
        reversal_of__isnull=True,
        reversal_reason="",
    ).exists()
    if FiscalYear.objects.exists() or workflow_metadata_exists or JournalEntry.objects.filter(
        status__in=["submitted", "approved", "rejected"]
    ).exists():
        raise RuntimeError("Cannot reverse FIN lifecycle migration while fiscal years or workflow/reversal records exist.")


class Migration(migrations.Migration):
    dependencies = [("finance", "0003_financepostingmapping")]

    operations = [
        migrations.CreateModel(
            name="FiscalYear",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("name", models.CharField(max_length=120)),
                ("starts_on", models.DateField()),
                ("ends_on", models.DateField()),
                ("status", models.CharField(choices=[("open", "Open"), ("closed", "Closed")], default="open", max_length=12)),
                ("closed_at", models.DateTimeField(blank=True, null=True)),
                ("closed_by_id", models.UUIDField(blank=True, null=True)),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="fiscal_years", to="administration.hospitalprofile")),
            ],
            options={"db_table": "fin_fiscal_years", "ordering": ["-starts_on"]},
        ),
        migrations.AddConstraint(
            model_name="fiscalyear",
            constraint=models.UniqueConstraint(fields=("hospital", "name"), name="uq_fin_fiscal_year_hospital_name"),
        ),
        migrations.AddConstraint(
            model_name="fiscalyear",
            constraint=models.CheckConstraint(condition=models.Q(("ends_on__gte", models.F("starts_on"))), name="ck_fin_fiscal_year_dates"),
        ),
        migrations.AddField(
            model_name="financialperiod",
            name="fiscal_year",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="periods", to="finance.fiscalyear"),
        ),
        migrations.AddField(model_name="journalentry", name="submitted_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="journalentry", name="submitted_by_id", field=models.UUIDField(blank=True, null=True)),
        migrations.AddField(model_name="journalentry", name="approved_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="journalentry", name="approved_by_id", field=models.UUIDField(blank=True, null=True)),
        migrations.AddField(model_name="journalentry", name="rejected_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="journalentry", name="rejected_by_id", field=models.UUIDField(blank=True, null=True)),
        migrations.AddField(model_name="journalentry", name="rejection_reason", field=models.CharField(blank=True, default="", max_length=500)),
        migrations.AddField(
            model_name="journalentry",
            name="reversal_of",
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="reversal_entry", to="finance.journalentry"),
        ),
        migrations.AddField(model_name="journalentry", name="reversal_reason", field=models.CharField(blank=True, default="", max_length=500)),
        migrations.AlterField(
            model_name="journalentry",
            name="status",
            field=models.CharField(choices=[("draft", "Draft"), ("submitted", "Submitted"), ("approved", "Approved"), ("rejected", "Rejected"), ("posted", "Posted")], default="draft", max_length=12),
        ),
        migrations.AddConstraint(
            model_name="journalentry",
            constraint=models.CheckConstraint(condition=models.Q(("status__in", ["draft", "submitted", "approved", "rejected", "posted"])), name="ck_fin_journal_status"),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
        migrations.RunPython(migrations.RunPython.noop, prevent_finance_lifecycle_data_loss),
    ]
