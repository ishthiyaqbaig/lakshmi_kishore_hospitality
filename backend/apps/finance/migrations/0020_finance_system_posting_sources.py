from django.db import migrations


FORWARD_SQL = """
DO $$
DECLARE
    function_definition text;
    old_source_list text := 'IN (''FR-PRL'', ''FR-INS'', ''FR-GOV'')';
    new_source_list text := 'IN (''FR-PRL'', ''FR-INS'', ''FR-GOV'', ''FR-FIN-VOUCHER'', ''FR-FIN-SUBLEDGER'')';
BEGIN
    SELECT pg_get_functiondef('fin_prevent_posted_entry_mutation()'::regprocedure)
      INTO function_definition;
    IF position('FR-FIN-VOUCHER' IN function_definition) = 0 THEN
        function_definition := replace(function_definition, old_source_list, new_source_list);
        IF position('FR-FIN-VOUCHER' IN function_definition) = 0 THEN
            RAISE EXCEPTION 'Could not extend trusted Finance posting sources';
        END IF;
        EXECUTE function_definition;
    END IF;
END $$;
"""


class Migration(migrations.Migration):
    dependencies = [("finance", "0019_merge_20261222_1016")]

    operations = [migrations.RunSQL(FORWARD_SQL, migrations.RunSQL.noop)]
