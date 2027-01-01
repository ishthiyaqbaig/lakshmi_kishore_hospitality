from django.db import migrations


def permissions(apps, schema_editor):
    catalog = apps.get_model("iam", "Permission").objects.using(schema_editor.connection.alias)
    for resource, action in [
        ("period_reopen", "approve"), ("period_reopen", "reject"),
        ("finance_policy", "view"), ("finance_policy", "configure"),
        ("expense_authority", "release"),
    ]:
        catalog.get_or_create(module_code="FR-FIN", resource_code=resource, action=action,
                              defaults={"description": f"Finance {resource} {action}"})


OLD = """CREATE OR REPLACE FUNCTION fin_guard_expense_authority_scope() RETURNS trigger AS $$
DECLARE request_token text;
DECLARE request_action text;
BEGIN
    IF NEW.department_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM departments d
        WHERE d.id = NEW.department_id AND d.hospital_id = NEW.hospital_id
    ) THEN
        RAISE EXCEPTION 'Expense authority department must belong to the same hospital';
    END IF;
    IF TG_OP = 'UPDATE' AND (
        NEW.maximum_amount IS DISTINCT FROM OLD.maximum_amount
        OR NEW.is_active IS DISTINCT FROM OLD.is_active
    ) THEN
        request_token := current_setting('nextcare.finance.expense_authority_request', true);
        IF request_token IS NULL OR request_token = '' OR NOT EXISTS (
            SELECT 1 FROM fin_expense_authority_requests r
            WHERE r.id::text = request_token
              AND r.hospital_id = NEW.hospital_id
              AND r.approver_id = NEW.approver_id
              AND r.stage = NEW.stage
              AND r.department_id IS NOT DISTINCT FROM NEW.department_id
              AND r.maximum_amount = NEW.maximum_amount
              AND r.status = 'pending'
              AND r.action IN ('nominate', 'change_limit', 'revoke', 'reactivate')
              AND (r.authority_id IS NULL OR r.authority_id = OLD.id)
        ) THEN
            RAISE EXCEPTION 'Expense authority changes require an approved authority request';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;"""
NEW = OLD.replace("r.status = 'pending'", """r.status = 'approved'
              AND r.authority_id = OLD.id
              AND NOT EXISTS (SELECT 1 FROM finance_financeauthorityapplication a WHERE a.request_id = r.id)
              AND EXISTS (SELECT 1 FROM fin_expense_authority_reviews v
                          WHERE v.request_id = r.id AND v.decision = 'approved'
                          AND v.reviewer_id NOT IN (r.requested_by_id, r.approver_id))
              AND ((r.action = 'revoke' AND NOT NEW.is_active)
                OR (r.action = 'reactivate' AND NEW.is_active)
                OR (r.action = 'change_limit' AND OLD.is_active = NEW.is_active))""").replace(
    "IF TG_OP = 'UPDATE' AND (",
    """IF TG_OP = 'UPDATE' AND (OLD.hospital_id, OLD.department_id, OLD.stage, OLD.approver_id)
        IS DISTINCT FROM (NEW.hospital_id, NEW.department_id, NEW.stage, NEW.approver_id) THEN
        RAISE EXCEPTION 'Authority identity cannot change';
    END IF;
    IF TG_OP = 'UPDATE' AND (""",
)


class Migration(migrations.Migration):
    dependencies = [("finance", "0028_controlled_reviews"), ("iam", "0014_merge_enrollment_finance")]
    operations = [
        migrations.RunPython(permissions, migrations.RunPython.noop),
        migrations.RunSQL(NEW, OLD),
    ]
