from django.db import migrations


def catalog(apps, schema_editor):
    permissions = apps.get_model("iam", "Permission").objects.using(
        schema_editor.connection.alias
    )
    for resource, action in [
        ("ap_payment_plan", "view"),
        ("ap_payment_plan", "update"),
        ("ap_document", "view"),
        ("ap_document", "create"),
    ]:
        permissions.get_or_create(
            module_code="FR-FIN",
            resource_code=resource,
            action=action,
            defaults={"description": f"Finance {resource} {action}"},
        )


class Migration(migrations.Migration):
    dependencies = [("finance", "0032_payable_support")]
    operations = [
        migrations.RunPython(catalog, migrations.RunPython.noop),
        migrations.RunSQL(
            """
        CREATE FUNCTION fin_guard_ap_support() RETURNS trigger AS $$
        BEGIN
            IF TG_OP='DELETE' OR TG_TABLE_NAME='fin_payment_plan_revisions' THEN
                RAISE EXCEPTION 'AP evidence and payment plans are append only';
            END IF;
            IF TG_OP='INSERT' THEN
                IF NEW.status <> 'quarantined' OR octet_length(NEW.content) <> NEW.file_size_bytes THEN
                    RAISE EXCEPTION 'Invalid initial AP evidence';
                END IF;
            ELSIF OLD.status <> 'quarantined' OR NEW.status NOT IN ('safe','rejected')
               OR current_setting('nextcare.finance.ap_scan', true) IS DISTINCT FROM OLD.id::text
               OR (to_jsonb(NEW) - 'status' - 'scanned_at') IS DISTINCT FROM
                  (to_jsonb(OLD) - 'status' - 'scanned_at') THEN
                RAISE EXCEPTION 'Invalid AP evidence change';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER fin_guard_ap_docs BEFORE INSERT OR UPDATE OR DELETE ON fin_payable_documents
            FOR EACH ROW EXECUTE FUNCTION fin_guard_ap_support();
        CREATE TRIGGER fin_guard_ap_plans BEFORE UPDATE OR DELETE ON fin_payment_plan_revisions
            FOR EACH ROW EXECUTE FUNCTION fin_guard_ap_support();
        """,
            """
        DROP TRIGGER fin_guard_ap_docs ON fin_payable_documents;
        DROP TRIGGER fin_guard_ap_plans ON fin_payment_plan_revisions;
        DROP FUNCTION fin_guard_ap_support();
        """,
        ),
    ]
