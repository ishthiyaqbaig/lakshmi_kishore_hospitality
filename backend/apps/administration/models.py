from decimal import Decimal

from django.db import models

from apps.common.models import BaseUUIDModel, DecoupledAuditableModel


class HospitalProfile(DecoupledAuditableModel):
    hospital_code = models.CharField(max_length=30, unique=True)
    hospital_name = models.CharField(max_length=200)
    registration_number = models.CharField(max_length=100, blank=True, default="")
    address_line = models.TextField(blank=True, default="")
    district = models.CharField(max_length=100, blank=True, default="")
    state = models.CharField(max_length=100, blank=True, default="")
    pin_code = models.CharField(max_length=12, blank=True, default="")
    contact_number = models.CharField(max_length=20, blank=True, default="")
    emergency_number = models.CharField(max_length=20, blank=True, default="")
    email = models.EmailField(blank=True, default="")
    website = models.URLField(blank=True, default="")
    tax_registration = models.CharField(max_length=80, blank=True, default="")
    currency_code = models.CharField(max_length=3, default="INR")
    timezone_name = models.CharField(max_length=50, default="Asia/Kolkata")

    class Meta:
        db_table = "hospital_profiles"

    def __str__(self) -> str:
        return f"{self.hospital_code} - {self.hospital_name}"


class Department(DecoupledAuditableModel):
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="departments"
    )
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=120)
    is_clinical = models.BooleanField(default=True)
    allows_appointments = models.BooleanField(default=True)

    class Meta:
        db_table = "departments"
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.code} - {self.name}"


class Specialization(DecoupledAuditableModel):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=120)

    class Meta:
        db_table = "specializations"
        ordering = ["name"]


class DepartmentSpecialization(BaseUUIDModel):
    department = models.ForeignKey(
        Department, on_delete=models.CASCADE, related_name="department_specializations"
    )
    specialization = models.ForeignKey(
        Specialization, on_delete=models.CASCADE, related_name="department_links"
    )

    class Meta:
        db_table = "department_specializations"
        constraints = [
            models.UniqueConstraint(
                fields=["department", "specialization"],
                name="uq_department_specialization",
            )
        ]


class ServiceCatalog(DecoupledAuditableModel):
    service_code = models.CharField(max_length=60, unique=True)
    name = models.CharField(max_length=200)
    service_category = models.CharField(max_length=40)
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="services",
    )
    departments = models.ManyToManyField(Department, blank=True, related_name="catalog_services")
    tax_code = models.CharField(max_length=40, blank=True, default="")

    class Meta:
        db_table = "service_catalog"
        ordering = ["service_code"]


class Tariff(DecoupledAuditableModel):
    service = models.ForeignKey(
        ServiceCatalog, on_delete=models.PROTECT, related_name="tariffs"
    )
    payer_category = models.CharField(max_length=40, default="SELF_PAY")
    unit_price = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    effective_from = models.DateTimeField()
    effective_to = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "tariffs"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(unit_price__gte=Decimal("0.00")),
                name="ck_tariff_non_negative",
            )
        ]


class DocumentNumberSequence(BaseUUIDModel):
    document_type = models.CharField(max_length=40)
    prefix = models.CharField(max_length=20)
    financial_year = models.CharField(max_length=16, blank=True, default="")
    current_value = models.BigIntegerField(default=0)
    padding_length = models.PositiveSmallIntegerField(default=6)

    class Meta:
        db_table = "document_number_sequences"
        constraints = [
            models.UniqueConstraint(
                fields=["document_type", "financial_year"],
                name="uq_doc_sequence_type_fy",
            )
        ]


class SystemConfiguration(DecoupledAuditableModel):
    config_key = models.CharField(max_length=120, unique=True)
    config_value = models.JSONField(default=dict)
    description = models.CharField(max_length=250, blank=True, default="")
    effective_from = models.DateTimeField()
    effective_to = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "system_configurations"


from .presentation_models import DocumentPresentationVersion  # noqa: E402,F401

from .closure_models import OperationalClosure  # noqa: E402,F401
from .approval_models import DepartmentalApprovalVersion  # noqa: E402,F401
