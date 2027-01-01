import uuid

from django.conf import settings
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0006_invoice_pricing_snapshot"),
        ("payments", "0004_invoice_balance_entry"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [migrations.CreateModel(
        name="BillingReview",
        fields=[
            ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("updated_at", models.DateTimeField(auto_now=True)),
            ("invoice", models.ForeignKey("billing.Invoice", on_delete=models.PROTECT, related_name="billing_reviews")),
            ("hospital", models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT)),
            ("kind", models.CharField(max_length=24)),
            ("reference", models.CharField(max_length=120)),
            ("amount", models.DecimalField(max_digits=14, decimal_places=2)),
            ("reason", models.CharField(max_length=300)),
            ("details", models.JSONField(default=dict)),
            ("maker", models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")),
            ("reviewer", models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")),
            ("decision", models.CharField(max_length=16, default="pending")),
            ("decision_reason", models.CharField(max_length=300, blank=True)),
            ("decided_at", models.DateTimeField(null=True)),
        ],
        options={"constraints": [
            models.UniqueConstraint(fields=["hospital", "reference"], name="bil_review_ref"),
            models.UniqueConstraint(fields=["invoice"], condition=Q(kind="cancel", decision__in=["pending", "approved"]), name="bil_cancel_once"),
            models.CheckConstraint(condition=Q(amount__gte=0), name="bil_review_amount"),
            models.CheckConstraint(condition=~Q(maker=models.F("reviewer")), name="bil_review_separation"),
            models.CheckConstraint(condition=Q(decision="pending", reviewer__isnull=True, decided_at__isnull=True) | Q(decision__in=["approved", "rejected"], reviewer__isnull=False, decided_at__isnull=False), name="bil_review_decision"),
        ]},
    )]
