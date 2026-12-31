"""Read only hospital-scoped, deployment-approved evidence."""
from decimal import Decimal

from django.conf import settings
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.common.exceptions import NextCareApiError
from apps.hr.models import Employee, EmploymentStatus


def terms(hospital, group, key):
    records = settings.BILLING_POLICY.get(str(hospital), {}).get(group, {})
    row = records.get(str(key)) if isinstance(records, dict) else None
    from .controls import configured

    row = configured(hospital, group, key, row)
    if isinstance(row, dict) and row.get("approved") is True and isinstance(row.get("approval"), str) and row["approval"].strip():
        return row
    return {}


def tariff_snapshot(tariff, hospital, at, encounter, admission, source, tax):
    service = tariff.service
    row = terms(hospital, "tariffs", tariff.pk)
    if (not (encounter or admission) or not source or not service.is_active or not tariff.is_active
            or not service.department_id or service.department.hospital_id != hospital
            or not service.name or not service.service_category or not tax or tax != service.tax_code
            or not tariff.effective_to or not tariff.effective_from <= at < tariff.effective_to
            or not all(isinstance(row.get(k), str) and row[k].strip() for k in ("unit", "version"))
            or row.get("price") != str(tariff.unit_price) or row.get("service") != service.service_code
            or row.get("payer") != tariff.payer_category or row.get("tax_code") != tax
            or row.get("department") != str(service.department_id)
            or (not tariff.unit_price and row.get("free") is not True)):
        raise NextCareApiError(code="BILLING_TARIFF_APPROVAL_REQUIRED", status_code=422,
                               message="Check episode, source and approved effective tariff version.")
    return {**{k: row[k] for k in ("approval", "unit", "version", "price", "service", "payer", "tax_code", "department")},
            "id": str(tariff.pk), "description": service.name, "category": service.service_category,
            "from": tariff.effective_from.isoformat(), "until": tariff.effective_to.isoformat(),
            "free": not tariff.unit_price}


def concession(invoice, row, item):
    from .entries import authority

    category = row.details.get("category")
    rule = terms(invoice.hospital_id, "concessions", row.details.get("evidence"))
    if (not rule or rule.get("category") != category or rule.get("invoice") != str(invoice.pk)
            or rule.get("charge") != str(item.charge_request_id) or rule.get("currency") != invoice.currency
            or rule.get("amount") != str(row.amount)
            or not serializers.DateField().run_validation(rule.get("from")) <= invoice.billing_date
            <= serializers.DateField().run_validation(rule.get("until"))):
        raise ValidationError("Matching authorized concession evidence required.")
    if category == "staff" and not Employee.objects.filter(
            employee_code=rule.get("employee"), department__hospital_id=invoice.hospital_id,
            employment_status=EmploymentStatus.ACTIVE, is_active=True).exists():
        raise ValidationError("Active eligible staff evidence required.")
    if category in ("insurance", "government") and (
            not rule.get("authorization") or rule.get("payer") != item.charge_request.payer_category
            or (category == "government" and not rule.get("scheme_package"))):
        raise ValidationError("Applicable payer terms and authorization required.")
    if category in ("insurance", "government"):
        if category == "government":
            from apps.government_schemes.models import GovSchemeAuthorization

            approvals = GovSchemeAuthorization.objects.filter(
                authorization_number=rule["authorization"], package__package_code=rule["scheme_package"],
                package__hospital_id=invoice.hospital_id, package__is_active=True)
        else:
            from apps.insurance.models import InsurancePreAuthorization

            approvals = InsurancePreAuthorization.objects.filter(pk=serializers.UUIDField().run_validation(
                rule["authorization"]), policy__hospital_id=invoice.hospital_id, policy__patient_id=invoice.patient_id)
        if not approvals.filter(hospital_id=invoice.hospital_id, patient_id=invoice.patient_id,
                                **({"admission_id": invoice.admission_id} if invoice.admission_id
                                   else {"encounter_id": invoice.encounter_id}),
                                status__in=["approved", "partially_approved"], approved_amount__gte=row.amount).exists():
            raise ValidationError("No corresponding payer authorization for this episode.")
    if category == "management" and row.reviewer_id and "senior_concession" not in authority(invoice, row.reviewer):
        raise PermissionDenied("Senior concession reviewer required.")
    if "max_percent" in rule:
        cap = serializers.DecimalField(max_digits=7, decimal_places=4, min_value=Decimal(0),
                                       max_value=Decimal(100)).run_validation(rule["max_percent"])
        if row.amount * 100 > item.quantity * item.unit_price * cap:
            raise PermissionDenied("Concession exceeds the approved percentage.")
    if row.details.get("approval", rule["approval"]) != rule["approval"]:
        raise ValidationError("Concession authorization changed.")
    row.details["approval"] = rule["approval"]
