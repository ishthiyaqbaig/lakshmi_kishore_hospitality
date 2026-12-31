import uuid

from django.conf import settings
from django.db import models


class OperationalClosure(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT)
    department = models.ForeignKey("administration.Department", null=True, blank=True, on_delete=models.PROTECT)
    date = models.DateField()
    reason = models.CharField(max_length=250)
    active = models.BooleanField(default=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date", "id"]
        constraints = [
            models.UniqueConstraint(fields=["hospital", "date"], condition=models.Q(department__isnull=True), name="uq_hospital_closure_date"),
            models.UniqueConstraint(fields=["hospital", "department", "date"], condition=models.Q(department__isnull=False), name="uq_department_closure_date"),
        ]
