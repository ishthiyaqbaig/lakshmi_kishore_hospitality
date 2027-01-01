import uuid

from django.conf import settings
from django.db import models


class DocumentPresentationVersion(models.Model):
    """Append-only hospital branding and document templates."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT)
    kind = models.CharField(max_length=20)
    language = models.CharField(max_length=8, default="en")
    version = models.PositiveIntegerField()
    enabled = models.BooleanField(default=True)
    display_name = models.CharField(max_length=200, blank=True, default="")
    primary_color = models.CharField(max_length=7, default="#102D43")
    accent_color = models.CharField(max_length=7, default="#087F80")
    contact_line = models.CharField(max_length=250, blank=True, default="")
    header = models.CharField(max_length=250, blank=True, default="")
    footer = models.CharField(max_length=250, blank=True, default="")
    logo_png = models.BinaryField(null=True, blank=True, editable=False)
    reason = models.CharField(max_length=500)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "adm_document_presentation_versions"
        constraints = [models.UniqueConstraint(fields=["hospital", "kind", "language", "version"],
            name="uq_adm_presentation_version")]
        ordering = ["-version"]
