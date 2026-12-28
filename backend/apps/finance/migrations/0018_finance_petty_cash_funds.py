from django.db import migrations, models
import django.db.models.deletion
import uuid

FUND_GUARD_SQL = r"""
CREATE OR REPLACE FUNCTION fin_guard_petty_cash_fund() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Petty cash fund history cannot be deleted';
    END IF;
    IF TG_OP = 'UPDATE' AND (
        NEW.id IS DISTINCT FROM OLD.id
        OR NEW.hospital_id IS DISTINCT FROM OLD.hospital_id
        OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
        OR NEW.created_at IS DISTINCT FROM OLD.created_at
    ) THEN
        RAISE EXCEPTION 'Petty cash fund identity and hospital scope are immutable';
    END IF;
    IF NEW.code = '' OR NEW.code <> upper(btrim(NEW.code)) OR btrim(NEW.name) = '' THEN
        RAISE EXCEPTION 'Petty cash fund code and name must be nonempty; code must be uppercase';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fin_petty_cash_fund_guard
BEFORE INSERT OR UPDATE OR DELETE ON fin_petty_cash_funds
FOR EACH ROW EXECUTE FUNCTION fin_guard_petty_cash_fund();
"""

REVERSE_FUND_GUARD_SQL = """
DROP TRIGGER IF EXISTS fin_petty_cash_fund_guard ON fin_petty_cash_funds;
DROP FUNCTION IF EXISTS fin_guard_petty_cash_fund();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("administration", "0001_initial"),
        ("finance", "0017_finance_expense_types"),
    ]
    operations = [
        migrations.CreateModel(
            name="FinancePettyCashFund",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("code", models.CharField(max_length=40)),
                ("name", models.CharField(max_length=120)),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="finance_petty_cash_funds", to="administration.hospitalprofile")),
            ],
            options={"db_table": "fin_petty_cash_funds", "ordering": ["code", "id"]},
        ),
        migrations.AddConstraint(model_name="financepettycashfund", constraint=models.UniqueConstraint(fields=("hospital", "code"), name="uq_fin_petty_fund_code")),
        migrations.AddConstraint(model_name="financepettycashfund", constraint=models.CheckConstraint(condition=~models.Q(code=""), name="ck_fin_petty_fund_code")),
        migrations.AddConstraint(model_name="financepettycashfund", constraint=models.CheckConstraint(condition=~models.Q(name=""), name="ck_fin_petty_fund_name")),
        migrations.AddIndex(model_name="financepettycashfund", index=models.Index(fields=["hospital", "is_active", "code"], name="idx_fin_petty_fund_active")),
        migrations.RunSQL(FUND_GUARD_SQL, REVERSE_FUND_GUARD_SQL),
    ]
