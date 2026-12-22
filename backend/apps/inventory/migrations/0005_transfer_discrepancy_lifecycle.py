from decimal import Decimal

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("inventory", "0004_two_stage_transfer")]

    operations = [
        migrations.AddField(
            model_name="stocktransferdiscrepancy",
            name="receipt",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="discrepancies",
                to="inventory.stocktransferreceipt",
            ),
        ),
        migrations.AddField(
            model_name="stocktransferdiscrepancy",
            name="status",
            field=models.CharField(
                choices=[("open", "Open"), ("resolved", "Resolved")],
                default="open",
                max_length=16,
            ),
        ),
        migrations.AlterField(
            model_name="stocktransferdiscrepancy",
            name="kind",
            field=models.CharField(
                choices=[("damaged", "Damaged"), ("missing", "Missing")],
                max_length=16,
            ),
        ),
        migrations.AlterField(
            model_name="stocktransferdiscrepancy",
            name="resolution",
            field=models.CharField(
                blank=True,
                choices=[
                    ("return_to_source", "Return to source"),
                    ("quarantine", "Quarantine"),
                    ("disposal", "Dispose"),
                ],
                default="",
                max_length=24,
            ),
        ),
        migrations.AddField(
            model_name="physicalverificationcount",
            name="assigned_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="assigned_inventory_verification_sheets",
                to="iam.user",
            ),
        ),
        migrations.RenameField(
            model_name="physicalverificationcount",
            old_name="baseline_captured_at",
            new_name="baseline_at",
        ),
        migrations.AddField(
            model_name="physicalverificationcount",
            name="recount_requested_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="physicalverificationcount",
            name="recount_reason",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.AddField(
            model_name="physicalverificationline",
            name="expected_quantity",
            field=models.DecimalField(decimal_places=3, default=Decimal("0.000"), max_digits=12),
        ),
        migrations.RunSQL(
            sql="UPDATE inventory_physical_verification_lines SET expected_quantity = system_quantity",
            reverse_sql=migrations.RunSQL.noop,
        ),
        migrations.AddField(
            model_name="physicalverificationline",
            name="recount_quantity",
            field=models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True),
        ),
        migrations.AddField(
            model_name="physicalverificationline",
            name="recount_remarks",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.AddField(
            model_name="physicalverificationline",
            name="intervening_movement_quantity",
            field=models.DecimalField(decimal_places=3, default=Decimal("0.000"), max_digits=12),
        ),
    ]
