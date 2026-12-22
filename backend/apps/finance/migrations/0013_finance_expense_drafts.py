import uuid

import django.db.models.deletion
from django.db import migrations, models

FORWARD_SQL = r"""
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
        RAISE EXCEPTION 'Finance expense draft identity and hospital scope are immutable';
    END IF;
    IF NEW.status <> 'draft' OR NEW.currency_code <> 'INR' OR NOT NEW.is_active THEN
        RAISE EXCEPTION 'Finance expense drafts are draft-only INR records';
    END IF;
    IF NEW.cost_centre_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM fin_cost_centres c
        WHERE c.id = NEW.cost_centre_id
          AND c.hospital_id = NEW.hospital_id
          AND c.is_active
    ) THEN
        RAISE EXCEPTION 'Finance expense cost centre must be active in the same hospital';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fin_expense_draft_guard
BEFORE INSERT OR UPDATE OR DELETE ON fin_expense_drafts
FOR EACH ROW EXECUTE FUNCTION fin_protect_expense_draft();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS fin_expense_draft_guard ON fin_expense_drafts;
DROP FUNCTION IF EXISTS fin_protect_expense_draft();
"""


def prevent_expense_draft_history_loss(apps, schema_editor):
    ExpenseDraft = apps.get_model("finance", "FinanceExpenseDraft")
    if ExpenseDraft.objects.exists():
        raise RuntimeError(
            "Cannot reverse expense draft migration while expense history exists."
        )


class Migration(migrations.Migration):
    dependencies = [("finance", "0012_payment_contra_voucher_drafts")]

    operations = [
        migrations.CreateModel(
            name="FinanceExpenseDraft",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("expense_date", models.DateField()),
                ("payee_name", models.CharField(max_length=200)),
                ("description", models.CharField(max_length=500)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=18)),
                ("currency_code", models.CharField(default="INR", max_length=3)),
                ("reference_number", models.CharField(blank=True, default="", max_length=120)),
                (
                    "status",
                    models.CharField(
                        choices=[("draft", "Draft")],
                        default="draft",
                        max_length=12,
                    ),
                ),
                (
                    "cost_centre",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="expense_drafts",
                        to="finance.financecostcentre",
                    ),
                ),
                (
                    "hospital",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="finance_expense_drafts",
                        to="administration.hospitalprofile",
                    ),
                ),
            ],
            options={
                "db_table": "fin_expense_drafts",
                "ordering": ["-expense_date", "-created_at"],
            },
        ),
        migrations.AddConstraint(
            model_name="financeexpensedraft",
            constraint=models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="ck_fin_expense_draft_amount_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="financeexpensedraft",
            constraint=models.CheckConstraint(
                condition=models.Q(status="draft"),
                name="ck_fin_expense_draft_status_draft",
            ),
        ),
        migrations.AddConstraint(
            model_name="financeexpensedraft",
            constraint=models.CheckConstraint(
                condition=models.Q(currency_code="INR"),
                name="ck_fin_expense_draft_currency_inr",
            ),
        ),
        migrations.AddIndex(
            model_name="financeexpensedraft",
            index=models.Index(
                fields=["hospital", "expense_date"],
                name="idx_fin_exp_hosp_date",
            ),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
        migrations.RunPython(
            migrations.RunPython.noop,
            prevent_expense_draft_history_loss,
        ),
    ]
