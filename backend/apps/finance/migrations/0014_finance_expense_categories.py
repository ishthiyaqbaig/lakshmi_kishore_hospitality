import uuid

import django.db.models.deletion
from django.db import migrations, models

CATEGORY_GUARD_SQL = r"""
CREATE OR REPLACE FUNCTION fin_guard_expense_category() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Finance expense categories cannot be deleted';
    END IF;
    IF TG_OP = 'UPDATE' AND (
        NEW.id IS DISTINCT FROM OLD.id
        OR NEW.hospital_id IS DISTINCT FROM OLD.hospital_id
        OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
        OR NEW.created_at IS DISTINCT FROM OLD.created_at
    ) THEN
        RAISE EXCEPTION 'Finance expense category identity and hospital are immutable';
    END IF;
    IF NEW.parent_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM fin_expense_categories p
        WHERE p.id = NEW.parent_id
          AND p.hospital_id = NEW.hospital_id
          AND p.parent_id IS NULL
    ) THEN
        RAISE EXCEPTION 'Finance expense category parent must be a same-hospital root category';
    END IF;
    IF NOT NEW.is_active AND NEW.parent_id IS NULL AND EXISTS (
        SELECT 1 FROM fin_expense_categories child
        WHERE child.parent_id = NEW.id AND child.is_active
    ) THEN
        RAISE EXCEPTION 'Active Finance expense subcategories must be deactivated first';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fin_expense_category_guard
BEFORE INSERT OR UPDATE OR DELETE ON fin_expense_categories
FOR EACH ROW EXECUTE FUNCTION fin_guard_expense_category();
"""

REVERSE_CATEGORY_GUARD_SQL = """
DROP TRIGGER IF EXISTS fin_expense_category_guard ON fin_expense_categories;
DROP FUNCTION IF EXISTS fin_guard_expense_category();
"""


class Migration(migrations.Migration):
    dependencies = [("finance", "0013_finance_expense_drafts")]

    operations = [
        migrations.CreateModel(
            name="FinanceExpenseCategory",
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
                (
                    "created_by_id",
                    models.UUIDField(blank=True, db_index=True, null=True),
                ),
                (
                    "updated_by_id",
                    models.UUIDField(blank=True, db_index=True, null=True),
                ),
                ("is_active", models.BooleanField(default=True)),
                ("name", models.CharField(max_length=120)),
                (
                    "hospital",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="finance_expense_categories",
                        to="administration.hospitalprofile",
                    ),
                ),
                (
                    "parent",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="subcategories",
                        to="finance.financeexpensecategory",
                    ),
                ),
            ],
            options={"db_table": "fin_expense_categories", "ordering": ["name", "id"]},
        ),
        migrations.AddConstraint(
            model_name="financeexpensecategory",
            constraint=models.UniqueConstraint(
                condition=models.Q(parent__isnull=True),
                fields=("hospital", "name"),
                name="uq_fin_exp_cat_root_name",
            ),
        ),
        migrations.AddConstraint(
            model_name="financeexpensecategory",
            constraint=models.UniqueConstraint(
                condition=models.Q(parent__isnull=False),
                fields=("hospital", "parent", "name"),
                name="uq_fin_exp_cat_child_name",
            ),
        ),
        migrations.AddConstraint(
            model_name="financeexpensecategory",
            constraint=models.CheckConstraint(
                condition=~models.Q(name=""), name="ck_fin_exp_cat_name_nonempty"
            ),
        ),
        migrations.AddIndex(
            model_name="financeexpensecategory",
            index=models.Index(
                fields=["hospital", "is_active", "name"], name="idx_fin_exp_cat_active"
            ),
        ),
        migrations.RunSQL(CATEGORY_GUARD_SQL, REVERSE_CATEGORY_GUARD_SQL),
    ]
