"""Explicit synthetic approvals for isolated legacy integration tests only."""
import os
import uuid
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.administration.models import Department, Tariff
from apps.finance.tests import _synthetic_policy_release
from apps.iam.models import User
from apps.opd.models import Encounter
from apps.patients.models import Patient

from .models import OutpatientPayerSelection


def release_exempt_tax(site):
    if os.getenv("NEXTCARE_TEST_MODE") != "isolated" or settings.DATABASES["default"]["HOST"] != "postgres-test":
        raise RuntimeError("Isolated test database required")
    from apps.finance.models import FinanceTaxConfiguration

    FinanceTaxConfiguration.objects.get_or_create(
        hospital=site, tax_code="SYN",
        defaults={
            "tax_name": "Synthetic exempt fixture", "rate_percent": 0, "tax_category": "exempt",
            "effective_from": timezone.localdate() - timedelta(days=1),
            "is_hospital_approved": True, "approved_at": timezone.now(),
            "approved_by_id": uuid.uuid4(),
        },
    )


def release_tariffs(*services):
    site = services[0].department.hospital
    release_exempt_tax(site)
    key = str(site.pk)
    price = getattr(settings, "BILLING_POLICY", {}).get(key, {}).get("tariffs", {}).copy()
    tax = getattr(settings, "BILLING_TAX_BINDINGS", {}).get(key, {}).copy()
    if not tax:
        _synthetic_policy_release(site, "tax", {
            "category": "TEST", "jurisdiction": "TEST", "basis": "exclusive", "calculation_reference": "fixture",
            "rules": {"contract": "SYNTHETIC", "currency": "INR", "source": "ar", "treatment": "exempt",
                      "withholding": None, "components": {}, "rounding": "half_up"}})
    for service in services:
        assert service.department.hospital_id == site.pk
        service.tax_code = "SYN"
        service.save(update_fields=["tax_code"])
        tax[service.service_code] = {
            "tax_code": "SYN", "approved": True, "jurisdiction": "TEST", "category": "TEST",
            "contract": "SYNTHETIC", "hsn_sac_required": False, "approval_reference": "fixture"}
        for tariff in Tariff.objects.filter(service=service):
            if not tariff.effective_to:
                tariff.effective_to = timezone.now() + timedelta(days=1)
                tariff.save(update_fields=["effective_to"])
            price[str(tariff.pk)] = {
                "approved": True, "approval": "fixture", "version": "1", "unit": "test",
                "price": str(tariff.unit_price), "service": service.service_code,
                "department": str(service.department_id), "payer": tariff.payer_category,
                "free": not tariff.unit_price, "tax_code": "SYN"}
    settings.BILLING_POLICY = {key: {"tariffs": price}}
    settings.BILLING_TAX_BINDINGS = {key: tax}


def episode(patient_id, encounter_id=None):
    if os.getenv("NEXTCARE_TEST_MODE") != "isolated" or settings.DATABASES["default"]["HOST"] != "postgres-test":
        raise RuntimeError("Isolated test database required")
    dept = Department.objects.get(code="BIL")
    patient, _ = Patient.objects.get_or_create(pk=patient_id, defaults={
        "hospital": dept.hospital, "uhid": uuid.uuid4().hex[:16], "patient_type": "temporary"})
    encounter, _ = Encounter.objects.get_or_create(pk=encounter_id or uuid.uuid4(), defaults={
        "patient": patient, "department": dept, "encounter_number": uuid.uuid4().hex[:20]})
    actor, _ = User.objects.get_or_create(username="synthetic-selection")
    OutpatientPayerSelection.objects.get_or_create(encounter=encounter, defaults={
        "patient": patient, "hospital": dept.hospital, "payer_category": "SELF_PAY", "selected_by": actor})
    return str(encounter.pk)


def admission(patient_id, encounter_id, admission_id):
    from apps.appointments.models import DoctorProfile
    from apps.ipd.models import Admission

    episode(patient_id, encounter_id)
    dept = Department.objects.get(code="BIL")
    doctor = DoctorProfile.objects.first()
    return Admission.objects.create(
        pk=admission_id, admission_number=uuid.uuid4().hex, hospital=dept.hospital,
        patient_id=patient_id, encounter_id=encounter_id, department=dept, admitting_doctor=doctor,
        bed_exception_approved=True, bed_exception_reason="Isolated fixture",
        bed_exception_approved_by=User.objects.get(username="demo.admin"),
        attending_doctor=doctor, created_by=User.objects.get(username="demo.billing"),
    )
