from django.db import migrations


def permissions(apps, schema_editor):
    catalog = apps.get_model("iam", "Permission").objects.using(
        schema_editor.connection.alias
    )
    for resource, action in [
        ("policy_review", "approve"),
        ("policy_legal", "approve"),
        ("policy_owner", "approve"),
        ("policy_activation", "release"),
        ("tax_register", "create"),
        ("tax_register", "view"),
    ]:
        catalog.get_or_create(
            module_code="FR-FIN",
            resource_code=resource,
            action=action,
            defaults={"description": f"Finance {resource} {action}"},
        )


TABLES = (
    "financepolicyproposal",
    "financepolicyevent",
    "financetaxsnapshot",
    "financetaxexception",
)
SQL = """
CREATE FUNCTION fin_protect_policy_history() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Policy and tax evidence is immutable';
END;
$$ LANGUAGE plpgsql;
""" + "".join(
    f"CREATE TRIGGER fin_immutable BEFORE UPDATE OR DELETE ON finance_{table} "
    "FOR EACH ROW EXECUTE FUNCTION fin_protect_policy_history();"
    for table in TABLES
)
REVERSE = (
    "".join(f"DROP TRIGGER fin_immutable ON finance_{table};" for table in TABLES)
    + "DROP FUNCTION fin_protect_policy_history();"
)


class Migration(migrations.Migration):
    dependencies = [("finance", "0035_policy_and_tax")]
    operations = [
        migrations.RunPython(permissions, migrations.RunPython.noop),
        migrations.RunSQL(SQL, REVERSE),
    ]
