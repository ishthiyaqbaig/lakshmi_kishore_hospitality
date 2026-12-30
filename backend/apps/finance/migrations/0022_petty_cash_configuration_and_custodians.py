import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from apps.finance.migration_compat import make_compatible

PETTY_CASH_GUARDS_SQL = r"""
CREATE OR REPLACE FUNCTION fin_guard_petty_cash_fund() RETURNS trigger AS $$
BEGIN
    PERFORM id FROM hospital_profiles WHERE id = NEW.hospital_id FOR UPDATE;
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Petty cash fund history cannot be deleted';
    END IF;
    IF TG_OP = 'UPDATE' AND (
        NEW.id IS DISTINCT FROM OLD.id
        OR NEW.hospital_id IS DISTINCT FROM OLD.hospital_id
        OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
        OR NEW.created_at IS DISTINCT FROM OLD.created_at
    ) THEN
        RAISE EXCEPTION 'Petty cash fund identity and hospital scope are immutable';
    END IF;
    IF NEW.code = '' OR NEW.code <> upper(btrim(NEW.code)) OR btrim(NEW.name) = '' THEN
        RAISE EXCEPTION 'Petty cash fund code and name must be nonempty; code must be uppercase';
    END IF;
    IF NEW.cash_account_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM fin_accounts
        WHERE id = NEW.cash_account_id
          AND hospital_id = NEW.hospital_id
          AND (
              NEW.is_active = FALSE
              OR (account_type = 'asset' AND is_active = TRUE AND is_postable = TRUE)
          )
    ) THEN
        RAISE EXCEPTION 'An active petty cash fund requires a same-hospital active postable asset account';
    END IF;
    IF NEW.cost_centre_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM fin_cost_centres
        WHERE id = NEW.cost_centre_id
          AND hospital_id = NEW.hospital_id
          AND (is_active = TRUE OR NEW.is_active = FALSE)
    ) THEN
        RAISE EXCEPTION 'An active petty cash fund requires an active cost centre in the same hospital';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION fin_guard_petty_cash_custodian_assignment() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Petty cash custodian assignment history cannot be deleted';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.is_active IS DISTINCT FROM TRUE
           OR NEW.revoked_at IS NOT NULL
           OR NEW.revoked_by_id IS NOT NULL
           OR NEW.revoke_reason <> '' THEN
            RAISE EXCEPTION 'Petty cash custodian assignments must begin active';
        END IF;
    ELSE
        IF NEW.id IS DISTINCT FROM OLD.id
           OR NEW.hospital_id IS DISTINCT FROM OLD.hospital_id
           OR NEW.fund_id IS DISTINCT FROM OLD.fund_id
           OR NEW.custodian_id IS DISTINCT FROM OLD.custodian_id
           OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
           OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION 'Petty cash custodian assignment identity and scope are immutable';
        END IF;
        IF OLD.is_active IS DISTINCT FROM TRUE
           OR NEW.is_active IS DISTINCT FROM FALSE
           OR NEW.revoked_at IS NULL
           OR NEW.revoked_by_id IS NULL
           OR btrim(NEW.revoke_reason) = '' THEN
            RAISE EXCEPTION 'Custodian history only permits one reasoned revocation';
        END IF;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM fin_petty_cash_funds
        WHERE id = NEW.fund_id AND hospital_id = NEW.hospital_id
    ) THEN
        RAISE EXCEPTION 'Petty cash custodian assignment must match fund hospital';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS fin_petty_cash_custodian_assignment_guard
    ON fin_petty_cash_custodian_assignments;
CREATE TRIGGER fin_petty_cash_custodian_assignment_guard
BEFORE INSERT OR UPDATE OR DELETE ON fin_petty_cash_custodian_assignments
FOR EACH ROW EXECUTE FUNCTION fin_guard_petty_cash_custodian_assignment();

CREATE OR REPLACE FUNCTION fin_guard_petty_cash_master_reference() RETURNS trigger AS $$
BEGIN
    PERFORM id FROM hospital_profiles WHERE id = NEW.hospital_id FOR UPDATE;
    IF TG_TABLE_NAME = 'fin_accounts' THEN
        IF EXISTS (
            SELECT 1 FROM fin_petty_cash_funds
            WHERE cash_account_id = OLD.id AND is_active = TRUE
        ) AND (
            NEW.hospital_id IS DISTINCT FROM OLD.hospital_id
            OR NEW.account_type <> 'asset'
            OR NEW.is_active IS DISTINCT FROM TRUE
            OR NEW.is_postable IS DISTINCT FROM TRUE
        ) THEN
            RAISE EXCEPTION 'An active petty cash fund requires its linked ledger account to remain an active postable asset in the same hospital';
        END IF;
    ELSIF TG_TABLE_NAME = 'fin_cost_centres' THEN
        IF EXISTS (
            SELECT 1 FROM fin_petty_cash_funds
            WHERE cost_centre_id = OLD.id AND is_active = TRUE
        ) AND (
            NEW.hospital_id IS DISTINCT FROM OLD.hospital_id
            OR NEW.department_id IS DISTINCT FROM OLD.department_id
            OR NEW.is_active IS DISTINCT FROM TRUE
        ) THEN
            RAISE EXCEPTION 'An active petty cash fund requires its linked active cost centre and department scope to remain unchanged';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS fin_petty_cash_account_reference_guard ON fin_accounts;
CREATE TRIGGER fin_petty_cash_account_reference_guard
BEFORE UPDATE OF hospital_id, account_type, is_active, is_postable ON fin_accounts
FOR EACH ROW EXECUTE FUNCTION fin_guard_petty_cash_master_reference();

DROP TRIGGER IF EXISTS fin_petty_cash_cost_centre_reference_guard ON fin_cost_centres;
CREATE TRIGGER fin_petty_cash_cost_centre_reference_guard
BEFORE UPDATE OF hospital_id, department_id, is_active ON fin_cost_centres
FOR EACH ROW EXECUTE FUNCTION fin_guard_petty_cash_master_reference();
"""


REVERSE_PETTY_CASH_GUARDS_SQL = r"""
DROP TRIGGER IF EXISTS fin_petty_cash_custodian_assignment_guard
    ON fin_petty_cash_custodian_assignments;
DROP FUNCTION IF EXISTS fin_guard_petty_cash_custodian_assignment();
DROP TRIGGER IF EXISTS fin_petty_cash_account_reference_guard ON fin_accounts;
DROP TRIGGER IF EXISTS fin_petty_cash_cost_centre_reference_guard ON fin_cost_centres;
DROP FUNCTION IF EXISTS fin_guard_petty_cash_master_reference();
CREATE OR REPLACE FUNCTION fin_guard_petty_cash_fund() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Petty cash fund history cannot be deleted';
    END IF;
    IF TG_OP = 'UPDATE' AND (
        NEW.id IS DISTINCT FROM OLD.id
        OR NEW.hospital_id IS DISTINCT FROM OLD.hospital_id
        OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
        OR NEW.created_at IS DISTINCT FROM OLD.created_at
    ) THEN
        RAISE EXCEPTION 'Petty cash fund identity and hospital scope are immutable';
    END IF;
    IF NEW.code = '' OR NEW.code <> upper(btrim(NEW.code)) OR btrim(NEW.name) = '' THEN
        RAISE EXCEPTION 'Petty cash fund code and name must be nonempty; code must be uppercase';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0021_financeexpenseapprovalattempt_and_more"),
        ("iam", "0008_finance_petty_cash_custodian_permissions"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="financepettycashfund",
            name="ledger_account",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="petty_cash_funds",
                to="finance.financeaccount",
                db_column="cash_account_id",
            ),
        ),
        migrations.AddField(
            model_name="financepettycashfund",
            name="cost_centre",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="petty_cash_funds",
                to="finance.financecostcentre",
            ),
        ),
        migrations.CreateModel(
            name="FinancePettyCashCustodianAssignment",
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
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                (
                    "revoked_by_id",
                    models.UUIDField(blank=True, null=True),
                ),
                (
                    "revocation_reason",
                    models.CharField(
                        blank=True, default="", max_length=500, db_column="revoke_reason"
                    ),
                ),
                (
                    "custodian",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="finance_petty_cash_assignments",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "fund",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="custodian_assignments",
                        to="finance.financepettycashfund",
                    ),
                ),
                (
                    "hospital",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="finance_petty_cash_custodian_assignments",
                        to="administration.hospitalprofile",
                    ),
                ),
            ],
            options={
                "db_table": "fin_petty_cash_custodian_assignments",
                "ordering": ["-created_at", "-id"],
            },
        ),
        migrations.AddConstraint(
            model_name="financepettycashcustodianassignment",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True)),
                fields=("fund", "custodian"),
                name="uq_fin_petty_custodian_active",
            ),
        ),
        migrations.AddConstraint(
            model_name="financepettycashcustodianassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("is_active", True),
                        ("revocation_reason", ""),
                        ("revoked_at__isnull", True),
                        ("revoked_by_id__isnull", True),
                    ),
                    models.Q(
                        ("is_active", False),
                        ("revocation_reason__gt", ""),
                        ("revoked_at__isnull", False),
                        ("revoked_by_id__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="ck_fin_petty_custodian_revocation",
            ),
        ),
        migrations.AddIndex(
            model_name="financepettycashcustodianassignment",
            index=models.Index(
                fields=["hospital", "fund", "is_active"],
                name="idx_fin_petty_custodian",
            ),
        ),
        migrations.RunSQL(PETTY_CASH_GUARDS_SQL, REVERSE_PETTY_CASH_GUARDS_SQL),
    ]

    operations = [make_compatible(operation) for operation in operations]
