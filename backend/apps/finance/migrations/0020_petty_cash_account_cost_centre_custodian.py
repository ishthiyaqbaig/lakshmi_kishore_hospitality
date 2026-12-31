import uuid

import django.db.models.deletion
from django.db import migrations, models

from apps.finance.migration_compat import make_compatible

CUSTODIAN_GUARD_SQL = r"""
CREATE OR REPLACE FUNCTION fin_guard_petty_cash_fund_links() RETURNS trigger AS $$
DECLARE account_hospital uuid;
DECLARE account_type_value varchar(16);
DECLARE account_postable boolean;
DECLARE account_active boolean;
DECLARE centre_hospital uuid;
DECLARE centre_department uuid;
DECLARE department_hospital uuid;
BEGIN
    IF NEW.cash_account_id IS NOT NULL THEN
        SELECT hospital_id, account_type, is_postable, is_active
          INTO account_hospital, account_type_value, account_postable, account_active
          FROM fin_accounts WHERE id = NEW.cash_account_id;
        IF account_hospital IS DISTINCT FROM NEW.hospital_id
           OR account_type_value <> 'asset' OR NOT account_postable OR NOT account_active THEN
            RAISE EXCEPTION 'Petty cash must link to an active postable asset account in the same hospital';
        END IF;
    END IF;
    IF NEW.cost_centre_id IS NOT NULL THEN
        SELECT hospital_id, department_id
          INTO centre_hospital, centre_department
          FROM fin_cost_centres WHERE id = NEW.cost_centre_id;
        IF centre_hospital IS DISTINCT FROM NEW.hospital_id THEN
            RAISE EXCEPTION 'Petty cash cost centre must belong to the same hospital';
        END IF;
        IF centre_department IS NOT NULL THEN
            SELECT hospital_id INTO department_hospital FROM departments WHERE id = centre_department;
            IF department_hospital IS DISTINCT FROM NEW.hospital_id THEN
                RAISE EXCEPTION 'Petty cash cost centre department must belong to the same hospital';
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fin_petty_cash_fund_links_guard
BEFORE INSERT OR UPDATE OF hospital_id, cash_account_id, cost_centre_id ON fin_petty_cash_funds
FOR EACH ROW EXECUTE FUNCTION fin_guard_petty_cash_fund_links();

CREATE OR REPLACE FUNCTION fin_guard_petty_cash_custodian_assignment() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Petty cash custodian history cannot be deleted';
    END IF;
    IF TG_OP = 'UPDATE' AND (
        NEW.id IS DISTINCT FROM OLD.id
        OR NEW.fund_id IS DISTINCT FROM OLD.fund_id
        OR NEW.custodian_id IS DISTINCT FROM OLD.custodian_id
        OR NEW.assigned_by_id IS DISTINCT FROM OLD.assigned_by_id
        OR NEW.assigned_at IS DISTINCT FROM OLD.assigned_at
        OR OLD.revoked_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'Petty cash custodian assignment history is immutable';
    END IF;
    IF (NEW.revoked_at IS NULL) <> (NEW.revoked_by_id IS NULL)
       OR (NEW.revoked_at IS NULL AND NEW.revoke_reason <> '')
       OR (NEW.revoked_at IS NOT NULL AND btrim(NEW.revoke_reason) = '') THEN
        RAISE EXCEPTION 'Custodian revocation requires actor, timestamp and reason';
    END IF;
    IF (NEW.revoked_at IS NULL AND NOT NEW.is_active)
       OR (NEW.revoked_at IS NOT NULL AND NEW.is_active) THEN
        RAISE EXCEPTION 'Custodian active state must match its revocation state';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fin_petty_cash_custodian_assignment_guard
BEFORE INSERT OR UPDATE OR DELETE ON fin_petty_cash_custodian_assignments
FOR EACH ROW EXECUTE FUNCTION fin_guard_petty_cash_custodian_assignment();
"""

REVERSE_CUSTODIAN_GUARD_SQL = r"""
DROP TRIGGER IF EXISTS fin_petty_cash_custodian_assignment_guard ON fin_petty_cash_custodian_assignments;
DROP FUNCTION IF EXISTS fin_guard_petty_cash_custodian_assignment();
DROP TRIGGER IF EXISTS fin_petty_cash_fund_links_guard ON fin_petty_cash_funds;
DROP FUNCTION IF EXISTS fin_guard_petty_cash_fund_links();
"""


def install_custodian_guards_if_missing(apps, schema_editor):
    """Do not replace a newer guard installed by the parallel Finance branch."""
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT EXISTS (
                SELECT 1
                FROM pg_trigger
                WHERE tgname = 'fin_petty_cash_custodian_assignment_guard'
                  AND NOT tgisinternal
            )
            """
        )
        newer_or_existing_guard = cursor.fetchone()[0]
    if not newer_or_existing_guard:
        schema_editor.execute(CUSTODIAN_GUARD_SQL)


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0019_expense_submission_approval_foundation"),
        ("iam", "0007_finance_petty_cash_custodian_permissions"),
    ]

    operations = [
        make_compatible(migrations.AddField(
            model_name="financepettycashfund",
            name="cash_account",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="petty_cash_funds",
                to="finance.financeaccount",
            ),
        )),
        make_compatible(migrations.AddField(
            model_name="financepettycashfund",
            name="cost_centre",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="petty_cash_funds",
                to="finance.financecostcentre",
            ),
        )),
        make_compatible(migrations.CreateModel(
            name="FinancePettyCashCustodianAssignment",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("assigned_at", models.DateTimeField(auto_now_add=True)),
                ("assigned_by_id", models.UUIDField(db_index=True)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("revoked_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("revoke_reason", models.CharField(blank=True, default="", max_length=300)),
                ("custodian", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="petty_cash_custodian_assignments", to="iam.user")),
                ("fund", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="custodian_assignments", to="finance.financepettycashfund")),
            ],
            options={"db_table": "fin_petty_cash_custodian_assignments", "ordering": ["-assigned_at", "-id"]},
        )),
        make_compatible(migrations.AddConstraint(
            model_name="financepettycashcustodianassignment",
            constraint=models.UniqueConstraint(condition=models.Q(revoked_at__isnull=True), fields=("fund",), name="uq_fin_petty_cash_active_custodian"),
        )),
        make_compatible(migrations.AddConstraint(
            model_name="financepettycashcustodianassignment",
            constraint=models.CheckConstraint(condition=models.Q(models.Q(revoked_at__isnull=True, revoked_by_id__isnull=True, revoke_reason=""), models.Q(revoked_at__isnull=False, revoked_by_id__isnull=False, revoke_reason__gt=""), _connector="OR"), name="ck_fin_petty_cash_custodian_revoke"),
        )),
        make_compatible(migrations.AddConstraint(
            model_name="financepettycashcustodianassignment",
            constraint=models.CheckConstraint(condition=models.Q(models.Q(revoked_at__isnull=True, is_active=True), models.Q(revoked_at__isnull=False, is_active=False), _connector="OR"), name="ck_fin_petty_cash_custodian_active"),
        )),
        migrations.RunPython(install_custodian_guards_if_missing, migrations.RunPython.noop),
    ]
