from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("finance", "0030_payment_plan_bank_columns")]
    operations = [
        migrations.RunSQL(
            """
            CREATE FUNCTION fin_preserve_journal_department() RETURNS trigger AS $$
            BEGIN
                IF NEW.department_id IS DISTINCT FROM OLD.department_id
                   AND EXISTS (SELECT 1 FROM fin_journal_lines WHERE cost_centre_id = OLD.id) THEN
                    RAISE EXCEPTION 'Cannot reassign historical journal activity';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER fin_lock_used_centre_department
                BEFORE UPDATE OF department_id ON fin_cost_centres
                FOR EACH ROW EXECUTE FUNCTION fin_preserve_journal_department();
            """,
            """
            DROP TRIGGER fin_lock_used_centre_department ON fin_cost_centres;
            DROP FUNCTION fin_preserve_journal_department();
            """,
        )
    ]
