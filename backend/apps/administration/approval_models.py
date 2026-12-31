import uuid

from django.conf import settings
from django.db import models


class DepartmentalApprovalVersion(models.Model):
    """Immutable configuration versions referencing the domain's canonical policy."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT)
    workflow = models.CharField(max_length=80)
    version = models.PositiveIntegerField()
    procurement_policy = models.OneToOneField("procurement.ProcurementApprovalPolicy", on_delete=models.PROTECT)
    status = models.CharField(max_length=16, default="draft")
    reason = models.CharField(max_length=250)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    activated_at = models.DateTimeField(null=True)
    ended_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["hospital", "workflow", "version"], name="uq_adm_approval_version"),
            models.UniqueConstraint(fields=["hospital", "workflow"], condition=models.Q(status="active"),
                                    name="uq_adm_approval_active"),
        ]
