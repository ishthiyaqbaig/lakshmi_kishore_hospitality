from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.iam.models import (
    AccountState,
    Permission,
    PermissionAction,
    Role,
    RolePermission,
    ScopeType,
    User,
    UserRole,
    Workspace,
    WorkspaceGrant,
)

from .models import InventoryItem, StockBatch, Store, StoreUserAssignment


@pytest.fixture
def inventory_client(db):
    user = User.objects.create_user(
        username="inventory.manager.test",
        password="test-password-123",
        first_name="Inventory",
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    role = Role.objects.create(code="R-13", name="Inventory Manager")
    workspace = Workspace.objects.create(
        portal_index=18,
        slug="supply-chain",
        name="Supply Chain",
        audience="staff",
        requires_grant=True,
    )
    permission_keys = [
        ("master_data", PermissionAction.VIEW),
        ("master_data", PermissionAction.CONFIGURE),
        ("stores", PermissionAction.VIEW),
        ("items", PermissionAction.VIEW),
        ("batches", PermissionAction.VIEW),
    ]
    for resource, action in permission_keys:
        permission = Permission.objects.create(
            module_code="FR-INV", resource_code=resource, action=action
        )
        RolePermission.objects.create(
            role=role, permission=permission, scope_type=ScopeType.HOSPITAL
        )

    now = timezone.now()
    user_role = UserRole.objects.create(
        user=user,
        role=role,
        valid_from=now - timedelta(minutes=1),
        assigned_by=user,
    )
    grant = WorkspaceGrant.objects.create(
        user_role=user_role,
        workspace=workspace,
        valid_from=now - timedelta(minutes=1),
        approved_by=user,
    )
    client = APIClient()
    client.force_authenticate(user=user, token=SimpleNamespace(active_grant_id=grant.id))
    return client


@pytest.mark.django_db
def test_inventory_manager_can_create_and_list_store_and_item(inventory_client):
    store_response = inventory_client.post(
        "/api/v1/inventory/stores/",
        {
            "store_code": "central-01",
            "name": "Central Store",
            "location_description": "Ground floor",
            "store_type": "central",
        },
        format="json",
    )
    assert store_response.status_code == 201, store_response.data
    assert store_response.data["data"]["store_code"] == "CENTRAL-01"

    item_response = inventory_client.post(
        "/api/v1/inventory/items/",
        {
            "item_code": "supply-001",
            "item_name": "Sterile gauze",
            "category": "Dressing",
            "unit_of_measure": "pack",
            "reorder_level": "2.500",
            "is_batch_tracked": True,
            "is_expiry_tracked": True,
        },
        format="json",
    )
    assert item_response.status_code == 201, item_response.data
    assert item_response.data["data"]["item_code"] == "SUPPLY-001"
    assert item_response.data["data"]["reorder_level"] == "2.500"

    item_list = inventory_client.get("/api/v1/inventory/items/?search=Sterile")
    assert item_list.status_code == 200
    assert item_list.data["meta"]["pagination"]["count"] == 1
    assert AuditEvent.objects.filter(module_code="FR-INV", action="inventory.store.created").exists()
    assert AuditEvent.objects.filter(module_code="FR-INV", action="inventory.item.created").exists()


@pytest.mark.django_db
def test_inventory_manager_can_view_batches_but_cannot_mutate_stock_batch(inventory_client):
    store = Store.objects.create(
        store_code="MAIN", name="Main Store", store_type="general"
    )
    item = InventoryItem.objects.create(
        item_code="GLOVE-01",
        item_name="Examination gloves",
        category="PPE",
        unit_of_measure="box",
        reorder_level=Decimal("1.000"),
        is_batch_tracked=True,
    )
    batch = StockBatch.objects.create(
        inventory_item=item,
        store=store,
        batch_number="LOT-A",
        received_at=timezone.now(),
        unit_cost=Decimal("10.00"),
        quantity_on_hand=Decimal("4.000"),
    )
    inv_user = User.objects.get(username="inventory.manager.test")
    StoreUserAssignment.objects.create(
        store=store,
        user=inv_user,
        can_view=True,
        can_transact=True,
        assigned_by=inv_user,
    )

    response = inventory_client.get(
        f"/api/v1/inventory/batches/?item_id={item.id}&store_id={store.id}"
    )
    assert response.status_code == 200
    assert response.data["data"][0]["id"] == str(batch.id)
    assert response.data["data"][0]["quantity_on_hand"] == "4.000"
    assert inventory_client.post("/api/v1/inventory/batches/", {}, format="json").status_code == 405


@pytest.mark.django_db
def test_inventory_requires_authentication():
    client = APIClient()
    response = client.post(
        "/api/v1/inventory/items/",
        {
            "item_code": "BAD-01",
            "item_name": "Invalid item",
            "category": "General",
            "unit_of_measure": "each",
            "reorder_level": "-1.000",
        },
        format="json",
    )
    assert response.status_code == 401


@pytest.mark.django_db
def test_inventory_rejects_negative_reorder_level(inventory_client):
    response = inventory_client.post(
        "/api/v1/inventory/items/",
        {
            "item_code": "BAD-01",
            "item_name": "Invalid item",
            "category": "General",
            "unit_of_measure": "each",
            "reorder_level": "-1.000",
        },
        format="json",
    )
    assert response.status_code == 400


@pytest.mark.django_db
def test_inventory_rejects_wrong_role(inventory_client):
    client = APIClient()
    wrong_role_user = User.objects.create_user(
        username="inventory.out.of.scope.test",
        password="test-password-123",
        first_name="Out Of Scope",
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    role = Role.objects.create(code="R-03", name="Doctor")
    workspace = Workspace.objects.get(slug="supply-chain")
    now = timezone.now()
    assignment = UserRole.objects.create(
        user=wrong_role_user,
        role=role,
        valid_from=now - timedelta(minutes=1),
        assigned_by=wrong_role_user,
    )
    grant = WorkspaceGrant.objects.create(
        user_role=assignment,
        workspace=workspace,
        valid_from=now - timedelta(minutes=1),
        approved_by=wrong_role_user,
    )
    client.force_authenticate(
        user=wrong_role_user, token=SimpleNamespace(active_grant_id=grant.id)
    )
    response = client.get("/api/v1/inventory/items/")
    assert response.status_code == 403


@pytest.mark.django_db
def test_inventory_rejects_empty_master_data_patches(inventory_client):
    store = Store.objects.create(
        store_code="PATCH-STORE", name="Patch Store", store_type="general"
    )
    item = InventoryItem.objects.create(
        item_code="PATCH-ITEM",
        item_name="Patch Item",
        category="General",
        unit_of_measure="each",
        reorder_level=Decimal("0.000"),
    )
    inv_user = User.objects.get(username="inventory.manager.test")
    StoreUserAssignment.objects.create(
        store=store,
        user=inv_user,
        can_view=True,
        can_transact=True,
        assigned_by=inv_user,
    )

    store_response = inventory_client.patch(
        f"/api/v1/inventory/stores/{store.id}/", {}, format="json"
    )
    item_response = inventory_client.patch(
        f"/api/v1/inventory/items/{item.id}/", {}, format="json"
    )

    assert store_response.status_code == 400
    assert item_response.status_code == 400
    assert not AuditEvent.objects.filter(
        module_code="FR-INV", action__endswith=".updated"
    ).exists()


# ---------------------------------------------------------------------------
# Comprehensive FR-INV Ledger, RBAC, Store Assignment, FEFO & INT-04 Tests
# ---------------------------------------------------------------------------


def _err_ctx(response) -> str:
    content = getattr(response, "content", b"")
    text = content.decode("utf-8", errors="replace") if isinstance(content, (bytes, bytearray)) else str(content)
    return f"status={response.status_code} body={text[:400]}"


def _data(response):
    payload = response.json()
    if "data" not in payload:
        raise AssertionError(
            f"Expected API data envelope; status={response.status_code} "
            f"body={response.content.decode('utf-8', errors='replace')[:800]}"
        )
    return payload["data"]


def _inv_client(user, role_code: str, workspace_slug: str = "supply-chain", department=None):
    from apps.iam.management.commands.seed_demo import V4_PORTALS

    role = Role.objects.filter(code=role_code).first()
    if role is None:
        role = Role.objects.create(code=role_code, name=f"Role {role_code}")
    portal = next((p for p in V4_PORTALS if p["slug"] == workspace_slug), None)
    portal_index = portal["index"] if portal else 18
    portal_name = portal["name"] if portal else workspace_slug.title()
    workspace, _ = Workspace.objects.get_or_create(
        slug=workspace_slug,
        defaults={
            "portal_index": portal_index,
            "name": portal_name,
            "audience": "staff",
            "requires_grant": True,
        },
    )
    now = timezone.now()
    ur = UserRole.objects.filter(user=user, role=role, department=department, is_active=True).first()
    if ur is None:
        ur = UserRole.objects.create(
            user=user,
            role=role,
            department=department,
            valid_from=now - timedelta(minutes=1),
            assigned_by=user,
            is_active=True,
        )
    grant = WorkspaceGrant.objects.filter(
        user_role=ur, workspace=workspace, revoked_at__isnull=True
    ).first()
    if grant is None:
        grant = WorkspaceGrant.objects.create(
            user_role=ur,
            workspace=workspace,
            valid_from=now - timedelta(minutes=1),
            approved_by=user,
        )
    client = APIClient()
    client.force_authenticate(user=user, token=SimpleNamespace(active_grant_id=grant.id))
    return client


def _grant_inv_role_perms(role_code: str, perm_tuples: list[tuple[str, str, str]], scope_type: str = ScopeType.HOSPITAL):
    role, _ = Role.objects.get_or_create(code=role_code, defaults={"name": f"Role {role_code}"})
    for mod, res, act in perm_tuples:
        perm, _ = Permission.objects.get_or_create(
            module_code=mod, resource_code=res, action=act
        )
        RolePermission.objects.get_or_create(
            role=role, permission=perm, scope_type=scope_type
        )


def _setup_inv_env():
    from apps.administration.models import Department, HospitalProfile

    hospital, _ = HospitalProfile.objects.get_or_create(
        hospital_code="LKSH",
        defaults={
            "hospital_name": "Lakshmi Kishore Hospital",
            "registration_number": "INV-REG-001",
            "district": "Demo",
            "state": "Andhra Pradesh",
            "currency_code": "INR",
            "timezone_name": "Asia/Kolkata",
            "is_active": True,
        },
    )
    dept_opd, _ = Department.objects.get_or_create(
        code="OPD-GEN",
        defaults={
            "hospital": hospital,
            "name": "General Medicine",
            "is_clinical": True,
            "allows_appointments": True,
            "is_active": True,
        },
    )
    dept_emr, _ = Department.objects.get_or_create(
        code="EMER",
        defaults={
            "hospital": hospital,
            "name": "Emergency",
            "is_clinical": True,
            "allows_appointments": False,
            "is_active": True,
        },
    )

    all_inv_perms = [
        ("FR-INV", "master_data", PermissionAction.VIEW),
        ("FR-INV", "master_data", PermissionAction.CONFIGURE),
        ("FR-INV", "stores", PermissionAction.VIEW),
        ("FR-INV", "store_assignment", PermissionAction.ADMINISTER_ACCESS),
        ("FR-INV", "items", PermissionAction.VIEW),
        ("FR-INV", "batches", PermissionAction.VIEW),
        ("FR-INV", "batches", PermissionAction.CREATE),
        ("FR-INV", "stock", PermissionAction.VIEW),
        ("FR-INV", "stock", PermissionAction.CREATE),
        ("FR-INV", "stock", PermissionAction.UPDATE),
        ("FR-INV", "stock", PermissionAction.TRANSFER),
        ("FR-INV", "stock", PermissionAction.REVERSE),
        ("FR-INV", "reservation", PermissionAction.VIEW),
        ("FR-INV", "reservation", PermissionAction.CREATE),
        ("FR-INV", "reservation", PermissionAction.UPDATE),
        ("FR-INV", "reservation", PermissionAction.RELEASE),
        ("FR-INV", "issue_request", PermissionAction.VIEW),
        ("FR-INV", "issue_request", PermissionAction.CREATE),
        ("FR-INV", "issue_request", PermissionAction.APPROVE),
        ("FR-INV", "issue_request", PermissionAction.REJECT),
        ("FR-INV", "movement", PermissionAction.VIEW),
        ("FR-INV", "verification", PermissionAction.VIEW),
        ("FR-INV", "verification", PermissionAction.CREATE),
        ("FR-INV", "adjustment", PermissionAction.VIEW),
        ("FR-INV", "adjustment", PermissionAction.CREATE),
        ("FR-INV", "adjustment", PermissionAction.APPROVE),
        ("FR-INV", "adjustment", PermissionAction.REJECT),
        ("FR-INV", "alerts", PermissionAction.VIEW),
        ("FR-INV", "valuation", PermissionAction.VIEW),
        ("FR-INV", "reconciliation", PermissionAction.VIEW),
    ]
    _grant_inv_role_perms("R-01", all_inv_perms, ScopeType.HOSPITAL)
    _grant_inv_role_perms(
        "R-13",
        [p for p in all_inv_perms if p[1] != "store_assignment"],
        ScopeType.HOSPITAL,
    )
    _grant_inv_role_perms(
        "R-15",
        [p for p in all_inv_perms if p[2] == PermissionAction.VIEW],
        ScopeType.HOSPITAL,
    )
    _grant_inv_role_perms(
        "R-03",
        [
            ("FR-INV", "issue_request", PermissionAction.VIEW),
            ("FR-INV", "issue_request", PermissionAction.CREATE),
        ],
        ScopeType.DEPARTMENT,
    )

    admin_user = User.objects.create_user(
        username="inv.admin.test",
        password="test-password-123",
        first_name="InvAdmin",
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    storekeeper_1 = User.objects.create_user(
        username="inv.keeper1.test",
        password="test-password-123",
        first_name="Keeper1",
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    storekeeper_2 = User.objects.create_user(
        username="inv.keeper2.test",
        password="test-password-123",
        first_name="Keeper2",
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    auditor_user = User.objects.create_user(
        username="inv.auditor.test",
        password="test-password-123",
        first_name="Auditor",
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    doc_user = User.objects.create_user(
        username="inv.doc.test",
        password="test-password-123",
        first_name="Doctor",
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    return {
        "hospital": hospital,
        "dept_opd": dept_opd,
        "dept_emr": dept_emr,
        "admin_user": admin_user,
        "keeper1": storekeeper_1,
        "keeper2": storekeeper_2,
        "auditor": auditor_user,
        "doc_user": doc_user,
        "admin_client": _inv_client(admin_user, "R-01", "supply-chain", department=dept_opd),
        "keeper1_client": _inv_client(storekeeper_1, "R-13", "supply-chain", department=dept_opd),
        "keeper2_client": _inv_client(storekeeper_2, "R-13", "supply-chain", department=dept_opd),
        "auditor_client": _inv_client(auditor_user, "R-15", "supply-chain", department=dept_opd),
        "doc_client": _inv_client(doc_user, "R-03", "doctor", department=dept_opd),
    }


@pytest.mark.django_db
def test_inv_r13_assigned_store_isolation_transfers_and_immutability():
    from django.db import transaction

    from .models import InventoryCategory, StockMovement

    env = _setup_inv_env()
    admin_c = env["admin_client"]
    k1_c = env["keeper1_client"]
    aud_c = env["auditor_client"]

    # Create category, stores A & B, and batch/expiry tracked SKU
    cat_res = admin_c.post(
        "/api/v1/inventory/categories/",
        {"code": "surg", "name": "Surgical Consumables"},
        format="json",
    )
    assert cat_res.status_code == 201, _err_ctx(cat_res)

    store_a = _data(
        admin_c.post(
            "/api/v1/inventory/stores/",
            {"store_code": "CENT-A", "name": "Central Store A", "store_type": "central"},
            format="json",
        )
    )
    store_b = _data(
        admin_c.post(
            "/api/v1/inventory/stores/",
            {"store_code": "PHRM-B", "name": "Pharmacy Store B", "store_type": "pharmacy"},
            format="json",
        )
    )
    sku = _data(
        admin_c.post(
            "/api/v1/inventory/items/",
            {
                "item_code": "GAUZE-10",
                "item_name": "Sterile Gauze Pack",
                "category": "Surgical Consumables",
                "category_ref_id": _data(cat_res)["id"],
                "unit_of_measure": "pack",
                "reorder_level": "10.000",
                "maximum_level": "100.000",
                "is_batch_tracked": True,
                "is_expiry_tracked": True,
            },
            format="json",
        )
    )

    # R-13 cannot self-assign a store
    self_assign = k1_c.post(
        f"/api/v1/inventory/stores/{store_a['id']}/assignments/",
        {"user_id": str(env["keeper1"].id)},
        format="json",
    )
    assert self_assign.status_code == 403, _err_ctx(self_assign)

    # Unassigned R-13 fails closed across ALL store-scoped reads, reports & mutations
    # even when zero StoreUserAssignment records exist in the database.
    assert StoreUserAssignment.objects.count() == 0
    for read_url in (
        "/api/v1/inventory/stores/",
        f"/api/v1/inventory/stores/{store_a['id']}/",
        "/api/v1/inventory/batches/",
        f"/api/v1/inventory/batches/?store_id={store_a['id']}",
        "/api/v1/inventory/movements/",
        "/api/v1/inventory/reservations/",
        "/api/v1/inventory/requests/",
        "/api/v1/inventory/transfers/",
        "/api/v1/inventory/returns/",
        "/api/v1/inventory/verifications/",
        "/api/v1/inventory/adjustments/",
        "/api/v1/inventory/alerts/",
        "/api/v1/inventory/valuation/",
        "/api/v1/inventory/reconciliation/",
    ):
        denied_read = k1_c.get(read_url)
        assert denied_read.status_code == 403, f"Expected 403 on {read_url}: {_err_ctx(denied_read)}"

    assert (
        k1_c.patch(
            f"/api/v1/inventory/stores/{store_a['id']}/",
            {"name": "Unauthorized Rename"},
            format="json",
        ).status_code
        == 403
    )

    # Unassigned R-13 cannot transact opening stock on Store A
    unassigned_open = k1_c.post(
        "/api/v1/inventory/opening-stock/",
        {
            "store_id": store_a["id"],
            "inventory_item_id": sku["id"],
            "batch_number": "LOT-001",
            "expiry_date": (timezone.now().date() + timedelta(days=90)).isoformat(),
            "unit_cost": "25.00",
            "quantity": "30.000",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="open-unassigned-1",
    )
    assert unassigned_open.status_code == 403, _err_ctx(unassigned_open)

    # Admin assigns Keeper 1 ONLY to Store A (with approval=False)
    assign_a = admin_c.post(
        f"/api/v1/inventory/stores/{store_a['id']}/assignments/",
        {"user_id": str(env["keeper1"].id), "can_view": True, "can_transact": True},
        format="json",
    )
    assert assign_a.status_code == 201, _err_ctx(assign_a)

    # Keeper 1 can now open stock on Store A
    open_a = k1_c.post(
        "/api/v1/inventory/opening-stock/",
        {
            "store_id": store_a["id"],
            "inventory_item_id": sku["id"],
            "batch_number": "LOT-001",
            "expiry_date": (timezone.now().date() + timedelta(days=90)).isoformat(),
            "unit_cost": "25.00",
            "quantity": "30.000",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="open-assigned-1",
    )
    assert open_a.status_code == 201, _err_ctx(open_a)

    # Keeper 1 is blocked from reading/updating unassigned Store B or transferring either direction
    read_b = k1_c.get(f"/api/v1/inventory/batches/?store_id={store_b['id']}")
    assert read_b.status_code == 403, _err_ctx(read_b)
    assert k1_c.get(f"/api/v1/inventory/stores/{store_b['id']}/").status_code == 403
    assert k1_c.get(f"/api/v1/inventory/valuation/?store_id={store_b['id']}").status_code == 403
    assert k1_c.get(f"/api/v1/inventory/alerts/?store_id={store_b['id']}").status_code == 403
    assert k1_c.get(f"/api/v1/inventory/reconciliation/?store_id={store_b['id']}").status_code == 403
    assert (
        k1_c.get(
            f"/api/v1/inventory/transfers/?destination_store_id={store_b['id']}"
        ).status_code
        == 403
    )

    for src, dst, ikey in (
        (store_a["id"], store_b["id"], "trf-denied-ab"),
        (store_b["id"], store_a["id"], "trf-denied-ba"),
    ):
        trf_denied = k1_c.post(
            "/api/v1/inventory/transfers/",
            {
                "source_store_id": src,
                "destination_store_id": dst,
                "inventory_item_id": sku["id"],
                "quantity": "10.000",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=ikey,
        )
        assert trf_denied.status_code == 403, _err_ctx(trf_denied)

    # Inactive / revoked store assignment also fails closed 403 for Keeper 2
    k2_c = env["keeper2_client"]
    k2_assign = admin_c.post(
        f"/api/v1/inventory/stores/{store_b['id']}/assignments/",
        {"user_id": str(env["keeper2"].id), "can_view": True, "can_transact": True},
        format="json",
    )
    assert k2_assign.status_code == 201, _err_ctx(k2_assign)
    revoke_k2 = admin_c.post(
        f"/api/v1/inventory/store-assignments/{_data(k2_assign)['id']}/revoke/",
        {},
        format="json",
    )
    assert revoke_k2.status_code == 200, _err_ctx(revoke_k2)
    assert k2_c.get(f"/api/v1/inventory/batches/?store_id={store_b['id']}").status_code == 403
    assert k2_c.get("/api/v1/inventory/valuation/").status_code == 403
    assert (
        k2_c.post(
            "/api/v1/inventory/receipts/",
            {
                "store_id": store_b["id"],
                "inventory_item_id": sku["id"],
                "batch_number": "LOT-REV",
                "expiry_date": (timezone.now().date() + timedelta(days=30)).isoformat(),
                "unit_cost": "10.00",
                "quantity": "1.000",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="rcp-revoked-1",
        ).status_code
        == 403
    )

    # Assign Keeper 1 to Store B -> dispatch succeeds, then destination receipt
    # completes the second side of the transfer ledger.
    assign_b = admin_c.post(
        f"/api/v1/inventory/stores/{store_b['id']}/assignments/",
        {"user_id": str(env["keeper1"].id), "can_view": True, "can_transact": True},
        format="json",
    )
    assert assign_b.status_code == 201, _err_ctx(assign_b)

    trf_ok = k1_c.post(
        "/api/v1/inventory/transfers/",
        {
            "source_store_id": store_a["id"],
            "destination_store_id": store_b["id"],
            "inventory_item_id": sku["id"],
            "quantity": "10.000",
            "notes": "Restock pharmacy",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="trf-ok-1",
    )
    assert trf_ok.status_code == 201, _err_ctx(trf_ok)
    transfer = _data(trf_ok)["transfers"][0]
    assert len(_data(trf_ok)["movements"]) == 1
    assert _data(trf_ok)["movements"][0]["movement_type"] == "transfer_out"
    assert _data(trf_ok)["movements"][0]["quantity_delta"] == "-10.000"

    receive = k1_c.post(
        f"/api/v1/inventory/transfers/{transfer['id']}/receive/",
        {"accepted_quantity": "10.000", "damaged_quantity": "0.000", "missing_quantity": "0.000", "notes": "Received at pharmacy"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="trf-receive-1",
    )
    assert receive.status_code == 201, _err_ctx(receive)
    assert _data(receive)["movement"]["movement_type"] == "transfer_in"
    assert _data(receive)["movement"]["quantity_delta"] == "10.000"

    # Auditor R-15 can view movements but cannot mutate stock
    assert aud_c.get("/api/v1/inventory/movements/").status_code == 200
    assert (
        aud_c.post(
            "/api/v1/inventory/receipts/",
            {
                "store_id": store_a["id"],
                "inventory_item_id": sku["id"],
                "batch_number": "LOT-AUD",
                "expiry_date": (timezone.now().date() + timedelta(days=30)).isoformat(),
                "unit_cost": "10.00",
                "quantity": "1.000",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="aud-deny-1",
        ).status_code
        == 403
    )

    # Immutable ledger & non-deletable protection
    mov = StockMovement.objects.first()
    assert mov is not None
    with transaction.atomic(), pytest.raises(PermissionError):
        mov.delete()
    with transaction.atomic(), pytest.raises(PermissionError):
        StockMovement.objects.filter(id=mov.id).delete()
    with transaction.atomic(), pytest.raises(PermissionError):
        mov.reason = "Tampered"
        mov.save()
    with transaction.atomic(), pytest.raises(PermissionError):
        StockMovement.objects.filter(id=mov.id).update(reason="Tampered")
    with transaction.atomic(), pytest.raises(PermissionError):
        InventoryCategory.objects.all().delete()


@pytest.mark.django_db
def test_inv_fefo_reservations_requests_expiry_quarantine_and_low_stock_alert():
    from apps.integration.models import IntegrationOutbox
    from apps.notifications.models import Notification

    env = _setup_inv_env()
    admin_c = env["admin_client"]
    k1_c = env["keeper1_client"]
    doc_c = env["doc_client"]

    store = _data(
        admin_c.post(
            "/api/v1/inventory/stores/",
            {"store_code": "CENT-FEFO", "name": "FEFO Central", "store_type": "central"},
            format="json",
        )
    )
    admin_c.post(
        f"/api/v1/inventory/stores/{store['id']}/assignments/",
        {"user_id": str(env["keeper1"].id), "can_transact": True},
        format="json",
    )
    sku = _data(
        admin_c.post(
            "/api/v1/inventory/items/",
            {
                "item_code": "SYR-5ML",
                "item_name": "Disposable Syringe 5ml",
                "category": "Consumable",
                "unit_of_measure": "box",
                "reorder_level": "12.000",
                "is_batch_tracked": True,
                "is_expiry_tracked": True,
            },
            format="json",
        )
    )

    # Reject expired batch on receipt
    bad_exp = k1_c.post(
        "/api/v1/inventory/receipts/",
        {
            "store_id": store["id"],
            "inventory_item_id": sku["id"],
            "batch_number": "EXP-OLD",
            "expiry_date": (timezone.now().date() - timedelta(days=1)).isoformat(),
            "unit_cost": "10.00",
            "quantity": "5.000",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="rcp-exp-1",
    )
    assert bad_exp.status_code == 400, _err_ctx(bad_exp)

    # Receive Batch B2 (later expiry) then Batch B1 (sooner expiry -> FEFO must pick B1 first)
    b2_res = k1_c.post(
        "/api/v1/inventory/receipts/",
        {
            "store_id": store["id"],
            "inventory_item_id": sku["id"],
            "batch_number": "BATCH-LATE",
            "expiry_date": (timezone.now().date() + timedelta(days=90)).isoformat(),
            "unit_cost": "20.00",
            "quantity": "10.000",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="rcp-late-1",
    )
    assert b2_res.status_code == 201, _err_ctx(b2_res)
    b1_res = k1_c.post(
        "/api/v1/inventory/receipts/",
        {
            "store_id": store["id"],
            "inventory_item_id": sku["id"],
            "batch_number": "BATCH-SOON",
            "expiry_date": (timezone.now().date() + timedelta(days=15)).isoformat(),
            "unit_cost": "18.00",
            "quantity": "10.000",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="rcp-soon-1",
    )
    assert b1_res.status_code == 201, _err_ctx(b1_res)
    b1_id = _data(b1_res)["batch"]["id"]

    # Over-reservation blocked (max 20)
    over_res = k1_c.post(
        "/api/v1/inventory/reservations/",
        {"store_id": store["id"], "inventory_item_id": sku["id"], "quantity": "25.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="res-over-1",
    )
    assert over_res.status_code == 409, _err_ctx(over_res)

    # Reserve 4 -> FEFO selects BATCH-SOON
    res_ok = k1_c.post(
        "/api/v1/inventory/reservations/",
        {
            "store_id": store["id"],
            "inventory_item_id": sku["id"],
            "department_id": str(env["dept_opd"].id),
            "quantity": "4.000",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="res-ok-1",
    )
    assert res_ok.status_code == 201, _err_ctx(res_ok)
    res_id = _data(res_ok)["reservations"][0]["id"]
    assert _data(res_ok)["reservations"][0]["stock_batch_id"] == b1_id

    # Release 1 unit of reservation
    rel_ok = k1_c.post(
        f"/api/v1/inventory/reservations/{res_id}/release/",
        {"quantity": "1.000", "reason": "Adjusted count"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="res-rel-1",
    )
    assert rel_ok.status_code == 200, _err_ctx(rel_ok)
    assert _data(rel_ok)["reservation"]["remaining_quantity"] == "3.000"

    # Cross-dept request denied for OPD Doctor; own dept allowed
    cross_req = doc_c.post(
        "/api/v1/inventory/requests/",
        {
            "store_id": store["id"],
            "requesting_department_id": str(env["dept_emr"].id),
            "inventory_item_id": sku["id"],
            "requested_quantity": "9.000",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="req-cross-1",
    )
    assert cross_req.status_code == 403, _err_ctx(cross_req)

    own_req = doc_c.post(
        "/api/v1/inventory/requests/",
        {
            "store_id": store["id"],
            "requesting_department_id": str(env["dept_opd"].id),
            "inventory_item_id": sku["id"],
            "requested_quantity": "9.000",
            "justification": "OPD dressing stock",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="req-own-1",
    )
    assert own_req.status_code == 201, _err_ctx(own_req)
    req_id = _data(own_req)["id"]

    # Issue 9 units -> takes 9, drops available from 20 to 11 <= reorder_level 12 -> triggers alert!
    iss_ok = k1_c.post(
        "/api/v1/inventory/issues/",
        {
            "store_id": store["id"],
            "inventory_item_id": sku["id"],
            "issue_request_id": req_id,
            "quantity": "9.000",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="iss-fefo-1",
    )
    assert iss_ok.status_code == 201, _err_ctx(iss_ok)
    assert _data(iss_ok)["low_stock_alert_triggered"] is True
    assert IntegrationOutbox.objects.filter(
        event_type="inv.low_stock_alert", aggregate_id=sku["id"]
    ).exists()
    assert Notification.objects.filter(
        recipient_user=env["keeper1"], event_type="inv.low_stock_alert"
    ).exists()

    from apps.common.exceptions import NextCareApiError
    from apps.integration.models import InboxStatus, IntegrationInbox, OutboxStatus
    from apps.notifications.com_services import consume_in_app_outbox
    from apps.notifications.models import CommunicationDispatch

    alert = IntegrationOutbox.objects.get(event_type="inv.low_stock_alert", aggregate_id=sku["id"])
    import json

    from django.conf import settings
    from jsonschema import validate

    schema = settings.REPO_ROOT / "contracts/events/inv.low_stock_alert.v1.schema.json"
    validate(alert.payload, json.loads(schema.read_text(encoding="utf-8")))
    assert alert.status == OutboxStatus.PUBLISHED
    assert IntegrationInbox.objects.get(
        event_id=alert.event_id, consumer_name="FR-COM"
    ).status == InboxStatus.PROCESSED
    assert consume_in_app_outbox(alert.id) is False
    delivery = CommunicationDispatch.objects.get(
        event_type="inv.low_stock_alert", recipient_user=env["keeper1"], resource_id=sku["id"]
    )
    assert delivery.notification.event_type == alert.event_type
    alert.payload["available_quantity"] = "9999"
    alert.save(update_fields=["payload"])
    with pytest.raises(NextCareApiError) as conflict:
        consume_in_app_outbox(alert.id)
    assert conflict.value.code == "EVENT_PAYLOAD_MISMATCH"

    # Release remaining reservation first (quarantining reserved batch must block with 409)
    q_blocked = k1_c.post(
        f"/api/v1/inventory/batches/{b1_id}/quarantine/",
        {"reason": "Visual check"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="q-blocked-1",
    )
    assert q_blocked.status_code == 409, _err_ctx(q_blocked)

    rel_rem = k1_c.post(
        f"/api/v1/inventory/reservations/{res_id}/release/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY="res-rel-all-1",
    )
    assert rel_rem.status_code == 200, _err_ctx(rel_rem)

    q_ok = k1_c.post(
        f"/api/v1/inventory/batches/{b1_id}/quarantine/",
        {"reason": "Packaging damp"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="q-ok-1",
    )
    assert q_ok.status_code == 200, _err_ctx(q_ok)
    from apps.inventory.contracts import get_inventory_valuation_and_alert_summary

    inventory_summary = get_inventory_valuation_and_alert_summary(
        hospital_id=env["hospital"].id
    )
    assert inventory_summary["quarantined_batches_count"] == 1
    disp_ok = k1_c.post(
        f"/api/v1/inventory/batches/{b1_id}/dispose/",
        {"reason": "Damaged seal"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="disp-ok-1",
    )
    assert disp_ok.status_code == 200, _err_ctx(disp_ok)
    assert _data(disp_ok)["batch"]["status"] == "disposed"
    assert _data(disp_ok)["batch"]["quantity_on_hand"] == "0.000"

    alerts = k1_c.get(f"/api/v1/inventory/alerts/?store_id={store['id']}&expiry_window_days=100")
    assert alerts.status_code == 200, _err_ctx(alerts)
    assert len(_data(alerts)["low_stock_items"]) == 1
    assert len(_data(alerts)["near_expiry_batches"]) >= 1


@pytest.mark.django_db
def test_inv_verification_dual_control_adjustment_valuation_and_reconciliation():
    from django.db import IntegrityError, transaction

    from .models import AdjustmentType, StockAdjustmentRequest

    env = _setup_inv_env()
    admin_c = env["admin_client"]
    k1_c = env["keeper1_client"]

    store = _data(
        admin_c.post(
            "/api/v1/inventory/stores/",
            {"store_code": "CENT-VER", "name": "Verify Store", "store_type": "central"},
            format="json",
        )
    )
    admin_c.post(
        f"/api/v1/inventory/stores/{store['id']}/assignments/",
        {"user_id": str(env["keeper1"].id), "can_transact": True, "can_approve_adjustment": True},
        format="json",
    )
    sku = _data(
        admin_c.post(
            "/api/v1/inventory/items/",
            {
                "item_code": "MASK-N95",
                "item_name": "N95 Respirator",
                "category": "PPE",
                "unit_of_measure": "piece",
                "reorder_level": "5.000",
                "is_batch_tracked": True,
                "is_expiry_tracked": True,
            },
            format="json",
        )
    )
    rcp = k1_c.post(
        "/api/v1/inventory/receipts/",
        {
            "store_id": store["id"],
            "inventory_item_id": sku["id"],
            "batch_number": "LOT-N95",
            "expiry_date": (timezone.now().date() + timedelta(days=120)).isoformat(),
            "unit_cost": "45.50",
            "quantity": "10.000",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="ver-rcp-1",
    )
    assert rcp.status_code == 201, _err_ctx(rcp)
    batch_id = _data(rcp)["batch"]["id"]

    # Record physical verification: counted 8.000 vs system 10.000 -> variance -2.000
    ver = k1_c.post(
        "/api/v1/inventory/verifications/",
        {
            "store_id": store["id"],
            "notes": "Monthly cycle count",
            "lines": [{"stock_batch_id": batch_id, "counted_quantity": "8.000", "remarks": "2 missing"}],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="ver-count-1",
    )
    assert ver.status_code == 201, _err_ctx(ver)
    assert _data(ver)["lines"][0]["variance_quantity"] == "-2.000"

    # Request adjustment (Keeper 1)
    adj = k1_c.post(
        "/api/v1/inventory/adjustments/",
        {
            "store_id": store["id"],
            "stock_batch_id": batch_id,
            "verification_id": _data(ver)["id"],
            "adjustment_type": "loss",
            "quantity_delta": "-2.000",
            "reason": "Cycle count variance",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="adj-req-1",
    )
    assert adj.status_code == 201, _err_ctx(adj)
    adj_id = _data(adj)["id"]

    # Self-approval rejected even though Keeper 1 has can_approve_adjustment=True!
    self_app = k1_c.post(
        f"/api/v1/inventory/adjustments/{adj_id}/approve/",
        {"decision_notes": "Self approve"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="adj-self-app-1",
    )
    assert self_app.status_code == 403, _err_ctx(self_app)

    # DB constraint also blocks approved_by == requested_by
    with transaction.atomic(), pytest.raises(IntegrityError):
        StockAdjustmentRequest.objects.create(
            adjustment_number="INVADJ-DB-CHK",
            hospital=env["hospital"],
            store_id=store["id"],
            inventory_item_id=sku["id"],
            stock_batch_id=batch_id,
            adjustment_type=AdjustmentType.LOSS,
            quantity_delta=Decimal("-1.000"),
            reason="Constraint check",
            requested_by=env["keeper1"],
            approved_by=env["keeper1"],
        )

    # Second authorized user (Admin) approves -> batch becomes 8.000
    app_ok = admin_c.post(
        f"/api/v1/inventory/adjustments/{adj_id}/approve/",
        {"decision_notes": "Verified variance"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="adj-app-ok-1",
    )
    assert app_ok.status_code == 200, _err_ctx(app_ok)
    assert _data(app_ok)["status"] == "approved"

    val_res = k1_c.get(f"/api/v1/inventory/valuation/?store_id={store['id']}")
    assert val_res.status_code == 200, _err_ctx(val_res)
    assert _data(val_res)["total_stock_value_inr"] == "364.00"

    rec_res = k1_c.get(f"/api/v1/inventory/reconciliation/?store_id={store['id']}")
    assert rec_res.status_code == 200, _err_ctx(rec_res)
    assert _data(rec_res)["is_reconciled"] is True
    assert _data(rec_res)["matched_batches"] == 1


@pytest.mark.django_db
def test_inv_int04_contracts_ot_phm_pro_and_rpt(monkeypatch):
    import uuid

    from django.apps import apps as django_apps

    from apps.common.exceptions import NextCareApiError

    from . import contracts as inventory_contracts
    from .contracts import (
        consume_stock_for_ot,
        get_inventory_valuation_and_alert_summary,
        get_pharmacy_stock_availability,
        issue_reserved_stock_for_pharmacy,
        receive_grn_stock_contract,
        reserve_stock_for_pharmacy_fefo,
        reverse_pharmacy_issue_contract,
    )
    from .models import StockBatch, StockMovement, StockMovementType

    env = _setup_inv_env()
    admin_c = env["admin_client"]

    phm_store = _data(
        admin_c.post(
            "/api/v1/inventory/stores/",
            {"store_code": "PHM-MAIN", "name": "Main Pharmacy Store", "store_type": "pharmacy"},
            format="json",
        )
    )
    ot_store = _data(
        admin_c.post(
            "/api/v1/inventory/stores/",
            {"store_code": "OT-SUB", "name": "OT Substore", "store_type": "department"},
            format="json",
        )
    )
    med_item = _data(
        admin_c.post(
            "/api/v1/inventory/items/",
            {
                "item_code": "AMOX-500",
                "item_name": "Amoxicillin 500mg",
                "category": "Medication",
                "unit_of_measure": "tablet",
                "reorder_level": "5.000",
                "is_batch_tracked": True,
                "is_expiry_tracked": True,
            },
            format="json",
        )
    )
    ot_item = _data(
        admin_c.post(
            "/api/v1/inventory/items/",
            {
                "item_code": "VICRYL-2",
                "item_name": "Vicryl Suture 2-0",
                "category": "Surgical",
                "unit_of_measure": "foil",
                "reorder_level": "2.000",
                "is_batch_tracked": True,
                "is_expiry_tracked": True,
            },
            format="json",
        )
    )

    assert (
        admin_c.post(
            "/api/v1/inventory/receipts/",
            {
                "store_id": phm_store["id"],
                "inventory_item_id": med_item["id"],
                "batch_number": "AMX-01",
                "expiry_date": (timezone.now().date() + timedelta(days=20)).isoformat(),
                "unit_cost": "5.00",
                "quantity": "20.000",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="int04a-rcp-1",
        ).status_code
        == 201
    )
    assert (
        admin_c.post(
            "/api/v1/inventory/receipts/",
            {
                "store_id": ot_store["id"],
                "inventory_item_id": ot_item["id"],
                "batch_number": "VIC-LOT-9",
                "expiry_date": (timezone.now().date() + timedelta(days=60)).isoformat(),
                "unit_cost": "350.00",
                "quantity": "6.000",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="int04b-rcp-1",
        ).status_code
        == 201
    )

    # INT-04A: Pharmacy availability, FEFO reservation, issue & reversal
    avail = get_pharmacy_stock_availability(
        hospital_id=env["hospital"].id, item_code="AMOX-500"
    )
    assert avail["total_available_quantity"] == "20.000"

    # Pharmacy availability must exclude an otherwise in-stock expired batch.
    pharmacy_batch = StockBatch.objects.get(
        store_id=phm_store["id"], inventory_item_id=med_item["id"]
    )
    eligible_expiry = pharmacy_batch.expiry_date
    pharmacy_batch.expiry_date = timezone.now().date() - timedelta(days=1)
    pharmacy_batch.save(update_fields=["expiry_date"])
    expired_avail = get_pharmacy_stock_availability(
        hospital_id=env["hospital"].id,
        store_id=uuid.UUID(phm_store["id"]),
        item_code="AMOX-500",
    )
    assert expired_avail["total_available_quantity"] == "0.000"
    pharmacy_batch.expiry_date = eligible_expiry
    pharmacy_batch.save(update_fields=["expiry_date"])

    res_out = reserve_stock_for_pharmacy_fefo(
        hospital_id=env["hospital"].id,
        store_id=phm_store["id"],
        item_code="AMOX-500",
        quantity=Decimal("6.000"),
        reference_id=uuid.uuid4(),
        reference_number="RX-2026-001",
        actor_user_id=env["admin_user"].id,
        correlation_id=uuid.uuid4(),
    )
    iss_out = issue_reserved_stock_for_pharmacy(
        reservation_id=uuid.UUID(res_out["reservation_ids"][0]),
        quantity=Decimal("6.000"),
        actor_user_id=env["admin_user"].id,
        correlation_id=uuid.uuid4(),
        reference_number="DISP-001",
    )
    assert iss_out["quantity_issued"] == "6.000"

    # A failure after the locked balance update must roll back both stock and reservation.
    rollback_reservation = reserve_stock_for_pharmacy_fefo(
        hospital_id=env["hospital"].id,
        store_id=uuid.UUID(phm_store["id"]),
        item_code="AMOX-500",
        quantity=Decimal("1.000"),
        reference_id=uuid.uuid4(),
        reference_number="RX-ROLLBACK-001",
        actor_user_id=env["admin_user"].id,
        correlation_id=uuid.uuid4(),
    )
    reservation_id = uuid.UUID(rollback_reservation["reservation_ids"][0])
    pharmacy_batch.refresh_from_db()
    from .models import StockReservation

    reservation_row = StockReservation.objects.get(id=reservation_id)
    qoh_before, reserved_before = pharmacy_batch.quantity_on_hand, pharmacy_batch.reserved_quantity
    with monkeypatch.context() as patcher:
        patcher.setattr(
            inventory_contracts,
            "_record_batch_movement",
            Mock(side_effect=RuntimeError("simulated pharmacy movement write failure")),
        )
        with pytest.raises(RuntimeError, match="simulated pharmacy movement write failure"):
            issue_reserved_stock_for_pharmacy(
                reservation_id=reservation_id,
                quantity=Decimal("1.000"),
                actor_user_id=env["admin_user"].id,
                correlation_id=uuid.uuid4(),
            )
    pharmacy_batch.refresh_from_db()
    reservation_row.refresh_from_db()
    assert pharmacy_batch.quantity_on_hand == qoh_before
    assert pharmacy_batch.reserved_quantity == reserved_before
    assert reservation_row.fulfilled_quantity == Decimal("0.000")
    retry_issue = issue_reserved_stock_for_pharmacy(
        reservation_id=reservation_id,
        quantity=Decimal("1.000"),
        actor_user_id=env["admin_user"].id,
        correlation_id=uuid.uuid4(),
    )
    assert retry_issue["quantity_issued"] == "1.000"

    reversal = dict(
        idempotency_key="pharmacy-return-001",
        original_movement_id=uuid.UUID(iss_out["movement_id"]),
        quantity=Decimal("2.000"),
        disposition="restock",
        reason="Patient cancelled partial line",
        actor_user_id=env["admin_user"].id,
        correlation_id=uuid.uuid4(),
    )
    rev_out = reverse_pharmacy_issue_contract(**reversal)
    assert rev_out["disposition"] == "restock"

    reversal["correlation_id"] = uuid.uuid4()
    assert reverse_pharmacy_issue_contract(**reversal) == rev_out
    reversal["quantity"] = Decimal("5.000")
    with pytest.raises(NextCareApiError) as changed:
        reverse_pharmacy_issue_contract(**reversal)
    assert changed.value.status_code == 409
    reversal["idempotency_key"] = "pharmacy-return-002"
    with pytest.raises(NextCareApiError) as excessive:
        reverse_pharmacy_issue_contract(**reversal)
    assert excessive.value.code == "RETURN_EXCEEDS_ISSUED"

    # Quarantine disposition is replay-safe and removes the returned lot from availability.
    quarantine_return = {
        **reversal,
        "idempotency_key": "pharmacy-return-quarantine-001",
        "quantity": Decimal("1.000"),
        "disposition": "quarantine",
        "reason": "Returned package requires inspection",
        "correlation_id": uuid.uuid4(),
    }
    quarantine_result = reverse_pharmacy_issue_contract(**quarantine_return)
    quarantine_return["correlation_id"] = uuid.uuid4()
    assert reverse_pharmacy_issue_contract(**quarantine_return) == quarantine_result
    assert get_pharmacy_stock_availability(
        hospital_id=env["hospital"].id,
        store_id=uuid.UUID(phm_store["id"]),
        item_code="AMOX-500",
    )["total_available_quantity"] == "0.000"

    # INT-04B: Live OT stock consumption + unstocked 424 fail-closed check
    ot_out = consume_stock_for_ot(
        hospital_id=env["hospital"].id,
        surgery_id=uuid.uuid4(),
        item_code="VICRYL-2",
        lot_number="VIC-LOT-9",
        quantity=Decimal("2.000"),
        actor_user_id=env["admin_user"].id,
        correlation_id=uuid.uuid4(),
    )
    assert ot_out["item_name"] == "Vicryl Suture 2-0"
    assert ot_out["issue_reference"].startswith("INVMOV-")

    with pytest.raises(NextCareApiError) as unstocked_exc:
        consume_stock_for_ot(
            hospital_id=env["hospital"].id,
            surgery_id=uuid.uuid4(),
            item_code="UNREGISTERED-OT-SKU",
            lot_number="LOT-X",
            quantity=Decimal("1.000"),
            actor_user_id=env["admin_user"].id,
            correlation_id=uuid.uuid4(),
        )
    assert unstocked_exc.value.status_code == 424

    # INT-04C: Procurement GRN fails closed 424 when FR-PRO is uninstalled
    real_is_installed = django_apps.is_installed
    with monkeypatch.context() as mp:
        mp.setattr(
            "apps.inventory.contracts.django_apps.is_installed",
            lambda label: False if label == "apps.procurement" else real_is_installed(label),
        )
        with pytest.raises(NextCareApiError) as pro_exc:
            receive_grn_stock_contract(
                hospital_id=env["hospital"].id,
                store_id=phm_store["id"],
                item_code="AMOX-500",
                batch_number="GRN-01",
                expiry_date=timezone.now().date() + timedelta(days=90),
                unit_cost=Decimal("5.00"),
                quantity=Decimal("10.000"),
                grn_reference="GRN-001",
                vendor_reference="VEND-01",
                actor_user_id=env["admin_user"].id,
                correlation_id=uuid.uuid4(),
            )
        assert pro_exc.value.status_code == 424
    assert not StockBatch.objects.filter(
        store_id=phm_store["id"], batch_number="GRN-01"
    ).exists()

    # With FR-PRO installed, authorized GRN intake posts batch/ledger cleanly & blocks invalid lot conflicts
    grn_out = receive_grn_stock_contract(
        hospital_id=env["hospital"].id,
        store_id=phm_store["id"],
        item_code="AMOX-500",
        batch_number="GRN-01",
        expiry_date=timezone.now().date() + timedelta(days=20),
        unit_cost=Decimal("5.00"),
        quantity=Decimal("10.000"),
        grn_reference="GRN-001",
        vendor_reference="VEND-01",
        actor_user_id=env["admin_user"].id,
        correlation_id=uuid.uuid4(),
    )
    assert grn_out["movement_number"].startswith("INVMOV-")
    grn_batch = StockBatch.objects.get(id=grn_out["batch_id"])
    assert grn_batch.quantity_on_hand == Decimal("10.000")
    assert StockMovement.objects.filter(
        id=grn_out["movement_id"],
        movement_type=StockMovementType.RECEIPT,
        source_module="FR-PRO",
    ).exists()

    with pytest.raises(NextCareApiError) as conflict_exc:
        receive_grn_stock_contract(
            hospital_id=env["hospital"].id,
            store_id=phm_store["id"],
            item_code="AMOX-500",
            batch_number="GRN-01",
            expiry_date=timezone.now().date() + timedelta(days=20),
            unit_cost=Decimal("7.50"),
            quantity=Decimal("5.000"),
            grn_reference="GRN-002",
            vendor_reference="VEND-01",
            actor_user_id=env["admin_user"].id,
            correlation_id=uuid.uuid4(),
        )
    assert conflict_exc.value.status_code == 409
    grn_batch.refresh_from_db()
    assert grn_batch.quantity_on_hand == Decimal("10.000")
    assert StockMovement.objects.filter(stock_batch=grn_batch).count() == 1

    # INT-04D: Reporting summary snapshot
    summary = get_inventory_valuation_and_alert_summary(hospital_id=env["hospital"].id)
    assert summary["active_skus_in_stock"] == 2
    assert summary["near_expiry_batches_count"] >= 1
    assert summary["quarantined_batches_count"] == 1


@pytest.mark.django_db(transaction=True)
def test_inv_idempotency_rollback_concurrency_and_seed_demo(settings, monkeypatch):
    import uuid
    from concurrent.futures import ThreadPoolExecutor

    from django.core.management import call_command
    from django.db import connections
    from django.test import override_settings

    from apps.administration.models import DocumentNumberSequence
    from apps.integration.models import IntegrationOutbox

    from .models import StockMovement

    env = _setup_inv_env()
    admin_c = env["admin_client"]
    k1_c = env["keeper1_client"]

    store = _data(
        admin_c.post(
            "/api/v1/inventory/stores/",
            {"store_code": "CONC-01", "name": "Concurrency Store", "store_type": "central"},
            format="json",
        )
    )
    admin_c.post(
        f"/api/v1/inventory/stores/{store['id']}/assignments/",
        {"user_id": str(env["keeper1"].id), "can_transact": True},
        format="json",
    )
    sku = _data(
        admin_c.post(
            "/api/v1/inventory/items/",
            {
                "item_code": "SALINE-500",
                "item_name": "Normal Saline 500ml",
                "category": "Fluids",
                "unit_of_measure": "bottle",
                "reorder_level": "1.000",
                "is_batch_tracked": True,
                "is_expiry_tracked": True,
            },
            format="json",
        )
    )

    rcp_payload = {
        "store_id": store["id"],
        "inventory_item_id": sku["id"],
        "batch_number": "NS-001",
        "expiry_date": (timezone.now().date() + timedelta(days=90)).isoformat(),
        "unit_cost": "35.00",
        "quantity": "10.000",
    }
    r1 = k1_c.post(
        "/api/v1/inventory/receipts/",
        rcp_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="idemp-rcp-1",
    )
    r2 = k1_c.post(
        "/api/v1/inventory/receipts/",
        rcp_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="idemp-rcp-1",
    )
    r3 = k1_c.post(
        "/api/v1/inventory/receipts/",
        {**rcp_payload, "quantity": "15.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="idemp-rcp-1",
    )
    assert r1.status_code == 201 and r2.status_code == 201
    assert _data(r1)["movement"]["id"] == _data(r2)["movement"]["id"]
    assert r3.status_code == 409
    batch = StockBatch.objects.get(store_id=store["id"], inventory_item_id=sku["id"])
    assert batch.quantity_on_hand == Decimal("10.000")

    # Transaction rollback proof on outbox failure + same-key retry succeeds
    real_outbox_create = IntegrationOutbox.objects.create

    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated outbox crash")

    monkeypatch.setattr(IntegrationOutbox.objects, "create", _boom)
    k1_c.raise_request_exception = False
    fail_res = k1_c.post(
        "/api/v1/inventory/issues/",
        {"store_id": store["id"], "inventory_item_id": sku["id"], "quantity": "2.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="rollback-iss-1",
    )
    assert fail_res.status_code == 500
    batch.refresh_from_db()
    assert batch.quantity_on_hand == Decimal("10.000")
    assert StockMovement.objects.filter(stock_batch=batch).count() == 1

    monkeypatch.setattr(IntegrationOutbox.objects, "create", real_outbox_create)
    retry_res = k1_c.post(
        "/api/v1/inventory/issues/",
        {"store_id": store["id"], "inventory_item_id": sku["id"], "quantity": "2.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="rollback-iss-1",
    )
    assert retry_res.status_code == 201, _err_ctx(retry_res)
    batch.refresh_from_db()
    assert batch.quantity_on_hand == Decimal("8.000")

    # Concurrency test: 4 threads try issuing 3.000 each from 8.000 QOH -> max 2 succeed
    def _worker(idx: int) -> int:
        try:
            c = _inv_client(env["keeper1"], "R-13", "supply-chain")
            resp = c.post(
                "/api/v1/inventory/issues/",
                {"store_id": store["id"], "inventory_item_id": sku["id"], "quantity": "3.000"},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"conc-iss-{idx}",
            )
            return resp.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_worker, range(4)))

    assert statuses.count(201) == 2, f"Expected 2 successes, got {statuses}"
    assert all(code in (201, 409) for code in statuses), f"Unexpected status in {statuses}"
    batch.refresh_from_db()
    assert batch.quantity_on_hand == Decimal("2.000")
    rec_check = k1_c.get(f"/api/v1/inventory/reconciliation/?store_id={store['id']}")
    assert rec_check.status_code == 200
    assert _data(rec_check)["is_reconciled"] is True

    # FR-PHM reservation concurrency must not allocate the same pharmacy balance twice.
    phm_store = _data(
        admin_c.post(
            "/api/v1/inventory/stores/",
            {"store_code": "CONC-PHM", "name": "Concurrent Pharmacy", "store_type": "pharmacy"},
            format="json",
        )
    )
    phm_item = _data(
        admin_c.post(
            "/api/v1/inventory/items/",
            {
                "item_code": "CONC-MED",
                "item_name": "Concurrent test medicine",
                "category": "Medication",
                "unit_of_measure": "tablet",
                "reorder_level": "1.000",
                "is_batch_tracked": True,
                "is_expiry_tracked": True,
            },
            format="json",
        )
    )
    receipt = admin_c.post(
        "/api/v1/inventory/receipts/",
        {
            "store_id": phm_store["id"],
            "inventory_item_id": phm_item["id"],
            "batch_number": "CONC-MED-LOT",
            "expiry_date": (timezone.now().date() + timedelta(days=60)).isoformat(),
            "unit_cost": "1.00",
            "quantity": "10.000",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="conc-phm-receipt-001",
    )
    assert receipt.status_code == 201, _err_ctx(receipt)

    from apps.common.exceptions import NextCareApiError
    from apps.inventory.contracts import reserve_stock_for_pharmacy_fefo

    def reserve_pharmacy(idx: int) -> int:
        try:
            reserve_stock_for_pharmacy_fefo(
                hospital_id=env["hospital"].id,
                store_id=uuid.UUID(phm_store["id"]),
                item_code="CONC-MED",
                quantity=Decimal("7.000"),
                reference_id=uuid.uuid4(),
                reference_number=f"RX-CONC-{idx}",
                actor_user_id=env["admin_user"].id,
                correlation_id=uuid.uuid4(),
            )
            return 201
        except NextCareApiError as exc:
            return exc.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        phm_statuses = list(pool.map(reserve_pharmacy, range(2)))
    assert phm_statuses.count(201) == 1, f"Expected one pharmacy reservation, got {phm_statuses}"
    assert all(code in (201, 409) for code in phm_statuses)
    pharmacy_batch = StockBatch.objects.get(
        store_id=phm_store["id"], inventory_item_id=phm_item["id"]
    )
    assert pharmacy_batch.reserved_quantity == Decimal("7.000")

    # seed_demo idempotency + R-03 DEPARTMENT scope invariant
    with override_settings(DEBUG=True):
        call_command("seed_demo")
        seq = DocumentNumberSequence.objects.get(document_type="INV_MOV", financial_year="2026-27")
        seq.current_value = 1042
        seq.save(update_fields=["current_value"])
        call_command("seed_demo")

    seq.refresh_from_db()
    assert seq.current_value == 1042
    central_store = Store.objects.get(store_code="CENTRAL-01")
    demo_inv_user = User.objects.get(username="demo.inventory")
    assert (
        StoreUserAssignment.objects.filter(
            store=central_store,
            user=demo_inv_user,
            is_active=True,
            revoked_at__isnull=True,
            can_view=True,
            can_transact=True,
        ).count()
        == 1
    )
    demo_inv_c = _inv_client(demo_inv_user, "R-13", "supply-chain")
    assert demo_inv_c.get("/api/v1/inventory/stores/").status_code == 200
    assert demo_inv_c.get("/api/v1/inventory/valuation/").status_code == 200
    r03_scopes = set(
        RolePermission.objects.filter(role__code="R-03").values_list("scope_type", flat=True)
    )
    assert r03_scopes == {ScopeType.DEPARTMENT}


@pytest.mark.django_db
def test_inv_adjustment_low_stock_preserves_hospital_scope():
    from apps.administration.models import HospitalProfile

    HospitalProfile.objects.create(
        hospital_code="INV-OTHER-HOSPITAL",
        hospital_name="Synthetic second hospital",
        is_active=True,
    )
    test_inv_verification_dual_control_adjustment_valuation_and_reconciliation()