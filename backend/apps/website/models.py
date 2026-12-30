import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.administration.models import Department, HospitalProfile, ServiceCatalog
from apps.common.models import BaseUUIDModel


class NonDeletableWebsiteQuerySet(models.QuerySet):
    """Prevent bulk queryset hard-deletion on audited website records (POL-11)."""

    def delete(self):
        raise PermissionError(
            f"{self.model.__name__} records cannot be hard-deleted (POL-11 / FR-WEB)."
        )


class NonDeletableWebsiteManager(models.Manager):
    """Prevent bulk queryset hard-deletion on audited website records (POL-11)."""

    def get_queryset(self):
        return NonDeletableWebsiteQuerySet(self.model, using=self._db)

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "FR-WEB website and enquiry records cannot be hard-deleted (POL-11)."
        )


class NonDeletableWebsiteModel(BaseUUIDModel):
    objects = NonDeletableWebsiteManager()

    class Meta:
        abstract = True

    def delete(self, *args, **kwargs):
        raise PermissionError(
            f"{self.__class__.__name__} records cannot be hard-deleted (POL-11 / FR-WEB)."
        )


class WebsiteContentStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    PUBLISHED = "published", "Published"
    ARCHIVED = "archived", "Archived"


class WebsitePageType(models.TextChoices):
    LANDING = "landing", "Landing"
    ABOUT = "about", "About Hospital"
    SERVICES = "services", "Services Overview"
    PRIVACY = "privacy", "Privacy Policy"
    TERMS = "terms", "Terms of Use"
    LEGAL = "legal", "Legal / Notice"
    CUSTOM = "custom", "Custom Public Page"


class EnquiryType(models.TextChoices):
    GENERAL = "general", "General Enquiry"
    SERVICE_INFO = "service_info", "Services & Departments"
    FEEDBACK = "feedback", "Public Feedback"
    DIRECTIONS = "directions", "Location & Visiting Hours"
    CORPORATE = "corporate", "Corporate / TPA Enquiry"


class EnquiryStatus(models.TextChoices):
    NEW = "new", "New"
    IN_PROGRESS = "in_progress", "In Progress"
    RESOLVED = "resolved", "Resolved"
    CLOSED = "closed", "Closed"
    SPAM_REJECTED = "spam_rejected", "Rejected (Invalid/Spam)"


class PublicAppointmentRequestStatus(models.TextChoices):
    PENDING_REVIEW = "pending_review", "Pending Reception Review"
    CONTACTED = "contacted", "Contacted"
    CONVERTED = "converted", "Converted to Appointment"
    REJECTED = "rejected", "Rejected"
    CANCELLED = "cancelled", "Cancelled"


class WebsitePage(NonDeletableWebsiteModel):
    """Managed public CMS page with explicit publication lifecycle (FR-WEB)."""

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="website_pages",
    )
    slug = models.SlugField(max_length=80)
    page_type = models.CharField(
        max_length=24,
        choices=WebsitePageType.choices,
        default=WebsitePageType.CUSTOM,
    )
    title_en = models.CharField(max_length=200)
    title_te = models.CharField(max_length=200, blank=True, default="")
    summary_en = models.TextField(blank=True, default="")
    summary_te = models.TextField(blank=True, default="")
    hero_badge_en = models.CharField(max_length=120, blank=True, default="")
    hero_badge_te = models.CharField(max_length=120, blank=True, default="")
    hero_title_en = models.CharField(max_length=220, blank=True, default="")
    hero_title_te = models.CharField(max_length=220, blank=True, default="")
    hero_subtitle_en = models.TextField(blank=True, default="")
    hero_subtitle_te = models.TextField(blank=True, default="")
    body_sections = models.JSONField(default=list, blank=True)
    meta_title = models.CharField(max_length=200, blank=True, default="")
    meta_description = models.CharField(max_length=320, blank=True, default="")
    status = models.CharField(
        max_length=20,
        choices=WebsiteContentStatus.choices,
        default=WebsiteContentStatus.DRAFT,
        db_index=True,
    )
    is_system_page = models.BooleanField(default=False)
    show_in_nav = models.BooleanField(default=True)
    display_order = models.PositiveSmallIntegerField(default=10)
    version = models.PositiveIntegerField(default=1)
    translations = models.JSONField(default=dict, blank=True)
    draft_changes = models.JSONField(default=dict, blank=True)
    hero_image = models.ForeignKey("WebsitePublicMedia", null=True, blank=True, on_delete=models.PROTECT,
        related_name="+")
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="published_website_pages",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_website_pages",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_website_pages",
    )

    class Meta:
        db_table = "website_pages"
        ordering = ["display_order", "slug"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "slug"],
                name="uq_web_page_hospital_slug",
            ),
            models.CheckConstraint(
                condition=~Q(slug="") & ~Q(title_en=""),
                name="ck_web_page_slug_title_nonblank",
            ),
            models.CheckConstraint(
                condition=~Q(status=WebsiteContentStatus.PUBLISHED)
                | (Q(published_at__isnull=False) & Q(published_by__isnull=False)),
                name="ck_web_page_published_meta",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1),
                name="ck_web_page_version_pos",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.slug} ({self.status})"


class WebsiteServiceHighlight(NonDeletableWebsiteModel):
    """Public-facing hospital service card linked to active FR-ADM masters (FR-WEB)."""

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="website_services",
    )
    service = models.ForeignKey(
        ServiceCatalog,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="website_highlights",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="website_highlights",
    )
    slug = models.SlugField(max_length=80)
    title_en = models.CharField(max_length=180)
    title_te = models.CharField(max_length=180, blank=True, default="")
    description_en = models.TextField()
    description_te = models.TextField(blank=True, default="")
    category_label = models.CharField(max_length=80, blank=True, default="Clinical Care")
    icon_key = models.CharField(max_length=40, blank=True, default="stethoscope")
    is_featured = models.BooleanField(default=True)
    display_order = models.PositiveSmallIntegerField(default=10)
    status = models.CharField(
        max_length=20,
        choices=WebsiteContentStatus.choices,
        default=WebsiteContentStatus.DRAFT,
        db_index=True,
    )
    version = models.PositiveIntegerField(default=1)
    translations = models.JSONField(default=dict, blank=True)
    draft_changes = models.JSONField(default=dict, blank=True)
    image = models.ForeignKey("WebsitePublicMedia", null=True, blank=True, on_delete=models.PROTECT,
        related_name="+")
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="published_website_services",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_website_services",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_website_services",
    )

    class Meta:
        db_table = "website_service_highlights"
        ordering = ["display_order", "slug"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "slug"],
                name="uq_web_svc_hospital_slug",
            ),
            models.CheckConstraint(
                condition=~Q(slug="") & ~Q(title_en="") & ~Q(description_en=""),
                name="ck_web_svc_nonblank",
            ),
            models.CheckConstraint(
                condition=~Q(status=WebsiteContentStatus.PUBLISHED)
                | (Q(published_at__isnull=False) & Q(published_by__isnull=False)),
                name="ck_web_svc_published_meta",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1),
                name="ck_web_svc_version_pos",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.slug} ({self.status})"


class WebsiteSettings(NonDeletableWebsiteModel):
    """Hospital website configuration augmenting canonical FR-ADM HospitalProfile (FR-WEB)."""

    hospital = models.OneToOneField(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="website_settings",
    )
    status = models.CharField(
        max_length=20,
        choices=WebsiteContentStatus.choices,
        default=WebsiteContentStatus.DRAFT,
    )
    hero_primary_cta_label_en = models.CharField(
        max_length=80, blank=True, default="Patient Portal"
    )
    hero_primary_cta_label_te = models.CharField(
        max_length=80, blank=True, default="రోగి పోర్టల్"
    )
    hero_secondary_cta_label_en = models.CharField(
        max_length=80, blank=True, default="Explore Our Services"
    )
    hero_secondary_cta_label_te = models.CharField(
        max_length=80, blank=True, default="మా సేవలు చూడండి"
    )
    consultation_hours_en = models.CharField(max_length=200, blank=True, default="")
    consultation_hours_te = models.CharField(max_length=200, blank=True, default="")
    directions_note_en = models.TextField(blank=True, default="")
    directions_note_te = models.TextField(blank=True, default="")
    directions_url = models.URLField(blank=True, default="")
    emergency_banner_en = models.CharField(max_length=220, blank=True, default="")
    emergency_banner_te = models.CharField(max_length=220, blank=True, default="")
    copyright_text = models.CharField(
        max_length=200,
        blank=True,
        default="Lakshmi Kishore Super Speciality Hospital",
    )
    public_enquiries_enabled = models.BooleanField(default=True)
    public_appointment_requests_enabled = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    draft_changes = models.JSONField(default=dict, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="published_website_settings",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_website_settings",
    )

    class Meta:
        db_table = "website_settings"
        constraints = [
            models.CheckConstraint(
                condition=Q(version__gte=1),
                name="ck_web_settings_version_pos",
            )
        ]

    def __str__(self) -> str:
        return f"WebsiteSettings({self.hospital.hospital_code}, {self.status})"


class PublicEnquiry(NonDeletableWebsiteModel):
    """Anonymous public website enquiry / contact submission triaged by staff (FR-WEB)."""

    enquiry_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="public_enquiries",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="public_enquiries",
    )
    full_name = models.CharField(max_length=160)
    mobile_number = models.CharField(max_length=20)
    email = models.EmailField(blank=True, default="")
    enquiry_type = models.CharField(
        max_length=24,
        choices=EnquiryType.choices,
        default=EnquiryType.GENERAL,
    )
    subject = models.CharField(max_length=200)
    message = models.TextField()
    preferred_language = models.CharField(max_length=8, default="en")
    status = models.CharField(
        max_length=24,
        choices=EnquiryStatus.choices,
        default=EnquiryStatus.NEW,
        db_index=True,
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_public_enquiries",
    )
    resolution_notes = models.TextField(blank=True, default="")
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="resolved_public_enquiries",
    )
    idempotency_key = models.CharField(max_length=120, blank=True, default="")
    request_sha256 = models.CharField(max_length=64, blank=True, default="")
    correlation_id = models.UUIDField(default=uuid.uuid4, db_index=True)

    class Meta:
        db_table = "website_public_enquiries"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["hospital", "status", "created_at"], name="idx_web_enq_hosp_stat"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "idempotency_key"],
                condition=~Q(idempotency_key=""),
                name="uq_web_enquiry_hosp_idem",
            ),
            models.CheckConstraint(
                condition=~Q(full_name="") & ~Q(mobile_number="") & ~Q(subject="") & ~Q(message=""),
                name="ck_web_enquiry_nonblank",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.enquiry_number} ({self.status})"


class PublicAppointmentRequest(NonDeletableWebsiteModel):
    """Anonymous public website appointment request intake awaiting Reception confirmation (FR-WEB)."""

    request_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="public_appointment_requests",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="public_appointment_requests",
    )
    doctor = models.ForeignKey(
        "appointments.DoctorProfile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="public_appointment_requests",
    )
    requester_name = models.CharField(max_length=160)
    mobile_number = models.CharField(max_length=20)
    email = models.EmailField(blank=True, default="")
    preferred_language = models.CharField(max_length=8, default="en")
    preferred_date = models.DateField(db_index=True)
    preferred_slot_note = models.CharField(max_length=120, blank=True, default="")
    visit_reason = models.CharField(max_length=300)
    consent_to_contact = models.BooleanField(default=False)
    status = models.CharField(
        max_length=24,
        choices=PublicAppointmentRequestStatus.choices,
        default=PublicAppointmentRequestStatus.PENDING_REVIEW,
        db_index=True,
    )
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="handled_public_appointment_requests",
    )
    handled_at = models.DateTimeField(null=True, blank=True)
    handling_notes = models.CharField(max_length=300, blank=True, default="")
    converted_appointment = models.ForeignKey(
        "appointments.Appointment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="website_source_requests",
    )
    requested_at = models.DateTimeField(default=timezone.now)
    idempotency_key = models.CharField(max_length=120, blank=True, default="")
    request_sha256 = models.CharField(max_length=64, blank=True, default="")
    correlation_id = models.UUIDField(default=uuid.uuid4, db_index=True)

    class Meta:
        db_table = "website_public_appointment_requests"
        ordering = ["-requested_at", "-created_at"]
        indexes = [
            models.Index(
                fields=["hospital", "status", "preferred_date"],
                name="idx_web_apt_req_hosp_stat",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "idempotency_key"],
                condition=~Q(idempotency_key=""),
                name="uq_web_apt_req_hosp_idem",
            ),
            models.CheckConstraint(
                condition=Q(consent_to_contact=True),
                name="ck_web_apt_req_consent",
            ),
            models.CheckConstraint(
                condition=~Q(requester_name="") & ~Q(mobile_number="") & ~Q(visit_reason=""),
                name="ck_web_apt_req_nonblank",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.request_number} ({self.status})"


class WebsitePresentation(NonDeletableWebsiteModel):
    """Public presentation of a canonical master or website-wide content."""

    class Kind(models.TextChoices):
        SITE = "site", "Website and homepage"
        DEPARTMENT = "department", "Department"
        DOCTOR = "doctor", "Doctor"
        ANNOUNCEMENT = "announcement", "Public announcement"

    hospital = models.ForeignKey(HospitalProfile, on_delete=models.PROTECT)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    key = models.CharField(max_length=80)
    draft = models.JSONField(default=dict)
    published = models.JSONField(null=True, default=None)
    archived = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)
    published_at = models.DateTimeField(null=True, blank=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        null=True, blank=True, related_name="+")
    class Meta:
        db_table = "website_presentations"
        constraints = [models.UniqueConstraint(fields=["hospital", "kind", "key"], name="uq_web_presentation_key")]


class WebsitePresentationRevision(NonDeletableWebsiteModel):
    presentation = models.ForeignKey(WebsitePresentation, on_delete=models.PROTECT, related_name="revisions")
    version = models.PositiveIntegerField()
    content = models.JSONField(default=dict)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    class Meta:
        db_table = "website_presentation_revisions"
        constraints = [models.UniqueConstraint(fields=["presentation", "version"], name="uq_web_presentation_rev")]


class WebsitePublicMedia(NonDeletableWebsiteModel):
    hospital = models.ForeignKey(HospitalProfile, on_delete=models.PROTECT)
    label = models.CharField(max_length=160)
    png = models.BinaryField()
    published = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    class Meta:
        db_table = "website_public_media"


class WebsitePublicDocument(NonDeletableWebsiteModel):
    hospital = models.ForeignKey(HospitalProfile, on_delete=models.PROTECT, related_name="website_public_documents")
    label = models.CharField(max_length=160)
    pdf = models.BinaryField()
    published = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    class Meta:
        db_table = "website_public_documents"


class WebsiteContentRevision(NonDeletableWebsiteModel):
    page = models.ForeignKey(WebsitePage, null=True, blank=True, on_delete=models.PROTECT, related_name="revisions")
    service = models.ForeignKey(WebsiteServiceHighlight, null=True, blank=True, on_delete=models.PROTECT, related_name="revisions")
    version = models.PositiveIntegerField()
    content = models.JSONField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    class Meta:
        db_table = "website_content_revisions"
        constraints = [
            models.CheckConstraint(condition=(Q(page__isnull=False, service__isnull=True) |
                Q(page__isnull=True, service__isnull=False)), name="ck_web_revision_owner"),
            models.UniqueConstraint(fields=["page", "version"], name="uq_web_page_revision"),
            models.UniqueConstraint(fields=["service", "version"], name="uq_web_service_revision"),
        ]
