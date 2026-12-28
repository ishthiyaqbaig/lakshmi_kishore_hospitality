import uuid

import django.db.models.deletion
from django.db import migrations, models

FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION fin_protect_payment_voucher_draft() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Finance payment voucher history cannot be deleted';
    END IF;
    IF TG_OP = 'UPDATE' AND (
       NEW.id IS DISTINCT FROM OLD.id
       OR NEW.hospital_id IS DISTINCT FROM OLD.hospital_id
       OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
    ) THEN
        RAISE EXCEPTION 'Finance payment voucher identity and hospital scope are immutable';
    END IF;
    IF NEW.status <> 'draft' OR NEW.currency_code <> 'INR' OR NOT NEW.is_active THEN
        RAISE EXCEPTION 'Finance payment vouchers are draft-only INR records';
    END IF;
    IF NEW.supplier_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM procurement_suppliers s
        WHERE s.id = NEW.supplier_id
          AND s.hospital_id = NEW.hospital_id
          AND s.is_active
    ) THEN
        RAISE EXCEPTION 'Payment voucher supplier must be active in the same hospital';
    END IF;
    IF NEW.cost_centre_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM fin_cost_centres c
        WHERE c.id = NEW.cost_centre_id
          AND c.hospital_id = NEW.hospital_id
          AND c.is_active
    ) THEN
        RAISE EXCEPTION 'Payment voucher cost centre must be active in the same hospital';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fin_payment_voucher_draft_guard
BEFORE INSERT OR UPDATE OR DELETE ON fin_payment_vouchers
FOR EACH ROW EXECUTE FUNCTION fin_protect_payment_voucher_draft();

CREATE OR REPLACE FUNCTION fin_protect_contra_voucher_draft() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Finance contra voucher history cannot be deleted';
    END IF;
    IF TG_OP = 'UPDATE' AND (
       NEW.id IS DISTINCT FROM OLD.id
       OR NEW.hospital_id IS DISTINCT FROM OLD.hospital_id
       OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
    ) THEN
        RAISE EXCEPTION 'Finance contra voucher identity and hospital scope are immutable';
    END IF;
    IF NEW.status <> 'draft' OR NEW.currency_code <> 'INR' OR NOT NEW.is_active THEN
        RAISE EXCEPTION 'Finance contra vouchers are draft-only INR records';
    END IF;
    IF (NEW.source_bank_account_id IS NULL) <> (NEW.destination_bank_account_id IS NULL) THEN
        RAISE EXCEPTION 'Contra bank accounts must both be assigned or both be unassigned';
    END IF;
    IF NEW.source_bank_account_id IS NOT NULL THEN
        IF NEW.source_bank_account_id = NEW.destination_bank_account_id THEN
            RAISE EXCEPTION 'Contra source and destination bank accounts must differ';
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM fin_bank_accounts b
            JOIN fin_accounts a ON a.id = b.finance_account_id
            WHERE b.id = NEW.source_bank_account_id
              AND b.hospital_id = NEW.hospital_id
              AND b.is_active
              AND a.hospital_id = NEW.hospital_id
              AND a.is_active
        ) OR NOT EXISTS (
            SELECT 1 FROM fin_bank_accounts b
            JOIN fin_accounts a ON a.id = b.finance_account_id
            WHERE b.id = NEW.destination_bank_account_id
              AND b.hospital_id = NEW.hospital_id
              AND b.is_active
              AND a.hospital_id = NEW.hospital_id
              AND a.is_active
        ) THEN
            RAISE EXCEPTION 'Contra bank accounts must be active and belong to the same hospital';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fin_contra_voucher_draft_guard
BEFORE INSERT OR UPDATE OR DELETE ON fin_contra_vouchers
FOR EACH ROW EXECUTE FUNCTION fin_protect_contra_voucher_draft();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS fin_contra_voucher_draft_guard ON fin_contra_vouchers;
DROP FUNCTION IF EXISTS fin_protect_contra_voucher_draft();
DROP TRIGGER IF EXISTS fin_payment_voucher_draft_guard ON fin_payment_vouchers;
DROP FUNCTION IF EXISTS fin_protect_payment_voucher_draft();
"""


def prevent_voucher_history_loss(apps, schema_editor):
    PaymentVoucher = apps.get_model("finance", "FinancePaymentVoucher")
    ContraVoucher = apps.get_model("finance", "FinanceContraVoucher")
    if PaymentVoucher.objects.exists() or ContraVoucher.objects.exists():
        raise RuntimeError(
            "Cannot reverse payment/contra voucher migration while voucher history exists."
        )


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0011_receipt_voucher_drafts"),
        ("procurement", "0003_purchasereturnline_inventory_batch_id_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="FinancePaymentVoucher",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("payee_name", models.CharField(max_length=200)),
                ("payee_type", models.CharField(blank=True, default="", max_length=40)),
                ("payment_date", models.DateField()),
                ("amount", models.DecimalField(decimal_places=2, max_digits=18)),
                ("currency_code", models.CharField(default="INR", max_length=3)),
                ("payment_mode", models.CharField(blank=True, default="", max_length=24)),
                ("reference_number", models.CharField(blank=True, default="", max_length=120)),
                ("narration", models.CharField(blank=True, default="", max_length=500)),
                ("status", models.CharField(choices=[("draft", "Draft")], default="draft", max_length=12)),
                ("cost_centre", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="payment_vouchers", to="finance.financecostcentre")),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="finance_payment_vouchers", to="administration.hospitalprofile")),
                ("supplier", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="finance_payment_vouchers", to="procurement.supplier")),
            ],
            options={"db_table": "fin_payment_vouchers", "ordering": ["-payment_date", "-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="financepaymentvoucher",
            constraint=models.CheckConstraint(condition=models.Q(amount__gt=0), name="ck_fin_payment_voucher_amount_positive"),
        ),
        migrations.AddConstraint(
            model_name="financepaymentvoucher",
            constraint=models.CheckConstraint(condition=models.Q(status="draft"), name="ck_fin_payment_voucher_draft_only"),
        ),
        migrations.AddConstraint(
            model_name="financepaymentvoucher",
            constraint=models.CheckConstraint(condition=models.Q(currency_code="INR"), name="ck_fin_payment_voucher_currency_inr"),
        ),
        migrations.AddConstraint(
            model_name="financepaymentvoucher",
            constraint=models.CheckConstraint(condition=models.Q(payment_mode__in=["", "bank_transfer", "cheque", "cash"]), name="ck_fin_payment_voucher_mode"),
        ),
        migrations.AddIndex(
            model_name="financepaymentvoucher",
            index=models.Index(fields=["hospital", "payment_date"], name="idx_fin_payment_voucher_date"),
        ),
        migrations.CreateModel(
            name="FinanceContraVoucher",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("transfer_date", models.DateField()),
                ("amount", models.DecimalField(decimal_places=2, max_digits=18)),
                ("currency_code", models.CharField(default="INR", max_length=3)),
                ("reference_number", models.CharField(blank=True, default="", max_length=120)),
                ("narration", models.CharField(blank=True, default="", max_length=500)),
                ("status", models.CharField(choices=[("draft", "Draft")], default="draft", max_length=12)),
                ("destination_bank_account", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="contra_vouchers_as_destination", to="finance.financebankaccount")),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="finance_contra_vouchers", to="administration.hospitalprofile")),
                ("source_bank_account", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="contra_vouchers_as_source", to="finance.financebankaccount")),
            ],
            options={"db_table": "fin_contra_vouchers", "ordering": ["-transfer_date", "-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="financecontravoucher",
            constraint=models.CheckConstraint(condition=models.Q(amount__gt=0), name="ck_fin_contra_voucher_amount_positive"),
        ),
        migrations.AddConstraint(
            model_name="financecontravoucher",
            constraint=models.CheckConstraint(condition=models.Q(status="draft"), name="ck_fin_contra_voucher_draft_only"),
        ),
        migrations.AddConstraint(
            model_name="financecontravoucher",
            constraint=models.CheckConstraint(condition=models.Q(currency_code="INR"), name="ck_fin_contra_voucher_currency_inr"),
        ),
        migrations.AddConstraint(
            model_name="financecontravoucher",
            constraint=models.CheckConstraint(condition=models.Q(source_bank_account__isnull=True, destination_bank_account__isnull=True) | models.Q(source_bank_account__isnull=False, destination_bank_account__isnull=False), name="ck_fin_contra_voucher_accounts_paired"),
        ),
        migrations.AddConstraint(
            model_name="financecontravoucher",
            constraint=models.CheckConstraint(condition=models.Q(source_bank_account__isnull=True) | ~models.Q(source_bank_account=models.F("destination_bank_account")), name="ck_fin_contra_voucher_accounts_distinct"),
        ),
        migrations.AddIndex(
            model_name="financecontravoucher",
            index=models.Index(fields=["hospital", "transfer_date"], name="idx_fin_contra_voucher_date"),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
        migrations.RunPython(migrations.RunPython.noop, prevent_voucher_history_loss),
    ]
