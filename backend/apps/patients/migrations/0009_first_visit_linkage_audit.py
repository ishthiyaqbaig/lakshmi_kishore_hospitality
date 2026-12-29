import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [
        ("patients", "0008_preregistration_reschedule_owner"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="firstvisitverificationrequest",
            name="linked_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="first_visit_clinical_links_completed",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="firstvisitverificationrequest",
            name="linked_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="firstvisitverificationrequest",
            name="linkage_policy_version",
            field=models.CharField(blank=True, default="", max_length=80),
        ),
        migrations.AddField(
            model_name="firstvisitverificationrequest",
            name="linkage_idempotency_key_hash",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="firstvisitverificationrequest",
            name="linkage_fingerprint",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddConstraint(
            model_name="firstvisitverificationrequest",
            constraint=models.CheckConstraint(
                condition=(
                    Q(
                        linked_by__isnull=True,
                        linked_at__isnull=True,
                        linkage_policy_version="",
                        linkage_idempotency_key_hash="",
                        linkage_fingerprint="",
                    )
                    | Q(
                        state="verified",
                        linked_by__isnull=False,
                        linked_at__isnull=False,
                        linkage_policy_version__gt="",
                        linkage_idempotency_key_hash__gt="",
                        linkage_fingerprint__gt="",
                    )
                ),
                name="ck_pat_first_visit_link_state",
            ),
        ),
    ]
