from django.db import migrations, models


def verify_scope(apps, schema_editor):
    # The parallel 0022 already installed the FK. Never duplicate or drop it.
    table = "fin_petty_cash_custodian_assignments"
    with schema_editor.connection.cursor() as cursor:
        introspection = schema_editor.connection.introspection
        columns = introspection.get_table_description(cursor, table)
        constraints = introspection.get_constraints(cursor, table)
        if not any(c.name == "hospital_id" and not c.null_ok for c in columns) or not any(
            c["columns"] == ["hospital_id"] and c["foreign_key"] == ("hospital_profiles", "id")
            for c in constraints.values()
        ):
            raise RuntimeError("Missing required custodian hospital scope from Finance 0022.")


class Migration(migrations.Migration):
    dependencies = [("finance", "0026_normalize_petty_cash_account_constraint")]
    operations = [
        migrations.RunPython(verify_scope, migrations.RunPython.noop),
        migrations.SeparateDatabaseAndState(state_operations=[
            migrations.AddField(
                model_name="financepettycashcustodianassignment",
                name="hospital",
                field=models.ForeignKey(
                    to="administration.hospitalprofile",
                    on_delete=models.PROTECT,
                    related_name="finance_petty_cash_custodian_assignments",
                ),
            ),
        ]),
    ]
