from django.db import migrations, models
from django.db.models import Q


def ensure_workspace_grant_access_class(apps, schema_editor):
    """Match the model state to databases that already have the IAM field.

    The shared Neon project received this field from another integration branch.
    Keep fresh databases working while making this migration harmless there.
    """
    table = "iam_workspace_grants"
    column = "access_class"
    quote = schema_editor.quote_name
    with schema_editor.connection.cursor() as cursor:
        columns = {
            item.name
            for item in schema_editor.connection.introspection.get_table_description(
                cursor, table
            )
        }
        if column not in columns:
            cursor.execute(
                f"ALTER TABLE {quote(table)} ADD COLUMN {quote(column)} "
                "varchar(16) NOT NULL DEFAULT 'clinical'"
            )
        if schema_editor.connection.vendor == "postgresql":
            cursor.execute(
                "SELECT 1 FROM pg_constraint "
                "WHERE conrelid = %s::regclass AND conname = %s",
                [table, "ck_iam_grant_access_class"],
            )
            if cursor.fetchone() is None:
                cursor.execute(
                    f"ALTER TABLE {quote(table)} "
                    f"ADD CONSTRAINT {quote('ck_iam_grant_access_class')} "
                    f"CHECK ({quote(column)} IN ('clinical', 'restricted'))"
                )


class Migration(migrations.Migration):
    dependencies = [("iam", "0011_finance_petty_cash_and_adjustment_permissions")]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunPython(
                    ensure_workspace_grant_access_class,
                    migrations.RunPython.noop,
                )
            ],
            state_operations=[
                migrations.AddField(
                    model_name="workspacegrant",
                    name="access_class",
                    field=models.CharField(default="clinical", max_length=16),
                ),
                migrations.AddConstraint(
                    model_name="workspacegrant",
                    constraint=models.CheckConstraint(
                        condition=Q(access_class__in=["clinical", "restricted"]),
                        name="ck_iam_grant_access_class",
                    ),
                ),
            ],
        )
    ]
