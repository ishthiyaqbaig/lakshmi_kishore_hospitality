import uuid

import django.db.models.deletion
from django.db import migrations, models


FORWARD_SQL = """
CREATE OR REPLACE FUNCTION fin_validate_cost_centre_scope() RETURNS trigger AS $$
DECLARE department_hospital uuid;
BEGIN
    IF NEW.department_id IS NOT NULL THEN
        SELECT hospital_id INTO department_hospital FROM departments WHERE id = NEW.department_id;
        IF department_hospital IS DISTINCT FROM NEW.hospital_id THEN
            RAISE EXCEPTION 'Finance cost centre department must belong to the same hospital';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_cost_centre_scope
BEFORE INSERT OR UPDATE OF hospital_id, department_id ON fin_cost_centres
FOR EACH ROW EXECUTE FUNCTION fin_validate_cost_centre_scope();

CREATE OR REPLACE FUNCTION fin_validate_journal_line_scope() RETURNS trigger AS $$
DECLARE entry_hospital uuid;
DECLARE account_hospital uuid;
DECLARE cost_centre_hospital uuid;
BEGIN
    SELECT hospital_id INTO entry_hospital FROM fin_journal_entries WHERE id = NEW.entry_id;
    SELECT hospital_id INTO account_hospital FROM fin_accounts WHERE id = NEW.account_id;
    IF entry_hospital IS NULL OR account_hospital IS DISTINCT FROM entry_hospital THEN
        RAISE EXCEPTION 'Journal line account and journal must belong to the same hospital';
    END IF;
    IF NEW.cost_centre_id IS NOT NULL THEN
        SELECT hospital_id INTO cost_centre_hospital FROM fin_cost_centres WHERE id = NEW.cost_centre_id;
        IF cost_centre_hospital IS DISTINCT FROM entry_hospital THEN
            RAISE EXCEPTION 'Journal line cost centre must belong to the same hospital';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_journal_line_scope
BEFORE INSERT OR UPDATE OF entry_id, account_id, cost_centre_id ON fin_journal_lines
FOR EACH ROW EXECUTE FUNCTION fin_validate_journal_line_scope();

CREATE OR REPLACE FUNCTION fin_prevent_used_cost_centre_rename() RETURNS trigger AS $$
BEGIN
    IF (NEW.code IS DISTINCT FROM OLD.code OR NEW.name IS DISTINCT FROM OLD.name)
       AND EXISTS (SELECT 1 FROM fin_journal_lines WHERE cost_centre_id = OLD.id) THEN
        RAISE EXCEPTION 'Finance cost centres used by journal lines cannot be renamed';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_cost_centre_identity_immutable
BEFORE UPDATE OF code, name ON fin_cost_centres
FOR EACH ROW EXECUTE FUNCTION fin_prevent_used_cost_centre_rename();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS fin_journal_line_scope ON fin_journal_lines;
DROP FUNCTION IF EXISTS fin_validate_journal_line_scope();
DROP TRIGGER IF EXISTS fin_cost_centre_scope ON fin_cost_centres;
DROP FUNCTION IF EXISTS fin_validate_cost_centre_scope();
DROP TRIGGER IF EXISTS fin_cost_centre_identity_immutable ON fin_cost_centres;
DROP FUNCTION IF EXISTS fin_prevent_used_cost_centre_rename();
"""


def prevent_cost_centre_data_loss(apps, schema_editor):
    FinanceCostCentre = apps.get_model("finance", "FinanceCostCentre")
    JournalLine = apps.get_model("finance", "JournalLine")
    if FinanceCostCentre.objects.exists() or JournalLine.objects.filter(cost_centre__isnull=False).exists():
        raise RuntimeError(
            "Cannot reverse Finance cost-centre migration while cost centres or journal attribution exist."
        )


class Migration(migrations.Migration):
    dependencies = [
        ("administration", "0001_initial"),
        ("finance", "0005_finance_account_metadata"),
    ]

    operations = [
        migrations.CreateModel(
            name="FinanceCostCentre",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("code", models.CharField(max_length=40)),
                ("name", models.CharField(max_length=160)),
                ("description", models.CharField(blank=True, default="", max_length=500)),
                ("department", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="finance_cost_centres", to="administration.department")),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="finance_cost_centres", to="administration.hospitalprofile")),
            ],
            options={"db_table": "fin_cost_centres", "ordering": ["code"]},
        ),
        migrations.AddConstraint(
            model_name="financecostcentre",
            constraint=models.UniqueConstraint(fields=("hospital", "code"), name="uq_fin_cost_centre_hospital_code"),
        ),
        migrations.AddField(
            model_name="journalline",
            name="cost_centre",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="journal_lines", to="finance.financecostcentre"),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
        migrations.RunPython(migrations.RunPython.noop, prevent_cost_centre_data_loss),
    ]
