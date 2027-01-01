from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.administration.models import HospitalProfile
from apps.iam.models import UserRole

from .models import InventoryItem, StockBatch, Store, StoreUserAssignment
from .tests import _setup_inv_env


@pytest.fixture
def dashboard_env(db):
    env = _setup_inv_env()
    users = [env["admin_user"], env["keeper1"], env["keeper2"], env["auditor"]]
    UserRole.objects.filter(user__in=users).update(department=env["dept_opd"])
    store = Store.objects.create(hospital=env["hospital"], store_code="INV-DASH-A", name="Synthetic A", store_type="general")
    other = Store.objects.create(hospital=env["hospital"], store_code="INV-DASH-B", name="Synthetic B", store_type="general")
    item = InventoryItem.objects.create(item_code="INV-DASH-1", item_name="Synthetic item", category="Synthetic", unit_of_measure="each", reorder_level=Decimal("5"))
    for target, quantity in [(store, "3"), (other, "9")]:
        StockBatch.objects.create(store=target, inventory_item=item, received_at=timezone.now(), expiry_date=timezone.localdate() + timedelta(days=10), unit_cost=Decimal("2.50"), quantity_on_hand=Decimal(quantity))
    StoreUserAssignment.objects.create(store=store, user=env["keeper1"], can_view=True, can_transact=True, assigned_by=env["admin_user"])
    return env, store, other


@pytest.mark.django_db
def test_dashboard_scope_and_matching_details(dashboard_env):
    env, store, other = dashboard_env
    client = env["keeper1_client"]
    overview = client.get("/api/v1/inventory/overview/?period=7d&category=Synthetic")
    assert overview.status_code == 200, overview.data
    data = overview.data["data"]
    assert data["kpis"]["stock_valuation_inr"] == "7.50"
    assert data["kpis"]["low_stock_items"] == 1
    assert len(data["stock_movement_trend"]) == 7
    detail = client.get("/api/v1/inventory/overview/?detail=health:low_stock&category=Synthetic")
    assert detail.status_code == 200
    assert detail.data["data"]["count"] == 1
    assert detail.data["data"]["results"][0]["store_id"] == str(store.id)
    denied = client.get(f"/api/v1/inventory/overview/?store={other.id}")
    assert denied.status_code == 403
    missing = env["keeper2_client"].get("/api/v1/inventory/overview/")
    assert missing.status_code == 403


@pytest.mark.django_db
def test_dashboard_denies_other_hospital_and_unassigned_store(dashboard_env):
    env, _, _ = dashboard_env
    hospital = HospitalProfile.objects.create(hospital_code="INV-OTHER", hospital_name="Synthetic other", registration_number="INV-OTHER-REG", district="Demo", state="Demo", currency_code="INR", timezone_name="Asia/Kolkata")
    foreign = Store.objects.create(hospital=hospital, store_code="INV-DASH-FOREIGN", name="Synthetic foreign", store_type="general")
    orphan = Store.objects.create(store_code="INV-DASH-ORPHAN", name="Synthetic unassigned", store_type="general")
    for store in (foreign, orphan):
        response = env["admin_client"].get(f"/api/v1/inventory/overview/?store={store.id}")
        assert response.status_code == 403
