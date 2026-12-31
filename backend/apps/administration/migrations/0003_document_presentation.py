import uuid
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("administration", "0002_service_catalog_departments"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.CreateModel(name="DocumentPresentationVersion", fields=[
        ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
        ("kind", models.CharField(max_length=20)), ("language", models.CharField(max_length=8, default="en")),
        ("version", models.PositiveIntegerField()), ("enabled", models.BooleanField(default=True)),
        ("display_name", models.CharField(max_length=200, blank=True, default="")),
        ("primary_color", models.CharField(max_length=7, default="#102D43")),
        ("accent_color", models.CharField(max_length=7, default="#087F80")),
        ("contact_line", models.CharField(max_length=250, blank=True, default="")),
        ("header", models.CharField(max_length=250, blank=True, default="")),
        ("footer", models.CharField(max_length=250, blank=True, default="")),
        ("logo_png", models.BinaryField(null=True, blank=True, editable=False)),
        ("reason", models.CharField(max_length=500)), ("created_at", models.DateTimeField(auto_now_add=True)),
        ("hospital", models.ForeignKey(to="administration.hospitalprofile", on_delete=django.db.models.deletion.PROTECT)),
        ("created_by", models.ForeignKey(to=settings.AUTH_USER_MODEL, on_delete=django.db.models.deletion.PROTECT)),
    ], options={"db_table": "adm_document_presentation_versions", "ordering": ["-version"],
        "constraints": [models.UniqueConstraint(fields=["hospital","kind","language","version"], name="uq_adm_presentation_version")]})]
