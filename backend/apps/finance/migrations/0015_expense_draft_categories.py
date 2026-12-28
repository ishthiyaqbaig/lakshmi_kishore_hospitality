import django.db.models.deletion
from django.db import migrations, models

FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION fin_validate_expense_draft_categories() RETURNS trigger AS $$
BEGIN
    IF (NEW.category_id IS NULL) <> (NEW.subcategory_id IS NULL) THEN
        RAISE EXCEPTION 'Finance expense category and subcategory must be assigned together';
    END IF;
    IF NEW.category_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM fin_expense_categories parent
        JOIN fin_expense_categories child ON child.id = NEW.subcategory_id
        WHERE parent.id = NEW.category_id
          AND parent.hospital_id = NEW.hospital_id
          AND parent.parent_id IS NULL
          AND child.hospital_id = NEW.hospital_id
          AND child.parent_id = parent.id
    ) THEN
        RAISE EXCEPTION 'Finance expense category and subcategory must be a same-hospital parent-child pair';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fin_expense_category_pair_guard
BEFORE INSERT OR UPDATE ON fin_expense_drafts
FOR EACH ROW EXECUTE FUNCTION fin_validate_expense_draft_categories();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS fin_expense_category_pair_guard ON fin_expense_drafts;
DROP FUNCTION IF EXISTS fin_validate_expense_draft_categories();
"""


class Migration(migrations.Migration):
    dependencies = [("finance", "0014_finance_expense_categories")]

    operations = [
        migrations.AddField(
            model_name="financeexpensedraft",
            name="category",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="expense_drafts",
                to="finance.financeexpensecategory",
            ),
        ),
        migrations.AddField(
            model_name="financeexpensedraft",
            name="subcategory",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="subcategory_expense_drafts",
                to="finance.financeexpensecategory",
            ),
        ),
        migrations.AddConstraint(
            model_name="financeexpensedraft",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(category__isnull=True, subcategory__isnull=True)
                    | models.Q(category__isnull=False, subcategory__isnull=False)
                ),
                name="ck_fin_exp_draft_category_pair",
            ),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
