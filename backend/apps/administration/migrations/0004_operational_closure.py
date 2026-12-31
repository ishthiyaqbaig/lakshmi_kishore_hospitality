import uuid
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("administration", "0003_document_presentation"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.CreateModel(name="OperationalClosure", fields=[
        ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
        ("date", models.DateField()), ("reason", models.CharField(max_length=250)),
        ("active", models.BooleanField(default=True)), ("updated_at", models.DateTimeField(auto_now=True)),
        ("hospital", models.ForeignKey(to="administration.hospitalprofile", on_delete=django.db.models.deletion.PROTECT)),
        ("department", models.ForeignKey(to="administration.department", null=True, blank=True, on_delete=django.db.models.deletion.PROTECT)),
        ("updated_by", models.ForeignKey(to=settings.AUTH_USER_MODEL, on_delete=django.db.models.deletion.PROTECT)),
    ], options={"ordering": ["date", "id"], "constraints": [
        models.UniqueConstraint(fields=("hospital", "date"), condition=models.Q(department__isnull=True), name="uq_hospital_closure_date"),
        models.UniqueConstraint(fields=("hospital", "department", "date"), condition=models.Q(department__isnull=False), name="uq_department_closure_date"),
    ]})]
