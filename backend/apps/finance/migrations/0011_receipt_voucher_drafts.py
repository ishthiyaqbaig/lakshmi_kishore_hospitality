import uuid

import django.db.models.deletion
from django.db import migrations, models

FORWARD_SQL = """
CREATE OR REPLACE FUNCTION fin_protect_receipt_voucher_history() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Finance receipt voucher history cannot be deleted';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.hospital_id IS DISTINCT FROM OLD.hospital_id
       OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Finance receipt voucher identity and hospital scope are immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fin_receipt_voucher_no_delete
BEFORE UPDATE OR DELETE ON fin_receipt_vouchers
FOR EACH ROW EXECUTE FUNCTION fin_protect_receipt_voucher_history();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS fin_receipt_voucher_no_delete ON fin_receipt_vouchers;
DROP FUNCTION IF EXISTS fin_protect_receipt_voucher_history();
"""


def prevent_receipt_history_loss(apps, schema_editor):
    ReceiptVoucher = apps.get_model("finance", "FinanceReceiptVoucher")
    if ReceiptVoucher.objects.exists():
        raise RuntimeError(
            "Cannot reverse receipt voucher migration while voucher history exists."
        )


class Migration(migrations.Migration):
    dependencies = [("finance", "0010_secure_journal_attachments")]

    operations = [
        migrations.CreateModel(
            name="FinanceReceiptVoucher",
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
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("received_from", models.CharField(max_length=200)),
                ("received_on", models.DateField()),
                ("amount", models.DecimalField(decimal_places=2, max_digits=18)),
                ("payment_mode", models.CharField(max_length=40)),
                ("reference_number", models.CharField(blank=True, default="", max_length=120)),
                ("narration", models.CharField(blank=True, default="", max_length=500)),
                (
                    "status",
                    models.CharField(
                        choices=[("draft", "Draft")], default="draft", max_length=12
                    ),
                ),
                (
                    "hospital",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="finance_receipt_vouchers",
                        to="administration.hospitalprofile",
                    ),
                ),
                (
                    "journal_entry",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="receipt_voucher",
                        to="finance.journalentry",
                    ),
                ),
            ],
            options={
                "db_table": "fin_receipt_vouchers",
                "ordering": ["-received_on", "-created_at"],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(amount__gt=0),
                        name="ck_fin_receipt_amount_positive",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(status="draft"),
                        name="ck_fin_receipt_status_draft_only",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(journal_entry__isnull=True),
                        name="ck_fin_receipt_no_journal_yet",
                    ),
                ],
                "indexes": [
                    models.Index(
                        fields=["hospital", "received_on"],
                        name="idx_fin_receipt_hosp_date",
                    )
                ],
            },
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
        migrations.RunPython(
            migrations.RunPython.noop,
            prevent_receipt_history_loss,
        ),
    ]
