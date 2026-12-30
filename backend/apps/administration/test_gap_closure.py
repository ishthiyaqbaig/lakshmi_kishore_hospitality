from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.administration.models import Department, HospitalProfile, ServiceCatalog
from apps.administration.services import create_tariff, scoped_service_catalog, update_tariff
from apps.iam.test_security_integration import iam_fixture


@pytest.mark.db
def test_catalog_isolation_and_tariff_history(iam_fixture):
    grant = iam_fixture["grant_admin"]
    grant.user_role.department = iam_fixture["dept_rec"]
    grant.user_role.save(update_fields=["department"])
    other = HospitalProfile.objects.create(hospital_code="OTHER-SYNTH", hospital_name="Synthetic other")
    department = Department.objects.create(hospital=other, code="OTHER-SYNTH", name="Synthetic department")
    service = ServiceCatalog.objects.create(service_code="LOCAL-SYNTH", name="Synthetic service", department=iam_fixture["dept_rec"])
    foreign = ServiceCatalog.objects.create(service_code="FOREIGN-SYNTH", name="Synthetic foreign", department=department)
    assert scoped_service_catalog(grant).filter(id=service.id).exists()
    assert not scoped_service_catalog(grant).filter(id=foreign.id).exists()
    request = SimpleNamespace(user=iam_fixture["admin_user"], active_grant=grant, META={})
    start = timezone.now() - timedelta(days=1)
    tariff = create_tariff(request=request, validated_data={"service_id": service.id, "unit_price": Decimal("10"),
        "effective_from": start, "payer_category": "SELF_PAY"})
    with pytest.raises(ValidationError):
        create_tariff(request=request, validated_data={"service_id": service.id, "unit_price": Decimal("20"),
            "effective_from": start + timedelta(hours=1), "payer_category": "SELF_PAY"})
    with pytest.raises(ValidationError):
        update_tariff(request=request, tariff=tariff, validated_data={"unit_price": Decimal("20")})
    tariff.refresh_from_db()
    assert tariff.unit_price == Decimal("10")
