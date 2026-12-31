import uuid

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0004_invoice_balance_entry"),
        ("administration", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(name="CounterSession", fields=[
            ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)),
            ("hospital", models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT)),
            ("cashier", models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")),
            ("counter", models.CharField(max_length=64)),
            ("currency", models.CharField(max_length=3)),
            ("opening", models.DecimalField(max_digits=16, decimal_places=2)),
            ("opened", models.DateTimeField(auto_now_add=True)),
            ("closed", models.DateTimeField(null=True)),
            ("actual", models.JSONField(default=dict)),
            ("reason", models.CharField(max_length=300, blank=True)),
            ("reviewer", models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")),
            ("reviewed", models.DateTimeField(null=True)),
            ("review_note", models.CharField(max_length=300, blank=True)),
        ], options={"constraints": [
            models.UniqueConstraint(fields=["hospital", "cashier"], condition=models.Q(closed__isnull=True), name="pay_one_open_cashier"),
            models.UniqueConstraint(fields=["hospital", "counter"], condition=models.Q(closed__isnull=True), name="pay_one_open_counter"),
        ]}),
        migrations.AddField("payment", "counter_session", models.ForeignKey("payments.CounterSession", null=True, on_delete=models.PROTECT, related_name="+")),
        migrations.AddField("refund", "counter_session", models.ForeignKey("payments.CounterSession", null=True, on_delete=models.PROTECT, related_name="+")),
    ]
