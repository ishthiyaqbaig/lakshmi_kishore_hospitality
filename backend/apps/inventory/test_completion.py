"""Targeted regression source for FR-INV completion fixes. Consolidated execution deferred."""
from datetime import timedelta
import uuid
from django.test import TestCase
from django.utils import timezone

from apps.iam.models import Permission, PermissionAction, RolePermission, ScopeType
from .models import IssueRequestStatus, TransferStatus
from .tests import _data, _setup_inv_env


def _setup_inventory_env():
    """Build the store-scoped synthetic fixtures through the canonical APIs."""
    env = _setup_inv_env()
    admin = env["admin_client"]
    def create(path, payload):
        response = admin.post(path, payload, format="json")
        assert response.status_code == 201, response.content
        return _data(response)
    category = create("/api/v1/inventory/categories/", {"code": "COMP", "name": "Synthetic completion"})
    env["store_a"] = create("/api/v1/inventory/stores/", {"store_code": "COMP-A", "name": "Synthetic A", "store_type": "central"})
    env["store_b"] = create("/api/v1/inventory/stores/", {"store_code": "COMP-B", "name": "Synthetic B", "store_type": "central"})
    env["sku"] = create("/api/v1/inventory/items/", {
        "item_code": "COMP-ITEM", "item_name": "Synthetic pack", "category": "Synthetic completion",
        "category_ref_id": category["id"], "unit_of_measure": "pack", "reorder_level": "1.000",
        "is_batch_tracked": True, "is_expiry_tracked": True,
    })
    for store in (env["store_a"], env["store_b"]):
        create(f"/api/v1/inventory/stores/{store['id']}/assignments/", {
            "user_id": str(env["keeper1"].id), "can_view": True, "can_transact": True,
        })
    env["k1_client"] = env["keeper1_client"]
    return env


class InventoryCompletionTests(TestCase):
    def test_issue_request_approve_then_issue_and_cancel(self):
        env = _setup_inventory_env()
        k1_c = env["k1_client"]
        store_a = env["store_a"]
        sku = env["sku"]
        dept = env["dept_a"]

        # Seed opening stock
        open_resp = k1_c.post(
            "/api/v1/inventory/opening-stock/",
            {
                "store_id": store_a["id"],
                "inventory_item_id": sku["id"],
                "batch_number": "LOT-INV-COMP-1",
                "expiry_date": (timezone.now().date() + timedelta(days=90)).isoformat(),
                "unit_cost": "15.00",
                "quantity": "20.000",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="inv-comp-open-1",
        )
        self.assertEqual(open_resp.status_code, 201)

        # Create request
        req_resp = k1_c.post(
            "/api/v1/inventory/requests/",
            {
                "store_id": store_a["id"],
                "requesting_department_id": str(dept.id),
                "inventory_item_id": sku["id"],
                "requested_quantity": "5.000",
                "justification": "Ward replenishment",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="inv-comp-req-1",
        )
        self.assertEqual(req_resp.status_code, 201)
        req_id = _data(req_resp)["id"]

        # Approve request
        app_resp = k1_c.post(
            f"/api/v1/inventory/requests/{req_id}/approve/",
            {"note": "Approved for issue"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="inv-comp-app-1",
        )
        self.assertEqual(app_resp.status_code, 200)
        self.assertEqual(_data(app_resp)["status"], IssueRequestStatus.APPROVED)

        # Issue against APPROVED request
        iss_resp = k1_c.post(
            "/api/v1/inventory/issues/",
            {
                "store_id": store_a["id"],
                "inventory_item_id": sku["id"],
                "quantity": "5.000",
                "issue_request_id": req_id,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="inv-comp-iss-1",
        )
        self.assertEqual(iss_resp.status_code, 201)

        # Second request -> cancel
        req2_resp = k1_c.post(
            "/api/v1/inventory/requests/",
            {
                "store_id": store_a["id"],
                "requesting_department_id": str(dept.id),
                "inventory_item_id": sku["id"],
                "requested_quantity": "2.000",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="inv-comp-req-2",
        )
        self.assertEqual(req2_resp.status_code, 201)
        req2_id = _data(req2_resp)["id"]
        can_resp = k1_c.post(
            f"/api/v1/inventory/requests/{req2_id}/cancel/",
            {"reason": "No longer needed"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="inv-comp-can-1",
        )
        self.assertEqual(can_resp.status_code, 200)
        self.assertEqual(_data(can_resp)["status"], IssueRequestStatus.CANCELLED)

    def test_full_transfer_receipt_completes_transfer_and_exports_work(self):
        env = _setup_inventory_env()
        k1_c = env["k1_client"]
        store_a = env["store_a"]
        store_b = env["store_b"]
        sku = env["sku"]

        k1_c.post(
            "/api/v1/inventory/opening-stock/",
            {
                "store_id": store_a["id"],
                "inventory_item_id": sku["id"],
                "batch_number": "LOT-INV-TRF-1",
                "expiry_date": (timezone.now().date() + timedelta(days=90)).isoformat(),
                "unit_cost": "10.00",
                "quantity": "10.000",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="inv-comp-open-2",
        )
        trf_resp = k1_c.post(
            "/api/v1/inventory/transfers/",
            {
                "source_store_id": store_a["id"],
                "destination_store_id": store_b["id"],
                "inventory_item_id": sku["id"],
                "quantity": "10.000",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="inv-comp-trf-1",
        )
        self.assertEqual(trf_resp.status_code, 201)
        trf_id = _data(trf_resp)["transfers"][0]["id"]

        rec_resp = k1_c.post(
            f"/api/v1/inventory/transfers/{trf_id}/receive/",
            {"accepted_quantity": "10.000", "damaged_quantity": "0.000", "missing_quantity": "0.000"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="inv-comp-rec-1",
        )
        self.assertEqual(rec_resp.status_code, 201)
        self.assertEqual(_data(rec_resp)["transfer"]["status"], TransferStatus.COMPLETED)

        # Non-existent store_id on overview returns 404
        missing = k1_c.get(f"/api/v1/inventory/overview/?store={uuid.uuid4()}")
        self.assertEqual(missing.status_code, 404)

        # Export PDF & XLSX
        pdf_resp = k1_c.get("/api/v1/inventory/reports/movements/export/?file_type=pdf")
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertTrue(pdf_resp.content.startswith(b"%PDF"))
        xlsx_resp = k1_c.get("/api/v1/inventory/reports/valuation/export/?file_type=xlsx")
        self.assertEqual(xlsx_resp.status_code, 200)
        self.assertTrue(xlsx_resp.content.startswith(b"PK"))

    def test_default_gl_policy_and_departmental_consumption_contract(self):
        from decimal import Decimal
        from .contracts import consume_stock_for_department, get_default_inventory_gl_policy
        env = _setup_inventory_env()
        k1_c = env["k1_client"]
        store_a = env["store_a"]
        sku = env["sku"]

        policy = get_default_inventory_gl_policy(hospital_id=env["hospital"].id)
        self.assertEqual(policy["source"], "default_policy")
        self.assertIn("stock_asset_account", policy["accounts"])

        k1_c.post(
            "/api/v1/inventory/opening-stock/",
            {
                "store_id": store_a["id"],
                "inventory_item_id": sku["id"],
                "batch_number": "LOT-DIE-1",
                "expiry_date": (timezone.now().date() + timedelta(days=90)).isoformat(),
                "unit_cost": "12.00",
                "quantity": "8.000",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="inv-comp-open-die",
        )
        result = consume_stock_for_department(
            hospital_id=env["hospital"].id,
            store_id=uuid.UUID(store_a["id"]),
            item_code=sku["item_code"],
            quantity=Decimal("3.000"),
            source_module="FR-DIE",
            reference_type="DietaryKitchen",
            reference_id=None,
            reference_number="DIE-MEAL-1",
            reason="Kitchen meal prep",
            actor_user_id=env["keeper1"].id,
            correlation_id=uuid.uuid4(),
        )
        self.assertEqual(result["consumed_quantity"], "3.000")
        self.assertEqual(len(result["movement_numbers"]), 1)
