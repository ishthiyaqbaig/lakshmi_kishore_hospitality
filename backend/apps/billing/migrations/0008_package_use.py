import uuid

from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0007_billing_review"),
    ]
    operations = [migrations.CreateModel(
        name="PackageUse",
        fields=[
            ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("updated_at", models.DateTimeField(auto_now=True)),
            ("hospital", models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT)),
            ("invoice", models.ForeignKey("billing.Invoice", on_delete=models.PROTECT, related_name="package_uses")),
            ("entitlement", models.CharField(max_length=120)),
            ("released_at", models.DateTimeField(null=True)),
        ],
        options={"constraints": [models.UniqueConstraint(fields=["hospital", "entitlement"], condition=Q(released_at__isnull=True), name="bil_package_use_once")]},
    )]
