import uuid

from django.conf import settings
from django.db import models


class HospitalRolePermission(models.Model):
    """Hospital-specific override of a role's permission binding."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT)
    role = models.ForeignKey("iam.Role", on_delete=models.PROTECT)
    permission = models.ForeignKey("iam.Permission", on_delete=models.PROTECT)
    scope_type = models.CharField(max_length=30)
    enabled = models.BooleanField()
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["hospital", "role", "permission", "scope_type"],
            name="uq_iam_hospital_role_permission")]
