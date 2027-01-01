import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payments", "0005_counter_session"), ("billing", "0010_charge_tariff_snapshot")]
    operations = [
        migrations.CreateModel(name="AdvanceCashMovement", fields=[
            ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)),
            ("session", models.ForeignKey("payments.CounterSession", on_delete=models.PROTECT)),
            ("invoice", models.ForeignKey("billing.Invoice", on_delete=models.PROTECT)),
            ("reference", models.CharField(max_length=120)),
            ("amount", models.DecimalField(max_digits=14, decimal_places=2)),
            ("refund", models.OneToOneField("billing.BillingReview", null=True, on_delete=models.PROTECT)),
            ("posted", models.DateTimeField(auto_now_add=True)),
        ], options={"constraints": [
            models.UniqueConstraint(fields=["invoice", "reference"], name="pay_cash_invoice_ref")
        ]}),
    ]
