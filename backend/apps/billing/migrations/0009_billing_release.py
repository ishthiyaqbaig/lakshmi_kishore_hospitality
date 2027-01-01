import uuid

from django.conf import settings
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0008_package_use"),
        ("payments", "0004_invoice_balance_entry"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [migrations.CreateModel(
        name="BillingRelease",
        fields=[
            ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("updated_at", models.DateTimeField(auto_now=True)),
            ("hospital", models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT)),
            ("kind", models.CharField(max_length=20)),
            ("reference", models.CharField(max_length=120)),
            ("payload", models.JSONField()),
            ("maker", models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")),
            ("reviewer", models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")),
            ("decision", models.CharField(max_length=16, default="pending")),
            ("reason", models.CharField(max_length=300, blank=True)),
            ("decided_at", models.DateTimeField(null=True)),
        ],
        options={"constraints": [
            models.UniqueConstraint(fields=["hospital", "kind", "reference"], name="bil_release_unique"),
            models.CheckConstraint(condition=~Q(maker=models.F("reviewer")), name="bil_release_independent"),
        ]},
    )]
