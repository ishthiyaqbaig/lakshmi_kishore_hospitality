"""Extend the existing append-only policy transition guard."""

from importlib import import_module

from django.db import migrations

PRIOR = import_module("apps.finance.migrations.0037_guard_policy_release").SQL
FUNCTION = PRIOR.split("CREATE TRIGGER fin_event_insert", 1)[0].replace(
    "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1
)
MARKER = "              OR (NEW.action='supersede'"
UPDATED = FUNCTION.replace(
    MARKER,
    "              OR (NEW.action='clarify' AND previous_state='UNDER_REVIEW'"
    " AND NEW.state='CLARIFICATION_REQUESTED')\n"
    "              OR (NEW.action='revoke' AND previous_state='ACTIVE'"
    " AND NEW.state='REVOKED')\n" + MARKER,
    1,
)


class Migration(migrations.Migration):
    dependencies = [("finance", "0038_correction_history")]
    operations = [migrations.RunSQL(UPDATED, FUNCTION)]
