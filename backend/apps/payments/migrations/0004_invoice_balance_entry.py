import uuid

from django.conf import settings
from django.db import migrations, models
from django.db.models import F, Q


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0003_alter_payment_payment_method_and_more"),
        ("billing", "0006_invoice_pricing_snapshot"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [migrations.CreateModel(
        name="InvoiceBalanceEntry",
        fields=[
            ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("updated_at", models.DateTimeField(auto_now=True)),
            ("invoice", models.ForeignKey("billing.Invoice", on_delete=models.PROTECT, related_name="balance_entries")),
            ("hospital", models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT)),
            ("kind", models.CharField(max_length=16)),
            ("reference", models.CharField(max_length=120)),
            ("receipt", models.CharField(max_length=120, blank=True)),
            ("amount", models.DecimalField(max_digits=14, decimal_places=2)),
            ("reason", models.CharField(max_length=300)),
            ("original", models.ForeignKey("self", null=True, on_delete=models.PROTECT)),
            ("maker", models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")),
            ("reviewer", models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")),
            ("decision", models.CharField(max_length=16, default="pending")),
            ("decision_reason", models.CharField(max_length=300, blank=True)),
            ("decided_at", models.DateTimeField(null=True)),
        ],
        options={"constraints": [
            models.UniqueConstraint(fields=["hospital", "reference"], name="pay_balance_reference"),
            models.UniqueConstraint(fields=["original"], condition=Q(decision__in=["pending", "approved"]), name="pay_balance_reverse_once"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="pay_balance_positive"),
            models.CheckConstraint(condition=~Q(maker=F("reviewer")), name="pay_balance_separation"),
            models.CheckConstraint(condition=Q(kind__in=["advance", "credit", "debit", "reversal"]), name="pay_balance_kind"),
            models.CheckConstraint(condition=Q(decision="pending", reviewer__isnull=True, decided_at__isnull=True) | Q(decision__in=["approved", "rejected"], reviewer__isnull=False, decided_at__isnull=False), name="pay_balance_decision"),
        ]},
    )]
