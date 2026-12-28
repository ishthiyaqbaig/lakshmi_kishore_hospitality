from django.db import migrations, models


FORWARD_SQL = """
CREATE OR REPLACE FUNCTION fin_validate_account_hierarchy() RETURNS trigger AS $$
DECLARE parent_hospital uuid;
DECLARE has_cycle boolean;
BEGIN
    PERFORM id FROM hospital_profiles WHERE id = NEW.hospital_id FOR UPDATE;
    IF NEW.parent_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT hospital_id INTO parent_hospital FROM fin_accounts WHERE id = NEW.parent_id;
    IF parent_hospital IS DISTINCT FROM NEW.hospital_id THEN
        RAISE EXCEPTION 'Finance account parent must belong to the same hospital';
    END IF;
    WITH RECURSIVE parent_chain(id, parent_id) AS (
        SELECT id, parent_id FROM fin_accounts WHERE id = NEW.parent_id
        UNION
        SELECT parent.id, parent.parent_id
          FROM fin_accounts parent JOIN parent_chain chain ON parent.id = chain.parent_id
    )
    SELECT EXISTS(SELECT 1 FROM parent_chain WHERE id = NEW.id) INTO has_cycle;
    IF has_cycle THEN
        RAISE EXCEPTION 'Finance account hierarchies cannot contain cycles';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_account_hierarchy
BEFORE INSERT OR UPDATE OF hospital_id, parent_id ON fin_accounts
FOR EACH ROW EXECUTE FUNCTION fin_validate_account_hierarchy();

CREATE OR REPLACE FUNCTION fin_prevent_used_account_reclassification() RETURNS trigger AS $$
BEGIN
    IF (NEW.code IS DISTINCT FROM OLD.code OR NEW.name IS DISTINCT FROM OLD.name OR
        NEW.account_type IS DISTINCT FROM OLD.account_type OR
        NEW.normal_balance IS DISTINCT FROM OLD.normal_balance)
       AND EXISTS (SELECT 1 FROM fin_journal_lines WHERE account_id = OLD.id) THEN
        RAISE EXCEPTION 'Finance accounts used by journal lines cannot be renamed or reclassified';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_account_identity_immutable
BEFORE UPDATE OF code, name, account_type, normal_balance ON fin_accounts
FOR EACH ROW EXECUTE FUNCTION fin_prevent_used_account_reclassification();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS fin_account_hierarchy ON fin_accounts;
DROP FUNCTION IF EXISTS fin_validate_account_hierarchy();
DROP TRIGGER IF EXISTS fin_account_identity_immutable ON fin_accounts;
DROP FUNCTION IF EXISTS fin_prevent_used_account_reclassification();
"""


def prevent_account_metadata_loss(apps, schema_editor):
    FinanceAccount = apps.get_model("finance", "FinanceAccount")
    if FinanceAccount.objects.exclude(classification="", description="", normal_balance="").exists():
        raise RuntimeError(
            "Cannot reverse Finance account metadata migration while account metadata is populated."
        )


class Migration(migrations.Migration):
    dependencies = [("finance", "0004_finance_lifecycle")]

    operations = [
        migrations.AddField(
            model_name="financeaccount",
            name="classification",
            field=models.CharField(blank=True, default="", max_length=100),
        ),
        migrations.AddField(
            model_name="financeaccount",
            name="description",
            field=models.CharField(blank=True, default="", max_length=500),
        ),
        migrations.AddField(
            model_name="financeaccount",
            name="normal_balance",
            field=models.CharField(
                blank=True,
                choices=[("debit", "Debit"), ("credit", "Credit")],
                default="",
                max_length=8,
            ),
        ),
        migrations.AddConstraint(
            model_name="financeaccount",
            constraint=models.CheckConstraint(
                condition=models.Q(normal_balance__in=["", "debit", "credit"]),
                name="ck_fin_account_normal_balance",
            ),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
        migrations.RunPython(migrations.RunPython.noop, prevent_account_metadata_loss),
    ]
