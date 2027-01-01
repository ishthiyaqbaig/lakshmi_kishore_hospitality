import json as _com_json
import os
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

BASE_DIR = Path(__file__).resolve().parent.parent.parent
REPO_ROOT = BASE_DIR.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "insecure-dev-placeholder-set-in-env")
DEBUG = os.environ.get("DJANGO_DEBUG", "false").lower() == "true"
# The fixed-OTP patient registration route exists only for explicitly opted-in
# local demonstrations.  It must never be available in a deployed API, even if
# an environment variable is set accidentally.
NEXTCARE_ENVIRONMENT = os.environ.get("NEXTCARE_ENVIRONMENT", "production").lower()
NEXTCARE_ENABLE_DEMO_AUTH_FLOWS = (
    DEBUG
    and NEXTCARE_ENVIRONMENT in {"local", "development", "test"}
    and os.environ.get("NEXTCARE_ENABLE_DEMO_AUTH_FLOWS", "false").lower() == "true"
)
# Emergency clinical access is opt-in at deployment.  It remains unavailable
# until hospital security/governance explicitly enables it in a reviewed config.
NEXTCARE_ENABLE_BREAK_GLASS = (
    os.environ.get("NEXTCARE_ENABLE_BREAK_GLASS", "false").strip().lower()
    in {"1", "true", "yes", "on"}
)

# Separate, default-off gate for independently approved administrative oversight.
NEXTCARE_ENABLE_BREAK_GLASS_ADMIN_ACCESS = (
    os.environ.get("NEXTCARE_ENABLE_BREAK_GLASS_ADMIN_ACCESS", "false").strip().lower()
    in {"1", "true", "yes", "on"}
)

ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
    if h.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party
    "corsheaders",
    "rest_framework",
    "drf_spectacular",
    "channels",
    # NextCare foundational apps
    "apps.common",
    "apps.administration",
    "apps.iam",
    "apps.audit",
    "apps.integration",
    "apps.billing",
    "apps.payments",
    # NextCare clinical HMS apps (Developer B)
    "apps.patients",
    "apps.appointments",
    "apps.opd",
    "apps.beds.apps.BedsConfig",
    "apps.ipd.apps.IpdConfig",
    "apps.emergency.apps.EmergencyConfig",
    "apps.operation_theatre.apps.OperationTheatreConfig",
    "apps.icu.apps.IcuConfig",
    "apps.maternity.apps.MaternityConfig",
    "apps.website.apps.WebsiteConfig",
    "apps.medical_records.apps.MedicalRecordsConfig",
    "apps.mortuary.apps.MortuaryConfig",
    "apps.rural_healthcare.apps.RuralHealthcareConfig",
    "apps.telemedicine.apps.TelemedicineConfig",
    "apps.insurance.apps.InsuranceConfig",
    "apps.government_schemes.apps.GovernmentSchemesConfig",
    "apps.quality.apps.QualityConfig",
    "apps.reporting.apps.ReportingConfig",
    "apps.inventory.apps.InventoryConfig",
    "apps.procurement.apps.ProcurementConfig",
    # NextCare clinical EMR (B5)
    "apps.emr",
    # NextCare clinical nursing (A5)
    "apps.nursing",
    # NextCare clinical prescriptions (A6)
    "apps.prescriptions",
    # NextCare persistent notifications (V3 shared backend)
    "apps.notifications",
    "apps.laboratory.apps.LaboratoryConfig",
    "apps.radiology.apps.RadiologyConfig",
    "apps.blood_bank",
    # NextCare Human Resource Management (FR-HR)
    "apps.hr",
    # NextCare Attendance and Shift Management (FR-ATT)
    "apps.attendance",
    # NextCare Housekeeping and Laundry Management (FR-HSK)
    "apps.housekeeping",
    # NextCare Central Sterile Services Department (FR-CSSD)
    "apps.cssd",
    # NextCare Payroll Management (FR-PRL)
    "apps.payroll",
    # NextCare Asset & Equipment Management (FR-AST)
    "apps.assets",
    # Finance general ledger and accounting boundary (FR-FIN)
    "apps.finance.apps.FinanceConfig",
    # NextCare Dietary & Kitchen Management (FR-DIE)
    "apps.dietary",
    # NextCare Ambulance Management (FR-AMB)
    "apps.ambulance",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.common.middleware.RequestIDMiddleware",
    "apps.iam.session_middleware.SessionDeadlineMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

def _database_config() -> dict:
    """Prefer DATABASE_URL (Neon and other managed PostgreSQL providers)."""
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("POSTGRES_DB", "nextcare_dev"),
            "USER": os.environ.get("POSTGRES_USER", "nextcare_dev"),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
            "HOST": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
            "PORT": os.environ.get("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": 60,
            "OPTIONS": {"connect_timeout": 5},
        }

    parsed = urlparse(database_url)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname:
        raise ValueError("DATABASE_URL must be a valid PostgreSQL URL.")
    options = {"connect_timeout": 5}
    sslmode = parse_qs(parsed.query).get("sslmode", [None])[0]
    if sslmode:
        options["sslmode"] = sslmode
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parsed.path.lstrip("/")),
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname,
        "PORT": str(parsed.port or 5432),
        "CONN_MAX_AGE": 60,
        "OPTIONS": options,
    }


# PostgreSQL only (never substitute SQLite)
DATABASES = {"default": _database_config()}

# Custom user model (review gate before initial migration)
AUTH_USER_MODEL = "iam.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    # IAM-POL-006: passphrases are supported; complexity rules are deliberately
    # avoided in favour of a meaningful minimum length and common-password checks.
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 15}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Localization & single-hospital standards
LANGUAGE_CODE = "en-us"
TIME_ZONE = os.environ.get("NEXTCARE_TIMEZONE", "Asia/Kolkata")
USE_I18N = True
USE_TZ = True

NEXTCARE_HOSPITAL_CODE = os.environ.get("NEXTCARE_HOSPITAL_CODE", "LKSH")
NEXTCARE_CURRENCY = os.environ.get("NEXTCARE_CURRENCY", "INR")
NEXTCARE_DESIGN_BASELINE = "V4"
RADIOLOGY_PACS_ADAPTER = os.environ.get("RADIOLOGY_PACS_ADAPTER", "null").strip().lower()

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
FINANCE_ATTACHMENT_SCANNER = os.environ.get("FINANCE_ATTACHMENT_SCANNER", "").strip()
FINANCE_CLAMSCAN_PATH = os.environ.get("FINANCE_CLAMSCAN_PATH", "").strip()

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Session & CSRF security
SESSION_COOKIE_NAME = "nextcare_sessionid"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False  # Read by same-origin React client to send X-CSRFToken
SESSION_EXPIRE_AT_BROWSER_CLOSE = False
SESSION_COOKIE_AGE = 28800  # 8 hours
# IAM-POL-011. The tracked session is authoritative: these values are also
# enforced by NextCareSessionAuthentication so an active browser cookie cannot
# outlive an idle security session.
NEXTCARE_STAFF_SESSION_MAX_AGE_SECONDS = 8 * 60 * 60
NEXTCARE_PATIENT_SESSION_MAX_AGE_SECONDS = 12 * 60 * 60
NEXTCARE_STAFF_SESSION_IDLE_SECONDS = 15 * 60
NEXTCARE_PATIENT_SESSION_IDLE_SECONDS = 30 * 60

# Password recovery remains fail-closed until a delivery channel is explicitly
# enabled.  SMTP is delegated to Django's standard email configuration.  SMS is
# an approved deployment adapter exposed as a dotted callable path; no vendor
# credentials or test OTPs belong in the application source.
NEXTCARE_FRONTEND_BASE_URL = os.environ.get("NEXTCARE_FRONTEND_BASE_URL", "").strip()
NEXTCARE_PASSWORD_RECOVERY_EMAIL_ENABLED = (
    os.environ.get("NEXTCARE_PASSWORD_RECOVERY_EMAIL_ENABLED", "false").lower() == "true"
)
NEXTCARE_PASSWORD_RECOVERY_SMS_SENDER = os.environ.get(
    "NEXTCARE_PASSWORD_RECOVERY_SMS_SENDER", ""
).strip()
NEXTCARE_PATIENT_RESTRICTED_GRANT_ACTOR_USERNAME = os.environ.get(
    "NEXTCARE_PATIENT_RESTRICTED_GRANT_ACTOR_USERNAME", ""
).strip()
# ENR-07A approval and activation are explicit deployment configuration. The
# built-in adapter implements the approved verifier role/permission boundary;
# a non-empty policy version must still be supplied by the deployment.
PATIENT_ENROLLMENT_POLICY_PROVIDER = (
    os.environ.get(
        "NEXTCARE_PATIENT_ENROLLMENT_POLICY_PROVIDER",
        "apps.patients.enrollment_services.ApprovedHospitalEnrollmentPolicy",
    ).strip()
    or None
)
PATIENT_ENROLLMENT_POLICY_APPROVED = os.environ.get(
    "NEXTCARE_PATIENT_ENROLLMENT_POLICY_APPROVED", "false"
).strip().lower() in {"1", "true", "yes", "on"}
PATIENT_ENROLLMENT_POLICY_VERSION = os.environ.get(
    "NEXTCARE_PATIENT_ENROLLMENT_POLICY_VERSION", ""
).strip()
PATIENT_FINAL_LINKAGE_ENABLED = os.environ.get(
    "NEXTCARE_PATIENT_FINAL_LINKAGE_ENABLED", "false"
).strip().lower() in {"1", "true", "yes", "on"}
PATIENT_FINAL_LINKAGE_IAM_TRANSITION_PROVIDER = (
    os.environ.get(
        "NEXTCARE_PATIENT_FINAL_LINKAGE_IAM_TRANSITION_PROVIDER",
        "apps.patients.enrollment_services.CanonicalIamPatientGrantTransition",
    ).strip()
    or None
)
NEXTCARE_PATIENT_PORTAL_ACTIVATION_CREDENTIAL_TTL_SECONDS = int(
    os.environ.get("NEXTCARE_PATIENT_PORTAL_ACTIVATION_CREDENTIAL_TTL_SECONDS", "0")
)
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "")
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "true").lower() == "true"
EMAIL_USE_SSL = os.environ.get("EMAIL_USE_SSL", "false").lower() == "true"
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", "15"))

CORS_ALLOW_CREDENTIALS = True
CORS_EXPOSE_HEADERS = ["X-NextCare-Session-Deadline", "X-Request-ID"]
CORS_ALLOWED_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "CORS_ALLOWED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080,http://127.0.0.1:8080",
    ).split(",")
    if o.strip()
]
CSRF_TRUSTED_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "CSRF_TRUSTED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080,http://127.0.0.1:8080",
    ).split(",")
    if o.strip()
]

# Django REST Framework
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.iam.authentication.NextCareSessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_SCHEMA_CLASS": "apps.common.schema.NextCareAutoSchema",
    "EXCEPTION_HANDLER": "apps.common.exceptions.nextcare_exception_handler",
    "DEFAULT_PAGINATION_CLASS": "apps.common.pagination.NextCarePageNumberPagination",
    "PAGE_SIZE": 20,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "NextCare Hospital Management & ERP API",
    "DESCRIPTION": (
        "Centralized modular monolith API for Lakshmi Kishore Super Speciality Hospital "
        "(NextCare V4 baseline, INR, Asia/Kolkata)."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "ENUM_NAME_OVERRIDES": {
        "FinanceExpenseAuthorityRequestStatusEnum": "apps.finance.models.FinanceExpenseAuthorityRequestStatus",
        "BillingChargeStatusEnum": "apps.billing.models.BillingChargeStatus",
        "BillingInvoiceStatusEnum": "apps.billing.models.InvoiceStatus",
        "ImagingPriorityEnum": "apps.radiology.models.ImagingPriority",
        "ImagingOrderStatusEnum": "apps.radiology.models.ImagingOrderStatus",
        "ImagingReportStatusEnum": "apps.radiology.models.ImagingReportStatus",
        "PaymentMethodEnum": "apps.payments.models.PaymentMethod",
        "PaymentStatusEnum": "apps.payments.models.PaymentStatus",
        "RefundStatusEnum": "apps.payments.models.RefundStatus",
        "AppointmentStatusEnum": "apps.appointments.models.AppointmentStatus",
        "AppointmentVisitTypeEnum": "apps.appointments.models.VisitType",
        "AppointmentBookingSourceEnum": "apps.appointments.models.BookingSource",
        "EncounterStatusEnum": "apps.opd.models.EncounterStatus",
        "ConsultationServiceSnapshotStatusEnum": "apps.opd.models.ConsultationServiceSnapshotStatus",
        "EmrAllergyStatusEnum": "apps.emr.models.AllergyStatus",
        "EmrDiagnosisTypeEnum": "apps.emr.models.DiagnosisType",
        "EmrDiagnosisStatusEnum": "apps.emr.models.DiagnosisStatus",
        "EmrNoteTypeEnum": "apps.emr.models.NoteType",
        "EmrNoteStatusEnum": "apps.emr.models.NoteStatus",
        "EmrNoteVersionApprovalStatusEnum": "apps.emr.models.NoteVersionApprovalStatus",
        "QueueTokenStatusEnum": "apps.appointments.models.QueueTokenStatus",
        "LabOrderStatusEnum": "apps.laboratory.models.LabOrderStatus",
        "LabSampleStatusEnum": "apps.laboratory.models.LabSampleStatus",
        "LabResultStatusEnum": "apps.laboratory.models.LabResultStatus",
        "LabResultApprovalDecisionEnum": "apps.laboratory.models.LabResultApproval.Decision",
        "LabReportApprovalDecisionEnum": "apps.laboratory.models.LabReportApproval.Decision",
        "LabReportStatusEnum": "apps.laboratory.models.LabReportStatus",
        "NursingAssessmentStatusEnum": "apps.nursing.models.NursingAssessmentStatus",
        "NursingAssessmentTypeEnum": "apps.nursing.models.AssessmentType",
        "PrescriptionStatusEnum": "apps.prescriptions.models.PrescriptionStatus",
        "MedicineDosageFormEnum": "apps.prescriptions.models.MedicineDosageForm",
        "PrescriptionDurationUnitEnum": "apps.prescriptions.models.PrescriptionDurationUnit",
        "NotificationPriorityEnum": "apps.notifications.models.NotificationPriority",
        "IpdProgressNoteTypeEnum": "apps.ipd.models.IpdProgressNoteType",
        "InpatientOrderPriorityEnum": "apps.ipd.models.InpatientOrderPriority",
        "InpatientOrderStatusEnum": "apps.ipd.models.InpatientOrderStatus",
        "FinanceDraftStatusEnum": "apps.finance.models.FinanceReceiptVoucherStatus",
        "FinanceVoucherStatusEnum": "apps.finance.models.FinanceVoucherStatus",
        "FinanceExpenseAuthorityActionEnum": "apps.finance.models.FinanceExpenseAuthorityAction",
        "BreakGlassEndedStatusEnum": (("ended", "ended"),),
        "BreakGlassReviewOutcomeEnum": (
            ("valid", "valid"),
            ("clarification_required", "clarification_required"),
            ("policy_violation", "policy_violation"),
            ("security_incident", "security_incident"),
            ("escalated", "escalated"),
        ),
        "BreakGlassGrantStatusEnum": (
            ("active", "active"),
            ("ended", "ended"),
            ("expired", "expired"),
            ("revoked", "revoked"),
        ),
        "MaternityEpisodeUpdateStatusEnum": (
            ("antenatal_admitted", "Antenatal Admitted"),
            ("in_labour", "In Labour / Delivery Room"),
            ("delivered_postnatal", "Delivered / Postnatal Care"),
        ),
        "OpdReferralAcknowledgementStatusEnum": (
            ("accepted", "accepted"),
            ("completed", "completed"),
        ),
        "OpdAdmissionRecommendationStatusEnum": "apps.opd.models.AdmissionRecommendationStatus",
        "IpdProgressNoteStatusEnum": (
            ("in_progress", "in_progress"),
            ("completed", "completed"),
            ("cancelled", "cancelled"),
        ),
        "RadiologyPreparationStatusEnum": (
            ("pending", "pending"),
            ("complete", "complete"),
            ("not_required", "not_required"),
        ),
        "MortuaryStorageStatusEnum": "apps.mortuary.models.StorageUnitStatus",
        "CareSettingEnum": "apps.nursing.models.CareSetting",
        "CarePlanStatusEnum": "apps.nursing.models.CarePlanStatus",
        "CareTaskStatusEnum": "apps.nursing.models.CareTaskStatus",
        "MarAdministrationStatusEnum": "apps.nursing.models.MarAdministrationStatus",
        "ShiftHandoverStatusEnum": "apps.nursing.models.ShiftHandoverStatus",
        "SeniorApprovalStatusEnum": "apps.nursing.models.SeniorApprovalStatus",
        "ErArrivalModeEnum": "apps.emergency.models.ErArrivalMode",
        "ErTriageCategoryEnum": "apps.emergency.models.ErTriageCategory",
        "ErVisitStatusEnum": "apps.emergency.models.ErVisitStatus",
        "ErReconciliationStatusEnum": "apps.emergency.models.ErReconciliationStatus",
        "ErReconciliationModeEnum": "apps.emergency.models.ErReconciliationMode",
        "ErReconciliationDecisionStatusEnum": "apps.emergency.models.ErReconciliationDecisionStatus",
        "ErStatOrderTypeEnum": "apps.emergency.models.ErStatOrderType",
        "ErBillingExceptionTypeEnum": "apps.emergency.models.ErBillingExceptionType",
        "ErBillingExceptionStatusEnum": "apps.emergency.models.ErBillingExceptionStatus",
        "ErDispositionTypeEnum": "apps.emergency.models.ErDispositionType",
        "BedRoomTypeEnum": "apps.beds.models.RoomType",
        "OpdReferralUrgencyEnum": "apps.opd.models.ReferralUrgency",
        "OtRoomTypeEnum": "apps.operation_theatre.models.OtRoomType",
        "OtRoomStatusEnum": "apps.operation_theatre.models.OtRoomStatus",
        "OtRoomUpdateStatusEnum": (
            ("available", "available"),
            ("cleaning_required", "cleaning_required"),
            ("out_of_service", "out_of_service"),
        ),
        "OtChecklistPhaseEnum": (
            ("sign_in", "sign_in"),
            ("time_out", "time_out"),
            ("sign_out", "sign_out"),
        ),
        "OtUrgencyEnum": "apps.operation_theatre.models.OtUrgency",
        "OtLateralityEnum": "apps.operation_theatre.models.OtLaterality",
        "OtSurgeryStatusEnum": "apps.operation_theatre.models.OtSurgeryStatus",
        "OtTeamRoleEnum": "apps.operation_theatre.models.OtTeamRole",
        "AsaClassificationEnum": "apps.operation_theatre.models.AsaClassification",
        "PreopFitnessStatusEnum": "apps.operation_theatre.models.PreopFitnessStatus",
        "SterileBatchValidationStatusEnum": "apps.operation_theatre.models.SterileBatchValidationStatus",
        "AnaesthesiaTypeEnum": "apps.operation_theatre.models.AnaesthesiaType",
        "PostopDispositionEnum": "apps.operation_theatre.models.PostopDisposition",
        "IcuAdmissionSourceEnum": "apps.icu.models.IcuAdmissionSource",
        "IcuAcuityLevelEnum": "apps.icu.models.IcuAcuityLevel",
        "IcuStayStatusEnum": "apps.icu.models.IcuStayStatus",
        "OxygenDeliveryModeEnum": "apps.icu.models.OxygenDeliveryMode",
        "IcuDeviceTypeEnum": "apps.icu.models.IcuDeviceType",
        "IcuDeviceEntryModeEnum": "apps.icu.models.IcuDeviceEntryMode",
        "IcuNoteTypeEnum": "apps.icu.models.IcuNoteType",
        "IcuEscalationTriggerSourceEnum": "apps.icu.models.IcuEscalationTriggerSource",
        "IcuEscalationSeverityEnum": "apps.icu.models.IcuEscalationSeverity",
        "IcuEscalationStatusEnum": "apps.icu.models.IcuEscalationStatus",
        "IcuStayTransitionStatusEnum": (
            ("admitted", "admitted"),
            ("stabilized", "stabilized"),
            ("step_down_planned", "step_down_planned"),
        ),
        "IcuDischargeOutcomeEnum": (
            ("discharged", "discharged"),
            ("referred_out", "referred_out"),
            ("lama", "lama"),
            ("expired", "expired"),
        ),
        "IcuTransferModeEnum": (
            ("icu_bed_transfer", "icu_bed_transfer"),
            ("step_down_ward", "step_down_ward"),
        ),
        "ApproveRejectDecisionEnum": (("approve", "approve"), ("reject", "reject")),
        "PreferredLanguageEnum": "apps.patients.models.PreferredLanguage",
        "PortalDelegationRelationshipEnum": "apps.patients.models.PortalDelegationRelationship",
        "PortalDelegationVerificationStatusEnum": "apps.patients.models.PortalDelegationVerificationStatus",
        "PortalDelegationStatusEnum": "apps.patients.models.PortalDelegationStatus",
        "RescheduleRequestStatusEnum": "apps.patients.models.RescheduleRequestStatus",
        "PortalFeedbackCategoryEnum": "apps.patients.models.PortalFeedbackCategory",
        "IoCategoryEnum": "apps.nursing.models.IoCategory",
        "MaternityRiskCategoryEnum": "apps.maternity.models.MaternityRiskCategory",
        "MaternityEpisodeStatusEnum": "apps.maternity.models.MaternityEpisodeStatus",
        "MaternityEpisodeTransitionStatusEnum": (
            ("antenatal_admitted", "antenatal_admitted"),
            ("in_labour", "in_labour"),
            ("delivered_postnatal", "delivered_postnatal"),
        ),
        "MaternalRhStatusEnum": "apps.maternity.models.MaternalRhStatus",
        "LabourOnsetTypeEnum": "apps.maternity.models.LabourOnsetType",
        "DeliveryModeEnum": "apps.maternity.models.DeliveryMode",
        "MaternalDeliveryOutcomeEnum": "apps.maternity.models.MaternalDeliveryOutcome",
        "NewbornDeliveryOutcomeEnum": "apps.maternity.models.NewbornDeliveryOutcome",
        "NewbornCareStatusEnum": "apps.maternity.models.NewbornCareStatus",
        "NewbornFeedingMethodEnum": "apps.maternity.models.NewbornFeedingMethod",
        "PostnatalSubjectTypeEnum": "apps.maternity.models.PostnatalSubjectType",
        "MaternityBloodIndicationEnum": "apps.maternity.models.MaternityBloodIndication",
        "BloodGroupEnum": "apps.patients.models.BloodGroup",
        "BloodRequestPriorityEnum": (("routine", "routine"), ("urgent", "urgent")),
        "WebsiteContentStatusEnum": "apps.website.models.WebsiteContentStatus",
        "WebsiteSettingsStatusEnum": (
            ("draft", "Draft"),
            ("published", "Published"),
        ),
        "WebsitePageTypeEnum": "apps.website.models.WebsitePageType",
        "WebsiteEnquiryTypeEnum": "apps.website.models.EnquiryType",
        "WebsiteEnquiryStatusEnum": "apps.website.models.EnquiryStatus",
        "WebsiteAppointmentRequestStatusEnum": "apps.website.models.PublicAppointmentRequestStatus",
        "WebsiteAppointmentDecisionEnum": (
            ("contacted", "Contacted"),
            ("converted", "Converted"),
            ("rejected", "Rejected"),
            ("cancelled", "Cancelled"),
        ),
        "WebsitePublishActionEnum": (
            ("publish", "publish"),
            ("unpublish", "unpublish"),
            ("archive", "archive"),
        ),
        "FinanceAccountTypeEnum": "apps.finance.models.AccountType",
        "FinanceAccountNormalBalanceEnum": "apps.finance.models.AccountNormalBalance",
        "FinanceFinancialPeriodStatusEnum": "apps.finance.models.FinancialPeriodStatus",
        "FinanceBankStatementStatusEnum": "apps.finance.models.BankStatementStatus",
        "FinanceAttachmentStatusEnum": "apps.finance.models.FinanceAttachmentStatus",
        "FinanceJournalEntryStatusEnum": "apps.finance.models.JournalEntryStatus",
        "MrdRecordSourceTypeEnum": "apps.medical_records.models.MrdRecordSourceType",
        "MrdRecordStatusEnum": "apps.medical_records.models.MrdRecordStatus",
        "MrdCompletenessStatusEnum": "apps.medical_records.models.MrdCompletenessStatus",
        "MrdDischargeTrackingStatusEnum": "apps.medical_records.models.DischargeTrackingStatus",
        "MrdDocumentCategoryEnum": "apps.medical_records.models.MrdDocumentCategory",
        "MrdDocumentStorageStatusEnum": "apps.medical_records.models.MrdDocumentStorageStatus",
        "MrdRequestPurposeEnum": "apps.medical_records.models.MrdRequestPurpose",
        "MrdRequestScopeEnum": "apps.medical_records.models.MrdRequestScope",
        "MrdRequestStatusEnum": "apps.medical_records.models.MrdRequestStatus",
        "MrdCompletenessDecisionEnum": "apps.medical_records.models.MrdCompletenessDecision",
        "MrdAccessTypeEnum": "apps.medical_records.models.MrdAccessType",
        "MrdMortuaryClearanceStatusEnum": "apps.medical_records.models.MrdMortuaryClearanceStatus",
        "MrdRetentionActionEnum": (
            ("assign_policy", "Assign Policy"),
            ("set_legal_hold", "Set Legal Hold"),
            ("release_legal_hold", "Release Legal Hold"),
            ("archive", "Archive"),
        ),
        "MrdMortuaryDecisionEnum": (
            ("clear", "clear"),
            ("block", "block"),
            ("revoke", "revoke"),
        ),
        "RuralHealthCampStatusEnum": "apps.rural_healthcare.models.HealthCampStatus",
        "ActiveCompletedCancelledStatusEnum": (
            ("active", "Active"),
            ("completed", "Completed"),
            ("cancelled", "Cancelled"),
        ),
        "RuralReferralStatusEnum": "apps.rural_healthcare.models.RuralReferralStatus",
        "RuralConcessionCategoryEnum": "apps.rural_healthcare.models.ConcessionCategory",
        "RuralConcessionVerificationStatusEnum": "apps.rural_healthcare.models.ConcessionVerificationStatus",
        "RuralConcessionReviewStatusEnum": (
            ("documented_pending_billing", "documented_pending_billing"),
            ("rejected", "rejected"),
            ("verified_external_gov", "verified_external_gov"),
        ),
        "RuralTelemedicineAssistStatusEnum": "apps.rural_healthcare.models.TelemedicineAssistStatus",
        "RuralDowntimeBatchStatusEnum": "apps.rural_healthcare.models.DowntimeBatchStatus",
        "RuralDowntimeItemTypeEnum": "apps.rural_healthcare.models.DowntimeItemType",
        "RuralDowntimeItemStatusEnum": "apps.rural_healthcare.models.DowntimeItemStatus",
        "RuralDowntimeReconcileActionEnum": (
            ("link_existing_patient", "Link Existing Patient"),
            ("create_distinct_patient", "Create Distinct Patient"),
            ("reject_duplicate", "Reject Duplicate"),
        ),
        "TelBookingModeEnum": "apps.telemedicine.models.TelemedicineBookingMode",
        "TelModalityEnum": "apps.telemedicine.models.TelemedicineModality",
        "TelConsultationStatusEnum": "apps.telemedicine.models.TelemedicineConsultationStatus",
        "TelParticipantRoleEnum": "apps.telemedicine.models.TelemedicineParticipantRole",
        "TelConsentCaptureTypeEnum": (
            ("telemedicine", "Telemedicine Video Consultation"),
            ("telemedicine_assisted", "Assisted Telemedicine Consultation"),
        ),
        "TelFollowUpPlanStatusEnum": "apps.opd.models.FollowUpPlanStatus",
        "TelPatientConsentStatusEnum": "apps.patients.models.ConsentStatus",
        "InsInsurerTypeEnum": "apps.insurance.models.InsurerType",
        "InsPolicyHolderRelationshipEnum": "apps.insurance.models.PolicyHolderRelationship",
        "InsPolicyStatusEnum": "apps.insurance.models.PolicyStatus",
        "InsEligibilityVerificationModeEnum": "apps.insurance.models.EligibilityVerificationMode",
        "InsEligibilityStatusEnum": "apps.insurance.models.EligibilityStatus",
        "InsPreAuthStatusEnum": "apps.insurance.models.PreAuthStatus",
        "InsClaimStatusEnum": "apps.insurance.models.ClaimStatus",
        "InsClaimDocumentCategoryEnum": "apps.insurance.models.ClaimDocumentCategory",
        "InsSettlementFinancePostingStatusEnum": "apps.insurance.models.SettlementFinancePostingStatus",
        "InsPreAuthDecisionEnum": (
            ("query_raised", "Query Raised"),
            ("approved", "Approved"),
            ("partially_approved", "Partially Approved"),
            ("rejected", "Rejected"),
            ("cancelled", "Cancelled"),
        ),
        "InsClaimReviewDecisionEnum": (
            ("under_review", "Under Review"),
            ("query_raised", "Query Raised"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
        ),
        "GovSchemeCategoryEnum": "apps.government_schemes.models.GovSchemeCategory",
        "GovBeneficiaryVerificationStatusEnum": "apps.government_schemes.models.GovBeneficiaryVerificationStatus",
        "GovClaimDocumentCategoryEnum": "apps.government_schemes.models.GovClaimDocumentCategory",
        "ComChannelEnum": "apps.notifications.models.CommunicationChannel",
        "ComTemplateLanguageEnum": "apps.notifications.models.TemplateLanguage",
        "ComDeliveryStatusEnum": "apps.notifications.models.DeliveryStatus",
        "ComEventTypeEnum": "apps.notifications.services.APPROVED_NOTIFICATION_EVENT_TYPE_CHOICES",
        "QltDomainTypeEnum": "apps.quality.models.QualityDomainType",
        "QltSeverityEnum": "apps.quality.models.QualitySeverity",
        "QltGrievanceStatusEnum": "apps.quality.models.GrievanceStatus",
        "QltGrievanceSourceChannelEnum": "apps.quality.models.GrievanceSourceChannel",
        "QltIncidentDomainEnum": "apps.quality.models.IncidentDomain",
        "QltIncidentStatusEnum": "apps.quality.models.IncidentStatus",
        "QltInfectionTypeEnum": "apps.quality.models.InfectionType",
        "QltInfectionStatusEnum": "apps.quality.models.InfectionControlStatus",
        "QltCapaActionTypeEnum": "apps.quality.models.CapaActionType",
        "QltCapaStatusEnum": "apps.quality.models.CapaStatus",
        "QltAuditChecklistStatusEnum": "apps.quality.models.AuditChecklistStatus",
        "QltPendingExternalModuleEnum": "apps.quality.models.PendingExternalModule",
        "RptReportKeyEnum": "apps.reporting.models.ReportKey",
        "RptExportFormatEnum": "apps.reporting.models.ReportFormat",
        "RptSourceStatusEnum": "apps.reporting.models.ReportSourceStatus",
        "InvStoreTypeEnum": "apps.inventory.models.StoreType",
        "InvStockBatchStatusEnum": "apps.inventory.models.StockBatchStatus",
        "InvStockMovementTypeEnum": "apps.inventory.models.StockMovementType",
        "InvReservationStatusEnum": "apps.inventory.models.ReservationStatus",
        "InvIssueRequestStatusEnum": "apps.inventory.models.IssueRequestStatus",
        "InvIssueRequestPriorityEnum": "apps.inventory.models.IssueRequestPriority",
        "InvReturnSourceEnum": "apps.inventory.models.ReturnSource",
        "InvReturnDispositionEnum": "apps.inventory.models.ReturnDisposition",
        "InvVerificationStatusEnum": "apps.inventory.models.VerificationStatus",
        "InvAdjustmentTypeEnum": "apps.inventory.models.AdjustmentType",
        "InvAdjustmentStatusEnum": "apps.inventory.models.AdjustmentStatus",
        "ProRequisitionStatusEnum": "apps.procurement.models.RequisitionStatus",
        "ProRfqStatusEnum": "apps.procurement.models.RfqStatus",
        "ProPurchaseOrderStatusEnum": "apps.procurement.models.PurchaseOrderStatus",
        "ProReceiptStatusEnum": "apps.procurement.models.ReceiptStatus",
        "ProReceiptInspectionStatusEnum": "apps.procurement.models.ReceiptInspectionStatus",
        "ProPurchaseReturnStatusEnum": "apps.procurement.models.PurchaseReturnStatus",
        "ProReturnConditionSourceEnum": "apps.procurement.models.ReturnConditionSource",
        "ProSupplierInvoiceMatchStatusEnum": "apps.procurement.models.SupplierInvoiceMatchStatus",
        "ProApHandoffStatusEnum": "apps.procurement.models.ApHandoffStatus",
        "HrGenderEnum": "apps.hr.models.Gender",
        "HrDesignationCategoryEnum": "apps.hr.models.DesignationCategory",
        "HrEmploymentStatusEnum": "apps.hr.models.EmploymentStatus",
        "HrDocumentClassificationEnum": "apps.hr.models.DocumentClassification",
        "HrRecruitmentStatusEnum": "apps.hr.models.RecruitmentStatus",
        "HrOnboardingStatusEnum": "apps.hr.models.OnboardingStatus",
        "HrQualificationTypeEnum": "apps.hr.models.QualificationType",
        "HrVerificationStatusEnum": "apps.hr.models.VerificationStatus",
        "HrLifecycleEventTypeEnum": "apps.hr.models.LifecycleEventType",
        "HrLeaveTypeEnum": "apps.hr.models.LeaveType",
        "HrLeaveRecordStatusEnum": "apps.hr.models.LeaveRecordStatus",
        "HrTrainingStatusEnum": "apps.hr.models.TrainingStatus",
        "HrPerformanceReviewStatusEnum": "apps.hr.models.PerformanceReviewStatus",
        "AttShiftAssignmentStatusEnum": "apps.attendance.models.ShiftAssignmentStatus",
        "AttHolidayTypeEnum": "apps.attendance.models.HolidayType",
        "AttAttendanceStatusEnum": "apps.attendance.models.AttendanceStatus",
        "AttAttendanceSourceEnum": "apps.attendance.models.AttendanceSource",
        "AttGeofenceStatusEnum": "apps.attendance.models.GeofenceStatus",
        "AttCorrectionStatusEnum": "apps.attendance.models.CorrectionStatus",
        "HskAreaTypeEnum": "apps.housekeeping.models.AreaType",
        "HskScheduleFrequencyEnum": "apps.housekeeping.models.ScheduleFrequency",
        "HskTaskSourceEnum": "apps.housekeeping.models.TaskSource",
        "HskTaskPriorityEnum": "apps.housekeeping.models.TaskPriority",
        "HskTaskStatusEnum": "apps.housekeeping.models.TaskStatus",
        "HskBedCleaningStatusEnum": "apps.housekeeping.models.BedCleaningStatus",
        "HskIncidentCategoryEnum": "apps.housekeeping.models.IncidentCategory",
        "HskIncidentStatusEnum": "apps.housekeeping.models.IncidentStatus",
        "HskLinenCategoryEnum": "apps.housekeeping.models.LinenCategory",
        "HskLinenClassificationEnum": "apps.housekeeping.models.LinenClassification",
        "HskLaundryBatchStatusEnum": "apps.housekeeping.models.LaundryBatchStatus",
        "HskLinenLossTypeEnum": "apps.housekeeping.models.LinenLossType",
        "CssdSterilizationMethodEnum": "apps.cssd.models.SterilizationMethod",
        "CssdInstrumentProcessingStatusEnum": "apps.cssd.models.InstrumentProcessingStatus",
        "CssdEquipmentStatusEnum": "apps.cssd.models.EquipmentStatus",
        "CssdReceiptConditionEnum": "apps.cssd.models.ReceiptCondition",
        "CssdReceiptStatusEnum": "apps.cssd.models.ReceiptStatus",
        "CssdDecontaminationStatusEnum": "apps.cssd.models.DecontaminationStatus",
        "CssdPackagingTypeEnum": "apps.cssd.models.PackagingType",
        "CssdAssemblyStatusEnum": "apps.cssd.models.AssemblyStatus",
        "CssdCycleStatusEnum": "apps.cssd.models.CycleStatus",
        "CssdIndicatorResultEnum": "apps.cssd.models.IndicatorResult",
        "CssdRecallStatusEnum": "apps.cssd.models.RecallStatus",
        "PrlComponentTypeEnum": "apps.payroll.models.ComponentType",
        "PrlCalculationMethodEnum": "apps.payroll.models.CalculationMethod",
        "PrlStatutoryTypeEnum": "apps.payroll.models.StatutoryType",
        "PrlTaxRegimeEnum": "apps.payroll.models.TaxRegime",
        "PrlPaymentModeEnum": "apps.payroll.models.PayrollPaymentMode",
        "PrlPeriodStatusEnum": "apps.payroll.models.PayrollPeriodStatus",
        "PrlRunStatusEnum": "apps.payroll.models.PayrollRunStatus",
        "PrlDeductionAdvanceTypeEnum": "apps.payroll.models.DeductionAdvanceType",
        "PrlPaymentStatusEnum": "apps.payroll.models.PayrollPaymentStatus",
        "PrlAccountingBatchStatusEnum": "apps.payroll.models.AccountingBatchStatus",
        "AstAcquisitionSourceEnum": "apps.assets.models.AcquisitionSource",
        "AstAssetStatusEnum": "apps.assets.models.AssetStatus",
        "AstAssetConditionEnum": "apps.assets.models.AssetCondition",
        "AstDepreciationMethodEnum": "apps.assets.models.DepreciationMethod",
        "AstTransferStatusEnum": "apps.assets.models.TransferStatus",
        "AstMaintenanceFrequencyEnum": "apps.assets.models.MaintenanceFrequency",
        "AstMaintenanceTypeEnum": "apps.assets.models.MaintenanceType",
        "AstMaintenancePriorityEnum": "apps.assets.models.MaintenancePriority",
        "AstBreakdownStatusEnum": "apps.assets.models.BreakdownStatus",
        "AstWorkOrderStatusEnum": "apps.assets.models.WorkOrderStatus",
        "AstCalibrationResultEnum": "apps.assets.models.CalibrationResult",
        "AstContractTypeEnum": "apps.assets.models.ContractType",
        "AstContractStatusEnum": "apps.assets.models.ContractStatus",
        "AstVerificationOutcomeEnum": "apps.assets.models.VerificationOutcome",
        "AstDisposalMethodEnum": "apps.assets.models.DisposalMethod",
        "DieOrderPriorityEnum": "apps.dietary.models.DietOrderPriority",
        "DieOrderStatusEnum": "apps.dietary.models.DietOrderStatus",
        "DieMealSlotEnum": "apps.dietary.models.MealSlot",
        "DieMealScheduleStatusEnum": "apps.dietary.models.MealScheduleStatus",
        "DieKitchenBatchStatusEnum": "apps.dietary.models.KitchenBatchStatus",
        "DieQualityInspectionResultEnum": "apps.dietary.models.QualityInspectionResult",
        "DieMealAllocationStatusEnum": "apps.dietary.models.MealAllocationStatus",
        "DieWastageReasonEnum": "apps.dietary.models.WastageReason",
        "AmbAmbulanceStatusEnum": "apps.ambulance.models.AmbulanceStatus",
        "AmbDriverDutyStatusEnum": "apps.ambulance.models.DriverDutyStatus",
        "AmbRequestSourceEnum": "apps.ambulance.models.RequestSource",
        "AmbRequestPriorityEnum": "apps.ambulance.models.RequestPriority",
        "AmbEmergencyRequestStatusEnum": "apps.ambulance.models.EmergencyRequestStatus",
        "AmbDispatchStatusEnum": "apps.ambulance.models.DispatchStatus",
        "AmbTripStatusEnum": "apps.ambulance.models.TripStatus",
        "AmbTransportReasonEnum": "apps.ambulance.models.TransportReason",
        "AmbEquipmentInspectionStatusEnum": "apps.ambulance.models.EquipmentInspectionStatus",
        "AmbExpenseTypeEnum": "apps.ambulance.models.ExpenseType",
        "AmbMaintenanceTypeEnum": "apps.ambulance.models.AmbulanceMaintenanceType",
        "AmbMaintenanceStatusEnum": "apps.ambulance.models.AmbulanceMaintenanceStatus",
        "AmbComplianceDocTypeEnum": "apps.ambulance.models.ComplianceDocumentType",
        "AmbComplianceDocStatusEnum": "apps.ambulance.models.ComplianceDocumentStatus",
    },
}

# Redis, Channels & Celery
REDIS_URL = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")
CHANNEL_LAYERS_URL = os.environ.get("CHANNEL_LAYERS_URL", "redis://127.0.0.1:6379/3")

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
    }
}

CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [CHANNEL_LAYERS_URL],
        },
    }
}

CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", "redis://127.0.0.1:6379/1")
CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", "redis://127.0.0.1:6379/2")
CELERY_TASK_DEFAULT_QUEUE = (
    os.environ.get("CELERY_TASK_DEFAULT_QUEUE", "celery").strip() or "celery"
)
CELERY_TIMEZONE = TIME_ZONE
CELERY_ENABLE_UTC = True
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_RESULT_SERIALIZER = "json"
CELERY_TASK_TRACK_STARTED = True
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_BROKER_TRANSPORT_OPTIONS = {
    "socket_connect_timeout": 1,
    "socket_timeout": 2,
}
CELERY_RESULT_BACKEND_TRANSPORT_OPTIONS = {
    "socket_connect_timeout": 1,
    "socket_timeout": 2,
}


def _positive_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
        return parsed if parsed >= 1 else default
    except ValueError:
        return default


OUTBOX_RECOVERY_INTERVAL_SECONDS = _positive_int_env(
    "NEXTCARE_OUTBOX_RECOVERY_INTERVAL_SECONDS", 30
)
OUTBOX_RECOVERY_BATCH_SIZE = _positive_int_env(
    "NEXTCARE_OUTBOX_RECOVERY_BATCH_SIZE", 50
)
CELERY_BEAT_SCHEDULE_FILENAME = (
    os.environ.get("CELERY_BEAT_SCHEDULE_FILENAME", "").strip()
    or str(BASE_DIR / "celerybeat-schedule")
)
CELERY_TASK_ROUTES = {
    "apps.billing.tasks.*": {"queue": CELERY_TASK_DEFAULT_QUEUE},
    "apps.finance.tasks.*": {"queue": CELERY_TASK_DEFAULT_QUEUE},
    "apps.audit.tasks.*": {"queue": CELERY_TASK_DEFAULT_QUEUE},
}
FR_SYS_BACKUP_STORAGE_ALIAS = os.environ.get("NEXTCARE_FR_SYS_BACKUP_STORAGE_ALIAS", "").strip()
FR_SYS_BACKUP_ENCRYPTION_KEY = os.environ.get("NEXTCARE_FR_SYS_BACKUP_ENCRYPTION_KEY", "")
FR_SYS_DOCUMENT_BACKUP_SOURCES = os.environ.get("NEXTCARE_FR_SYS_DOCUMENT_BACKUP_SOURCES", "")
FR_SYS_RESTORE_TARGETS = os.environ.get("NEXTCARE_FR_SYS_RESTORE_TARGETS", "")
FR_SYS_OPENSSL_BINARY = os.environ.get("NEXTCARE_FR_SYS_OPENSSL_BINARY", "openssl").strip()
FR_SYS_PG_DUMP_BINARY = os.environ.get("NEXTCARE_FR_SYS_PG_DUMP_BINARY", "pg_dump").strip()
FR_SYS_PG_RESTORE_BINARY = os.environ.get("NEXTCARE_FR_SYS_PG_RESTORE_BINARY", "pg_restore").strip()
FR_SYS_PSQL_BINARY = os.environ.get("NEXTCARE_FR_SYS_PSQL_BINARY", "psql").strip()
FR_SYS_BACKUP_SCHEDULER_POLL_SECONDS = _positive_int_env(
    "NEXTCARE_FR_SYS_BACKUP_SCHEDULER_POLL_SECONDS", 60
)
CELERY_BEAT_SCHEDULE = {
    "approved-completed-bed-days": {
        "task": "apps.billing.tasks.scheduled_beds",
        "schedule": 3600.0,
        "options": {"queue": CELERY_TASK_DEFAULT_QUEUE, "ignore_result": True},
    },
    "queue-approved-nursing-charges": {
        "task": "apps.billing.tasks.queue_completed_nursing",
        "schedule": float(OUTBOX_RECOVERY_INTERVAL_SECONDS),
        "kwargs": {"limit": OUTBOX_RECOVERY_BATCH_SIZE},
        "options": {"queue": CELERY_TASK_DEFAULT_QUEUE, "ignore_result": True},
    },
    "process-com-deliveries": {
        "task": "apps.notifications.tasks.process_pending_deliveries",
        "schedule": 30.0,
        "options": {"queue": CELERY_TASK_DEFAULT_QUEUE, "ignore_result": True},
    },
    "recover-pending-billing-charge-outbox": {
        "task": "apps.billing.tasks.consume_pending_charge_outbox",
        "schedule": float(OUTBOX_RECOVERY_INTERVAL_SECONDS),
        "kwargs": {"limit": OUTBOX_RECOVERY_BATCH_SIZE},
        "options": {"queue": CELERY_TASK_DEFAULT_QUEUE, "ignore_result": True},
    },
    "recover-pending-finance-settlement-outbox": {
        "task": "apps.finance.tasks.consume_pending_settlement_outbox",
        "schedule": float(OUTBOX_RECOVERY_INTERVAL_SECONDS),
        "kwargs": {"limit": OUTBOX_RECOVERY_BATCH_SIZE},
        "options": {"queue": CELERY_TASK_DEFAULT_QUEUE, "ignore_result": True},
    },
    "recover-pending-finance-inventory-outbox": {
        "task": "apps.finance.tasks.consume_pending_inventory_outbox",
        "schedule": float(OUTBOX_RECOVERY_INTERVAL_SECONDS),
        "kwargs": {"limit": OUTBOX_RECOVERY_BATCH_SIZE},
        "options": {"queue": CELERY_TASK_DEFAULT_QUEUE, "ignore_result": True},
    },
    "enqueue-due-fr-sys-backup": {
        "task": "apps.audit.tasks.enqueue_due_fr_sys_backup",
        "schedule": float(FR_SYS_BACKUP_SCHEDULER_POLL_SECONDS),
        "options": {"queue": CELERY_TASK_DEFAULT_QUEUE, "ignore_result": True},
    },
}

# Deployment-controlled evidence, never populated from invoice API input.
def _billing_configuration(name):
    import json

    data = json.loads(os.environ.get(name) or "{}")
    if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
        raise ValueError(f"{name} must contain hospital-scoped configuration objects.")
    return data


BILLING_TAX_BINDINGS = _billing_configuration("BILLING_TAX_BINDINGS")
BILLING_APPROVED_ALLOCATIONS = _billing_configuration("BILLING_APPROVED_ALLOCATIONS")

BILLING_CLINICAL_SOURCES = _billing_configuration("BILLING_CLINICAL_SOURCES")
BILLING_FINANCIAL_AUTHORITIES = _billing_configuration("BILLING_FINANCIAL_AUTHORITIES")
PAYMENT_ADVANCE_RECEIPTS = _billing_configuration("PAYMENT_ADVANCE_RECEIPTS")
BILLING_NOTE_ALLOCATIONS = _billing_configuration("BILLING_NOTE_ALLOCATIONS")

BILLING_ADVANCE_PROVIDER = os.environ.get("BILLING_ADVANCE_PROVIDER", "")

BILLING_POLICY = _billing_configuration("BILLING_POLICY")

# Opt-in read-only feeds. Keep credentials and signed payloads outside the checkout.
PAYMENT_EVIDENCE_FEEDS = _billing_configuration("PAYMENT_EVIDENCE_FEEDS")
FINANCE_PAYOUT_READER = os.environ.get("FINANCE_PAYOUT_READER", "")
FINANCE_RELEASE_FILE = os.environ.get("FINANCE_RELEASE_FILE", "")
FINANCE_BILLING_JOURNALS = _billing_configuration("FINANCE_BILLING_JOURNALS")

BILLING_RELEASE_EVIDENCE = _billing_configuration("BILLING_RELEASE_EVIDENCE")

PAYMENT_REFUND_PROVIDERS = _billing_configuration("PAYMENT_REFUND_PROVIDERS")
CELERY_BEAT_SCHEDULE["approved-advance-refunds"] = {
    "task": "apps.payments.refund_dispatch.deliver", "schedule": 60.0,
    "options": {"queue": CELERY_TASK_DEFAULT_QUEUE, "ignore_result": True},
}


FINANCE_INTAKE_SCHEDULES = _billing_configuration("FINANCE_INTAKE_SCHEDULES")
if FINANCE_INTAKE_SCHEDULES:
    CELERY_BEAT_SCHEDULE["finance-billing-intake"] = {
        "task": "apps.finance.tasks.receive_billing", "schedule": float(OUTBOX_RECOVERY_INTERVAL_SECONDS),
        "options": {"queue": CELERY_TASK_DEFAULT_QUEUE, "ignore_result": True},
    }
# FR-COM provider configuration is supplied by deployment secrets. Never expose tokens.

NEXTCARE_COM_GATEWAYS = _com_json.loads(os.environ.get("NEXTCARE_COM_GATEWAYS_JSON", "{}"))
if not isinstance(NEXTCARE_COM_GATEWAYS, dict):
    raise RuntimeError("NEXTCARE_COM_GATEWAYS_JSON must be an object")

# Scheduling offsets are explicitly configured by the hospital deployment.
NEXTCARE_COM_APPOINTMENT_LEAD_MINUTES = int(os.environ.get("NEXTCARE_COM_APPOINTMENT_LEAD_MINUTES", "0"))
# Comma-separated, hospital-approved reminder offsets. The legacy single offset remains supported.
NEXTCARE_COM_APPOINTMENT_REMINDER_MINUTES = tuple(sorted({
    int(value.strip()) for value in os.environ.get("NEXTCARE_COM_APPOINTMENT_REMINDER_MINUTES", "").split(",")
    if value.strip()
})) or ((NEXTCARE_COM_APPOINTMENT_LEAD_MINUTES,) if NEXTCARE_COM_APPOINTMENT_LEAD_MINUTES > 0 else ())
if any(value <= 0 for value in NEXTCARE_COM_APPOINTMENT_REMINDER_MINUTES):
    raise ValueError("Communication reminder offsets must be positive minutes.")

NEXTCARE_COM_FOLLOWUP_LEAD_DAYS = int(os.environ.get("NEXTCARE_COM_FOLLOWUP_LEAD_DAYS", "-1"))
NEXTCARE_COM_MAINTENANCE_LEAD_DAYS = int(os.environ.get("NEXTCARE_COM_MAINTENANCE_LEAD_DAYS", "-1"))
CELERY_BEAT_SCHEDULE["process-com-reminders"] = {
    "task": "apps.notifications.tasks.process_reminders", "schedule": 60.0,
    "options": {"queue": CELERY_TASK_DEFAULT_QUEUE, "ignore_result": True},
}

CELERY_BEAT_SCHEDULE["process-com-announcements"] = {
    "task": "apps.notifications.tasks.process_announcements", "schedule": 60.0,
    "options": {"queue": CELERY_TASK_DEFAULT_QUEUE, "ignore_result": True},
}

# Enrollment is always enforced for enrolled users. Privileged enforcement requires security-owner rollout.
NEXTCARE_MFA_ENCRYPTION_KEY = os.environ.get("NEXTCARE_MFA_ENCRYPTION_KEY", "")
NEXTCARE_MFA_ENFORCE_PRIVILEGED = os.environ.get("NEXTCARE_MFA_ENFORCE_PRIVILEGED", "").lower() == "true"
NEXTCARE_RECOVERY_WINDOW_MINUTES = _positive_int_env("NEXTCARE_RECOVERY_WINDOW_MINUTES", 15)
NEXTCARE_RECOVERY_MAX_REQUESTS = _positive_int_env("NEXTCARE_RECOVERY_MAX_REQUESTS", 3)
NEXTCARE_RECOVERY_MAX_ATTEMPTS = _positive_int_env("NEXTCARE_RECOVERY_MAX_ATTEMPTS", 5)
NEXTCARE_RECOVERY_EXPIRY_MINUTES = _positive_int_env("NEXTCARE_RECOVERY_EXPIRY_MINUTES", 15)


# Deployment-owned Unicode TrueType fonts for localized document templates.
NEXTCARE_DOCUMENT_FONTS = {
    language: os.environ.get("NEXTCARE_DOCUMENT_FONT_" + language.upper(), "")
    for language in ("te", "hi", "ur")
}

FR_SYS_BACKUP_PURGE_ENABLED = os.environ.get("NEXTCARE_FR_SYS_BACKUP_PURGE_ENABLED", "").lower() == "true"
