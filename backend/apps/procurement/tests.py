from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.administration.models import Department, HospitalProfile
from apps.audit.models import AuditEvent
from apps.iam.models import (
    AccountState,
    IdentityType,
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
from apps.procurement.models import (
    GoodsReceipt,
    GoodsReceiptLine,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseOrderStatus,
    PurchaseRequisition,
    PurchaseRequisitionLine,
    ReceiptInspectionStatus,
    RequisitionStatus,
    Supplier,
    SupplierInvoice,
    SupplierInvoiceLine,
    SupplierQuotation,
    SupplierQuotationLine,
)
from apps.procurement.services import (
    ProcurementPolicyPending,
    _format_amount,
    approve_record,
    compare_quotations,
    compare_supplier_invoice,
    create_goods_receipt,
    create_purchase_order,
    create_requisition,
    inspect_goods_receipt,
    submit_purchase_order,
    submit_requisition,
)


@pytest.fixture
def procurement_records(db):
    hospital = HospitalProfile.objects.create(hospital_code="TEST", hospital_name="Test")
    department = Department.objects.create(hospital=hospital, code="PROC", name="Procurement")
    user = User.objects.create_user(
        "procurement-test",
        first_name="Procurement",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    request = SimpleNamespace(user=user, active_grant=SimpleNamespace(user_role=SimpleNamespace(role=SimpleNamespace(code="R-13"))))
    return SimpleNamespace(user=user, department=department, request=request)


def _procurement_api_client(
    *,
    username,
    workspace_slug,
    permissions=(),
    department=None,
    permission_scope=ScopeType.HOSPITAL,
    role_code="R-13",
):
    password = "ProcurementTest!2026"
    user = User.objects.create_user(
        username,
        password=password,
        first_name="Procurement",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    role, _ = Role.objects.get_or_create(
        code=role_code, defaults={"name": "Procurement User", "is_active": True}
    )
    now = timezone.now()
    user_role = UserRole.objects.create(
        user=user,
        role=role,
        department=department,
        valid_from=now,
        assigned_by=user,
        is_active=True,
    )
    portal_indices = {"supply-chain": 18, "pharmacy": 13}
    workspace, _ = Workspace.objects.get_or_create(
        slug=workspace_slug,
        defaults={
            "portal_index": portal_indices[workspace_slug],
            "name": workspace_slug.replace("-", " ").title(),
            "audience": "staff",
            "requires_grant": True,
            "is_enabled": True,
        },
    )
    WorkspaceGrant.objects.create(
        user_role=user_role, workspace=workspace, valid_from=now, approved_by=user
    )
    for resource, action in permissions:
        permission, _ = Permission.objects.get_or_create(
            module_code="FR-PRO", resource_code=resource, action=action
        )
        RolePermission.objects.get_or_create(
            role=role, permission=permission, scope_type=permission_scope
        )
    client = APIClient()
    login = client.post(
        "/api/v1/auth/login/",
        {"username": username, "password": password, "workspace_slug": workspace_slug},
        format="json",
    )
    assert login.status_code == 200, login.content
    return client, user


@pytest.fixture
def department_requisition_context(db):
    hospital = HospitalProfile.objects.create(
        hospital_code="REQ-SCOPE", hospital_name="Requisition Scope Test"
    )
    authorized_department = Department.objects.create(
        hospital=hospital, code="REQ-AUTH", name="Authorized Department"
    )
    other_department = Department.objects.create(
        hospital=hospital, code="REQ-OTHER", name="Other Department"
    )
    client, user = _procurement_api_client(
        username="department-procurement-user",
        workspace_slug="supply-chain",
        permissions=(
            ("requisitions", PermissionAction.VIEW),
            ("requisitions", PermissionAction.CREATE),
            ("quotations", PermissionAction.VIEW),
            ("quotations", PermissionAction.CREATE),
            ("purchase_orders", PermissionAction.VIEW),
            ("purchase_orders", PermissionAction.CREATE),
        ),
        department=authorized_department,
        permission_scope=ScopeType.DEPARTMENT,
    )
    own_requisition = PurchaseRequisition.objects.create(
        department=authorized_department,
        requested_by=user,
        justification="Authorized department request",
    )
    other_requisition = PurchaseRequisition.objects.create(
        department=other_department,
        requested_by=user,
        justification="Other department request",
    )
    return SimpleNamespace(
        client=client,
        user=user,
        authorized_department=authorized_department,
        other_department=other_department,
        own_requisition=own_requisition,
        other_requisition=other_requisition,
    )


@pytest.fixture
def related_department_procurement_context(department_requisition_context):
    context = department_requisition_context
    role = context.user.user_roles.get().role
    permission_bindings = (
        ("quotations", PermissionAction.VIEW),
        ("quotations", PermissionAction.CREATE),
        ("purchase_orders", PermissionAction.VIEW),
        ("purchase_orders", PermissionAction.CREATE),
        ("suppliers", PermissionAction.VIEW),
        ("suppliers", PermissionAction.CREATE),
        ("goods_receipts", PermissionAction.VIEW),
        ("goods_receipts", PermissionAction.CREATE),
        ("inspections", PermissionAction.CREATE),
        ("supplier_invoices", PermissionAction.VIEW),
        ("supplier_invoices", PermissionAction.CREATE),
    )
    for resource, action in permission_bindings:
        permission, _ = Permission.objects.get_or_create(
            module_code="FR-PRO", resource_code=resource, action=action
        )
        RolePermission.objects.get_or_create(
            role=role, permission=permission, scope_type=ScopeType.DEPARTMENT
        )

    own_line = PurchaseRequisitionLine.objects.create(
        requisition=context.own_requisition,
        description="Authorized gloves",
        quantity=Decimal("2.000"),
        unit_of_measure="box",
    )
    other_line = PurchaseRequisitionLine.objects.create(
        requisition=context.other_requisition,
        description="Other department masks",
        quantity=Decimal("3.000"),
        unit_of_measure="box",
    )
    supplier = Supplier.objects.create(supplier_code="SCOPE-SUP", name="Scope Supplier")
    own_quotation = SupplierQuotation.objects.create(
        requisition=context.own_requisition,
        supplier=supplier,
        quotation_reference="SCOPE-OWN",
        quoted_at=timezone.now(),
    )
    other_quotation = SupplierQuotation.objects.create(
        requisition=context.other_requisition,
        supplier=supplier,
        quotation_reference="SCOPE-OTHER",
        quoted_at=timezone.now(),
    )
    for quotation, line in ((own_quotation, own_line), (other_quotation, other_line)):
        SupplierQuotationLine.objects.create(
            quotation=quotation,
            requisition_line=line,
            quantity=line.quantity,
            unit_price=Decimal("2.50"),
        )
    own_order = PurchaseOrder.objects.create(
        supplier=supplier,
        requisition=context.own_requisition,
        quotation=own_quotation,
        created_by=context.user,
        status=PurchaseOrderStatus.APPROVED,
    )
    other_order = PurchaseOrder.objects.create(
        supplier=supplier,
        requisition=context.other_requisition,
        quotation=other_quotation,
        created_by=context.user,
        status=PurchaseOrderStatus.APPROVED,
    )
    own_order_line = PurchaseOrderLine.objects.create(
        purchase_order=own_order,
        requisition_line=own_line,
        description=own_line.description,
        quantity=Decimal("10.000"),
        unit_of_measure=own_line.unit_of_measure,
        unit_price=Decimal("2.50"),
    )
    other_order_line = PurchaseOrderLine.objects.create(
        purchase_order=other_order,
        requisition_line=other_line,
        description=other_line.description,
        quantity=Decimal("10.000"),
        unit_of_measure=other_line.unit_of_measure,
        unit_price=Decimal("2.50"),
    )
    own_receipt = GoodsReceipt.objects.create(
        purchase_order=own_order,
        delivery_reference="OWN-DELIVERY",
        received_at=timezone.now(),
        received_by=context.user,
    )
    other_receipt = GoodsReceipt.objects.create(
        purchase_order=other_order,
        delivery_reference="OTHER-DELIVERY",
        received_at=timezone.now(),
        received_by=context.user,
    )
    own_receipt_line = GoodsReceiptLine.objects.create(
        goods_receipt=own_receipt,
        purchase_order_line=own_order_line,
        quantity_received=Decimal("2.000"),
    )
    other_receipt_line = GoodsReceiptLine.objects.create(
        goods_receipt=other_receipt,
        purchase_order_line=other_order_line,
        quantity_received=Decimal("2.000"),
    )
    own_invoice = SupplierInvoice.objects.create(
        supplier=supplier,
        purchase_order=own_order,
        invoice_number="OWN-INVOICE",
        invoice_date=date(2026, 12, 12),
        submitted_amount=Decimal("5.00"),
        recorded_by=context.user,
    )
    other_invoice = SupplierInvoice.objects.create(
        supplier=supplier,
        purchase_order=other_order,
        invoice_number="OTHER-INVOICE",
        invoice_date=date(2026, 12, 12),
        submitted_amount=Decimal("5.00"),
        recorded_by=context.user,
    )
    for invoice, order_line in ((own_invoice, own_order_line), (other_invoice, other_order_line)):
        SupplierInvoiceLine.objects.create(
            invoice=invoice,
            purchase_order_line=order_line,
            invoiced_quantity=Decimal("2.000"),
            unit_price=Decimal("2.50"),
        )
    return SimpleNamespace(
        **vars(context),
        own_line=own_line,
        other_line=other_line,
        supplier=supplier,
        own_quotation=own_quotation,
        other_quotation=other_quotation,
        own_order=own_order,
        other_order=other_order,
        own_order_line=own_order_line,
        other_order_line=other_order_line,
        own_receipt=own_receipt,
        other_receipt=other_receipt,
        own_receipt_line=own_receipt_line,
        other_receipt_line=other_receipt_line,
        own_invoice=own_invoice,
        other_invoice=other_invoice,
    )


@pytest.mark.django_db
def test_requisition_quotation_comparison_and_po_approval_fail_closed(procurement_records):
    context = procurement_records
    with patch("apps.procurement.services._audit"):
        requisition = create_requisition(
            request=context.request,
            data={
                "department_id": context.department.id,
                "needed_by": date(2026, 12, 31),
                "justification": "Clinical supplies",
                "lines": [{"description": "Gloves", "quantity": Decimal("10"), "unit_of_measure": "box"}],
            },
        )
        requisition = submit_requisition(request=context.request, requisition=requisition)
        supplier = Supplier.objects.create(supplier_code="SUP-1", name="Supplier One")
        quotation = SupplierQuotation.objects.create(
            requisition=requisition,
            supplier=supplier,
            quotation_reference="Q-1",
            quoted_at=datetime(2026, 12, 1, tzinfo=UTC),
        )
        req_line = requisition.lines.get()
        SupplierQuotationLine.objects.create(
            quotation=quotation,
            requisition_line=req_line,
            quantity=Decimal("10"),
            unit_price=Decimal("2.50"),
        )
        comparison = compare_quotations(requisition)
        assert comparison["quotations"][0]["quoted_total"] == "25.00"
        assert comparison["quotations"][0]["lines"][0]["extended_amount"] == "25.00"
        assert _format_amount(Decimal("0.83250")) == "0.8325"
        assert "no automatic award" in comparison["comparison_basis"]

        order = create_purchase_order(
            request=context.request,
            data={
                "supplier_id": supplier.id,
                "requisition_id": requisition.id,
                "quotation_id": quotation.id,
                "lines": [{
                    "requisition_line_id": req_line.id,
                    "description": "Gloves",
                    "quantity": Decimal("10"),
                    "unit_of_measure": "box",
                    "unit_price": Decimal("2.50"),
                }],
            },
        )
        order = submit_purchase_order(request=context.request, order=order)
        assert order.status == PurchaseOrderStatus.PENDING_APPROVAL
        with pytest.raises(ProcurementPolicyPending):
            approve_record(request=context.request, record=order, record_type="Purchase order")
        order.refresh_from_db()
        assert order.status == PurchaseOrderStatus.PENDING_APPROVAL


@pytest.mark.django_db
def test_submission_state_rolls_back_when_audit_recording_fails(procurement_records):
    context = procurement_records
    requisition = PurchaseRequisition.objects.create(
        department=context.department,
        requested_by=context.user,
        justification="Audit rollback regression",
    )
    supplier = Supplier.objects.create(supplier_code="SUP-AUDIT", name="Audit Supplier")
    order = PurchaseOrder.objects.create(supplier=supplier, created_by=context.user)

    with patch("apps.procurement.services._audit", side_effect=RuntimeError("audit unavailable")):
        with pytest.raises(RuntimeError, match="audit unavailable"):
            submit_requisition(request=context.request, requisition=requisition)
        with pytest.raises(RuntimeError, match="audit unavailable"):
            submit_purchase_order(request=context.request, order=order)

    requisition.refresh_from_db()
    order.refresh_from_db()
    assert requisition.status == RequisitionStatus.DRAFT
    assert requisition.submitted_at is None
    assert order.status == PurchaseOrderStatus.DRAFT


@pytest.mark.django_db
def test_procurement_api_rbac_denials_and_authorized_supplier_audit():
    payload = {"supplier_code": "API-SUP-1", "name": "API Supplier"}
    supplier_url = "/api/v1/procurement/suppliers/"

    anonymous = APIClient()
    assert anonymous.post(supplier_url, payload, format="json").status_code == 401
    assert Supplier.objects.count() == 0

    wrong_workspace, _ = _procurement_api_client(
        username="proc-wrong-workspace", workspace_slug="pharmacy"
    )
    denied_workspace = wrong_workspace.post(supplier_url, payload, format="json")
    assert denied_workspace.status_code == 403
    assert Supplier.objects.count() == 0

    missing_permission, _ = _procurement_api_client(
        username="proc-no-create-permission", workspace_slug="supply-chain"
    )
    denied_permission = missing_permission.post(supplier_url, payload, format="json")
    assert denied_permission.status_code == 403
    assert Supplier.objects.count() == 0

    authorized, actor = _procurement_api_client(
        username="proc-authorized",
        workspace_slug="supply-chain",
        permissions=(("suppliers", PermissionAction.CREATE),),
    )
    created = authorized.post(supplier_url, payload, format="json")
    assert created.status_code == 201, created.content
    assert Supplier.objects.filter(supplier_code="API-SUP-1").count() == 1
    assert AuditEvent.objects.filter(
        actor_user=actor,
        module_code="FR-PRO",
        action="procurement.supplier.created",
        resource_type="Supplier",
    ).count() == 1


@pytest.mark.django_db
def test_rfq_issuance_is_scoped_and_idempotent(department_requisition_context):
    context = department_requisition_context
    context.own_requisition.status = RequisitionStatus.SUBMITTED
    context.own_requisition.save(update_fields=["status"])
    supplier = Supplier.objects.create(
        hospital=context.authorized_department.hospital, supplier_code="RFQ-SYN", name="Synthetic supplier"
    )
    payload = {"requisition_id": str(context.own_requisition.id), "title": "Synthetic RFQ",
               "invited_supplier_ids": [str(supplier.id)]}
    path = "/api/v1/procurement/rfqs/"
    first = context.client.post(path, payload, format="json", HTTP_IDEMPOTENCY_KEY="synthetic-rfq-1")
    assert first.status_code == 201, first.content
    replay = context.client.post(path, payload, format="json", HTTP_IDEMPOTENCY_KEY="synthetic-rfq-1")
    assert replay.status_code == 201, replay.content
    assert replay.json()["data"]["id"] == first.json()["data"]["id"]
    assert first.json()["data"]["invited_suppliers"][0]["id"] == str(supplier.id)
    denied = context.client.post(path, {**payload, "requisition_id": str(context.other_requisition.id)}, format="json")
    assert denied.status_code == 403


@pytest.mark.django_db
def test_requisition_department_lookup_respects_department_scope(department_requisition_context):
    context = department_requisition_context
    response = context.client.get("/api/v1/procurement/requisition-departments/")
    assert response.status_code == 200, response.content
    assert [row["id"] for row in response.json()["data"]] == [str(context.authorized_department.id)]


@pytest.mark.django_db
def test_requisition_hospital_scope_excludes_foreign_departments():
    hospital = HospitalProfile.objects.create(hospital_code="REQ-HOSP", hospital_name="Request hospital")
    other = HospitalProfile.objects.create(hospital_code="REQ-EXT", hospital_name="Other hospital")
    own = Department.objects.create(hospital=hospital, code="OWN", name="Own department")
    foreign = Department.objects.create(hospital=other, code="EXT", name="Other department")
    client, user = _procurement_api_client(
        username="hospital-procurement-scope", workspace_slug="supply-chain", department=own,
        permissions=(("requisitions", PermissionAction.VIEW), ("requisitions", PermissionAction.CREATE)),
    )
    PurchaseRequisition.objects.create(department=own, requested_by=user)
    PurchaseRequisition.objects.create(department=foreign, requested_by=user)
    lookup = client.get("/api/v1/procurement/requisition-departments/")
    assert lookup.status_code == 200
    assert [row["id"] for row in lookup.json()["data"]] == [str(own.id)]
    listing = client.get("/api/v1/procurement/requisitions/")
    assert listing.status_code == 200
    assert [row["department_id"] for row in listing.json()["data"]] == [str(own.id)]
    denied = client.post("/api/v1/procurement/requisitions/", {
        "department_id": str(foreign.id), "lines": [{"description": "Synthetic", "quantity": "1", "unit_of_measure": "box"}],
    }, format="json")
    assert denied.status_code == 403


@pytest.mark.django_db
def test_requisition_list_is_limited_to_the_authorized_department(
    department_requisition_context,
):
    context = department_requisition_context
    url = "/api/v1/procurement/requisitions/"

    own_department_response = context.client.get(url)
    assert own_department_response.status_code == 200
    assert [item["id"] for item in own_department_response.data["data"]] == [
        str(context.own_requisition.id)
    ]

    other_department_response = context.client.get(
        url, {"department_id": str(context.other_department.id)}
    )
    assert other_department_response.status_code == 403


@pytest.mark.django_db
def test_requisition_detail_hides_another_departments_requisition(
    department_requisition_context,
):
    context = department_requisition_context
    response = context.client.get(
        f"/api/v1/procurement/requisitions/{context.other_requisition.id}/"
    )
    assert response.status_code == 403
    assert b"Other department request" not in response.content


@pytest.mark.django_db
def test_requisition_creation_is_limited_to_the_authorized_department(
    department_requisition_context,
):
    context = department_requisition_context
    url = "/api/v1/procurement/requisitions/"
    payload = {
        "department_id": str(context.authorized_department.id),
        "justification": "Authorized department request",
        "lines": [
            {"description": "Gloves", "quantity": "1", "unit_of_measure": "box"}
        ],
    }
    authorized = context.client.post(url, payload, format="json")
    assert authorized.status_code == 201, authorized.content
    assert authorized.data["data"]["department_id"] == str(context.authorized_department.id)

    payload["department_id"] = str(context.other_department.id)
    payload["justification"] = "Attempted cross-department request"
    initial_count = PurchaseRequisition.objects.count()

    denied = context.client.post(url, payload, format="json")

    assert denied.status_code == 403
    assert PurchaseRequisition.objects.count() == initial_count


@pytest.mark.django_db
def test_quotation_comparison_and_listing_are_department_scoped(
    related_department_procurement_context,
):
    context = related_department_procurement_context
    list_url = "/api/v1/procurement/quotations/"

    listed = context.client.get(list_url)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.data["data"]] == [
        str(context.own_quotation.id)
    ]
    assert context.client.get(
        list_url, {"requisition_id": str(context.other_requisition.id)}
    ).status_code == 403

    own_comparison = context.client.get(
        f"/api/v1/procurement/quotations/compare/{context.own_requisition.id}/"
    )
    assert own_comparison.status_code == 200
    foreign_comparison = context.client.get(
        f"/api/v1/procurement/quotations/compare/{context.other_requisition.id}/"
    )
    assert foreign_comparison.status_code == 403


@pytest.mark.django_db
def test_quotation_creation_is_limited_to_the_authorized_department(
    related_department_procurement_context,
):
    context = related_department_procurement_context
    context.own_requisition.status = RequisitionStatus.SUBMITTED
    context.own_requisition.save(update_fields=["status"])
    context.other_requisition.status = RequisitionStatus.SUBMITTED
    context.other_requisition.save(update_fields=["status"])
    url = "/api/v1/procurement/quotations/"
    payload = {
        "requisition_id": str(context.own_requisition.id),
        "supplier_id": str(context.supplier.id),
        "quotation_reference": "API-AUTHORIZED",
        "quoted_at": timezone.now().isoformat(),
        "lines": [
            {
                "requisition_line_id": str(context.own_line.id),
                "quantity": "2.000",
                "unit_price": "2.50",
            }
        ],
    }
    own_quote_response = context.client.post(url, payload, format="json")
    assert own_quote_response.status_code == 201, own_quote_response.content

    payload["requisition_id"] = str(context.other_requisition.id)
    payload["quotation_reference"] = "API-FOREIGN"
    payload["lines"] = [
        {
            "requisition_line_id": str(context.other_line.id),
            "quantity": "3.000",
            "unit_price": "2.50",
        }
    ]
    initial_count = SupplierQuotation.objects.count()
    denied = context.client.post(url, payload, format="json")
    assert denied.status_code == 403
    assert SupplierQuotation.objects.count() == initial_count


@pytest.mark.django_db
def test_purchase_order_listing_and_detail_are_department_scoped(
    related_department_procurement_context,
):
    context = related_department_procurement_context
    list_url = "/api/v1/procurement/orders/"

    listed = context.client.get(list_url)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.data["data"]] == [str(context.own_order.id)]
    assert context.client.get(f"{list_url}{context.own_order.id}/").status_code == 200
    foreign_detail = context.client.get(f"{list_url}{context.other_order.id}/")
    assert foreign_detail.status_code == 403
    assert b"Other department request" not in foreign_detail.content

    payload = {
        "supplier_id": str(context.supplier.id),
        "requisition_id": str(context.other_requisition.id),
        "quotation_id": str(context.other_quotation.id),
        "lines": [
            {
                "requisition_line_id": str(context.other_line.id),
                "description": context.other_line.description,
                "quantity": "3.000",
                "unit_of_measure": context.other_line.unit_of_measure,
                "unit_price": "2.50",
            }
        ],
    }
    count_before = PurchaseOrder.objects.count()
    denied_create = context.client.post(list_url, payload, format="json")
    assert denied_create.status_code == 403
    assert PurchaseOrder.objects.count() == count_before


@pytest.mark.django_db
def test_department_scope_cannot_access_global_supplier_records(
    related_department_procurement_context,
):
    context = related_department_procurement_context
    url = "/api/v1/procurement/suppliers/"
    initial_count = Supplier.objects.count()

    listed = context.client.get(url)
    denied_create = context.client.post(
        url,
        {"supplier_code": "DEPT-SUPPLIER", "name": "Department Supplier"},
        format="json",
    )

    assert listed.status_code == 403
    assert denied_create.status_code == 403
    assert Supplier.objects.count() == initial_count


@pytest.mark.django_db
def test_goods_receipt_routes_are_department_scoped(
    related_department_procurement_context,
):
    context = related_department_procurement_context
    list_url = "/api/v1/procurement/goods-receipts/"

    listed = context.client.get(list_url)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.data["data"]] == [str(context.own_receipt.id)]
    assert context.client.get(
        list_url, {"purchase_order_id": str(context.other_order.id)}
    ).status_code == 403
    assert context.client.get(f"{list_url}{context.own_receipt.id}/").status_code == 200
    assert context.client.get(f"{list_url}{context.other_receipt.id}/").status_code == 403

    receipt_payload = {
        "purchase_order_id": str(context.own_order.id),
        "delivery_reference": "API-OWN-RECEIPT",
        "received_at": timezone.now().isoformat(),
        "lines": [
            {
                "purchase_order_line_id": str(context.own_order_line.id),
                "quantity_received": "1.000",
            }
        ],
    }
    created = context.client.post(list_url, receipt_payload, format="json")
    assert created.status_code == 201, created.content

    receipt_payload["purchase_order_id"] = str(context.other_order.id)
    receipt_payload["delivery_reference"] = "API-FOREIGN-RECEIPT"
    receipt_payload["lines"] = [
        {
            "purchase_order_line_id": str(context.other_order_line.id),
            "quantity_received": "1.000",
        }
    ]
    count_before = GoodsReceipt.objects.count()
    denied_create = context.client.post(list_url, receipt_payload, format="json")
    assert denied_create.status_code == 403
    assert GoodsReceipt.objects.count() == count_before

    inspect_url = f"{list_url}{context.own_receipt.id}/inspect/"
    missing_mapping = context.client.post(
        inspect_url,
        {"lines": [{"receipt_line_id": str(context.own_receipt_line.id), "result": "passed"}]},
        format="json",
    )
    assert missing_mapping.status_code == 409
    context.own_receipt_line.refresh_from_db()
    assert context.own_receipt_line.inspection_status == ReceiptInspectionStatus.PENDING
    own_inspection = context.client.post(
        inspect_url,
        {"post_to_inventory": False, "lines": [{"receipt_line_id": str(context.own_receipt_line.id), "result": "passed"}]},
        format="json",
    )
    assert own_inspection.status_code == 200, own_inspection.content
    foreign_inspection = context.client.post(
        f"{list_url}{context.other_receipt.id}/inspect/",
        {"post_to_inventory": False, "lines": [{"receipt_line_id": str(context.other_receipt_line.id), "result": "passed"}]},
        format="json",
    )
    assert foreign_inspection.status_code == 403
    context.other_receipt_line.refresh_from_db()
    assert context.other_receipt_line.inspection_status == ReceiptInspectionStatus.PENDING


@pytest.mark.django_db
def test_supplier_invoice_routes_are_department_scoped(
    related_department_procurement_context,
):
    context = related_department_procurement_context
    list_url = "/api/v1/procurement/supplier-invoices/"

    listed = context.client.get(list_url)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.data["data"]] == [str(context.own_invoice.id)]
    assert context.client.get(
        list_url, {"purchase_order_id": str(context.other_order.id)}
    ).status_code == 403
    assert context.client.get(
        f"{list_url}{context.own_invoice.id}/match/"
    ).status_code == 200
    assert context.client.get(
        f"{list_url}{context.other_invoice.id}/match/"
    ).status_code == 403

    invoice_payload = {
        "purchase_order_id": str(context.own_order.id),
        "invoice_number": "API-OWN-INVOICE",
        "invoice_date": "2026-12-12",
        "submitted_amount": "5.00",
        "lines": [
            {
                "purchase_order_line_id": str(context.own_order_line.id),
                "invoiced_quantity": "2.000",
                "unit_price": "2.50",
            }
        ],
    }
    created = context.client.post(list_url, invoice_payload, format="json")
    assert created.status_code == 201, created.content

    invoice_payload["purchase_order_id"] = str(context.other_order.id)
    invoice_payload["invoice_number"] = "API-FOREIGN-INVOICE"
    invoice_payload["lines"] = [
        {
            "purchase_order_line_id": str(context.other_order_line.id),
            "invoiced_quantity": "2.000",
            "unit_price": "2.50",
        }
    ]
    count_before = SupplierInvoice.objects.count()
    denied_create = context.client.post(list_url, invoice_payload, format="json")
    assert denied_create.status_code == 403
    assert SupplierInvoice.objects.count() == count_before


@pytest.mark.django_db
def test_explicit_hospital_scope_retains_cross_department_procurement_access(
    related_department_procurement_context,
):
    context = related_department_procurement_context
    hospital_client, _ = _procurement_api_client(
        username="hospital-procurement-user",
        workspace_slug="supply-chain",
        role_code="R-01",
        permission_scope=ScopeType.HOSPITAL,
        permissions=(
            ("requisitions", PermissionAction.VIEW),
            ("quotations", PermissionAction.VIEW),
            ("purchase_orders", PermissionAction.VIEW),
            ("suppliers", PermissionAction.VIEW),
            ("suppliers", PermissionAction.CREATE),
            ("goods_receipts", PermissionAction.VIEW),
            ("goods_receipts", PermissionAction.CREATE),
            ("inspections", PermissionAction.CREATE),
            ("supplier_invoices", PermissionAction.VIEW),
            ("supplier_invoices", PermissionAction.CREATE),
        ),
    )

    requisitions = hospital_client.get("/api/v1/procurement/requisitions/")
    assert requisitions.status_code == 200
    assert len(requisitions.data["data"]) == 2
    quotations = hospital_client.get("/api/v1/procurement/quotations/")
    assert quotations.status_code == 200
    assert len(quotations.data["data"]) == 2
    comparison = hospital_client.get(
        f"/api/v1/procurement/quotations/compare/{context.other_requisition.id}/"
    )
    assert comparison.status_code == 200
    orders = hospital_client.get("/api/v1/procurement/orders/")
    assert orders.status_code == 200
    assert len(orders.data["data"]) == 2
    foreign_order = hospital_client.get(
        f"/api/v1/procurement/orders/{context.other_order.id}/"
    )
    assert foreign_order.status_code == 200

    suppliers_url = "/api/v1/procurement/suppliers/"
    assert hospital_client.get(suppliers_url).status_code == 200
    supplier_create = hospital_client.post(
        suppliers_url,
        {"supplier_code": "HOSPITAL-SCOPE-SUP", "name": "Hospital Scope Supplier"},
        format="json",
    )
    assert supplier_create.status_code == 201, supplier_create.content

    receipts_url = "/api/v1/procurement/goods-receipts/"
    receipt_list = hospital_client.get(receipts_url)
    assert receipt_list.status_code == 200
    assert len(receipt_list.data["data"]) == 2
    assert hospital_client.get(f"{receipts_url}{context.other_receipt.id}/").status_code == 200
    receipt_inspection = hospital_client.post(
        f"{receipts_url}{context.other_receipt.id}/inspect/",
        {"post_to_inventory": False, "lines": [{"receipt_line_id": str(context.other_receipt_line.id), "result": "passed"}]},
        format="json",
    )
    assert receipt_inspection.status_code == 200, receipt_inspection.content
    hospital_receipt = hospital_client.post(
        receipts_url,
        {
            "purchase_order_id": str(context.other_order.id),
            "delivery_reference": "HOSPITAL-SCOPE-RECEIPT",
            "received_at": timezone.now().isoformat(),
            "lines": [
                {
                    "purchase_order_line_id": str(context.other_order_line.id),
                    "quantity_received": "1.000",
                }
            ],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="scope-receipt-1",
    )
    assert hospital_receipt.status_code == 201, hospital_receipt.content
    hospital_receipt_id = hospital_receipt.data["data"]["id"]
    hospital_receipt_line = GoodsReceiptLine.objects.get(
        goods_receipt_id=hospital_receipt_id,
        purchase_order_line=context.other_order_line,
    )
    accepted_inspection = hospital_client.post(
        f"{receipts_url}{hospital_receipt_id}/inspect/",
        {
            "post_to_inventory": False,
            "lines": [
                {
                    "receipt_line_id": str(hospital_receipt_line.id),
                    "result": "passed",
                }
            ],
        },
        format="json",
    )
    assert accepted_inspection.status_code == 200, accepted_inspection.content
    hospital_receipt_line.refresh_from_db()
    assert hospital_receipt_line.effective_accepted_quantity() == Decimal("1.000")

    invoices_url = "/api/v1/procurement/supplier-invoices/"
    invoice_list = hospital_client.get(invoices_url)
    assert invoice_list.status_code == 200
    assert len(invoice_list.data["data"]) == 2
    assert hospital_client.get(
        f"{invoices_url}{context.other_invoice.id}/match/"
    ).status_code == 200
    hospital_invoice = hospital_client.post(
        invoices_url,
        {
            "purchase_order_id": str(context.other_order.id),
            "invoice_number": "HOSPITAL-SCOPE-INVOICE",
            "invoice_date": "2026-12-12",
            "submitted_amount": "2.50",
            "lines": [
                {
                    "purchase_order_line_id": str(context.other_order_line.id),
                    "invoiced_quantity": "1.000",
                    "unit_price": "2.50",
                }
            ],
        },
        format="json",
    )
    assert hospital_invoice.status_code == 201, hospital_invoice.content


@pytest.mark.django_db
def test_receipt_requires_approved_po_and_enforces_quantity_without_stock_posting(procurement_records):
    context = procurement_records
    supplier = Supplier.objects.create(supplier_code="SUP-2", name="Supplier Two")
    order = PurchaseOrder.objects.create(supplier=supplier, created_by=context.user)
    line = PurchaseOrderLine.objects.create(
        purchase_order=order,
        description="Masks",
        quantity=Decimal("5"),
        unit_of_measure="box",
        unit_price=Decimal("1.00"),
    )
    data = {
        "delivery_reference": "DEL-1",
        "received_at": datetime(2026, 12, 1, tzinfo=UTC),
        "purchase_order_id": order.id,
        "lines": [{"purchase_order_line_id": line.id, "quantity_received": Decimal("5")}],
    }
    with patch("apps.procurement.services._audit") as audit_mock:
        with pytest.raises(ValidationError, match="approved purchase order"):
            create_goods_receipt(request=context.request, data={**data, "lines": [dict(data["lines"][0])]})
        order.status = PurchaseOrderStatus.APPROVED
        order.save(update_fields=["status"])
        receipt = create_goods_receipt(
            request=context.request,
            data={**data, "lines": [dict(data["lines"][0])]},
        )
        receipt_line = receipt.lines.get()
        audit_mock.reset_mock()
        with pytest.raises(ValidationError, match="inspected once per request"):
            inspect_goods_receipt(
                request=context.request,
                receipt=receipt,
                lines_data=[
                    {"receipt_line_id": receipt_line.id, "result": "passed"},
                    {"receipt_line_id": receipt_line.id, "result": "quarantined"},
                ],
            )
        receipt_line.refresh_from_db()
        assert receipt_line.inspection_status == ReceiptInspectionStatus.PENDING
        audit_mock.assert_not_called()
        inspect_goods_receipt(
            request=context.request,
            receipt=receipt,
            post_to_inventory=False,
            lines_data=[{"receipt_line_id": receipt_line.id, "result": "passed"}],
        )
        receipt_line.refresh_from_db()
        assert receipt_line.inspection_status == ReceiptInspectionStatus.PASSED
        with pytest.raises(ValidationError, match="cannot exceed the ordered quantity"):
            create_goods_receipt(
                request=context.request,
                data={**data, "delivery_reference": "DEL-2", "lines": [dict(data["lines"][0])]},
            )
    assert GoodsReceiptLine.objects.count() == 1
    assert not hasattr(order, "inventory_transactions")


@pytest.mark.django_db
def test_invoice_matching_reports_exact_variances_without_tolerance_or_posting(procurement_records):
    context = procurement_records
    supplier = Supplier.objects.create(supplier_code="SUP-3", name="Supplier Three")
    order = PurchaseOrder.objects.create(supplier=supplier, created_by=context.user)
    po_line = PurchaseOrderLine.objects.create(
        purchase_order=order,
        description="Gauze",
        quantity=Decimal("2"),
        unit_of_measure="pack",
        unit_price=Decimal("3.00"),
    )
    invoice = SupplierInvoice.objects.create(
        supplier=supplier,
        purchase_order=order,
        invoice_number="INV-1",
        invoice_date=date(2026, 12, 1),
        submitted_amount=Decimal("6.00"),
        recorded_by=context.user,
    )
    SupplierInvoiceLine.objects.create(
        invoice=invoice,
        purchase_order_line=po_line,
        invoiced_quantity=Decimal("2"),
        unit_price=Decimal("3.00"),
    )
    with patch("apps.procurement.services._audit"):
        goods_receipt = GoodsReceipt.objects.create(
            id="7f24d93d-810c-4f8a-a8e1-08d547e69df1",
            purchase_order=order,
            received_at=datetime(2026, 12, 1, tzinfo=UTC),
            received_by=context.user,
        )
    GoodsReceiptLine.objects.create(
        goods_receipt=goods_receipt,
        purchase_order_line=po_line,
        quantity_received=Decimal("2"),
        inspection_status=ReceiptInspectionStatus.PASSED,
    )
    comparison = compare_supplier_invoice(invoice)
    assert comparison["comparison_result"] == "exact_match"
    assert comparison["variance_tolerance_applied"] is False
    assert comparison["posting_status"] == "not_posted"


# ---------------------------------------------------------------------------
# Comprehensive FR-PRO Approval Policy, RFQ, GRN->FR-INV, Returns, AP & Concurrency Tests
# ---------------------------------------------------------------------------


def _pro_client_with_v4(
    *,
    username: str,
    role_code: str,
    workspace_slug: str = "supply-chain",
    perms: list[tuple[str, str, str]] = (),
    department=None,
    permission_scope: str = ScopeType.HOSPITAL,
):
    from datetime import timedelta

    from apps.iam.management.commands.seed_demo import V4_PORTALS

    portal = next(p for p in V4_PORTALS if p["slug"] == workspace_slug)
    workspace, _ = Workspace.objects.get_or_create(
        slug=workspace_slug,
        defaults={
            "portal_index": portal["index"],
            "name": portal["name"],
            "audience": portal["audience"],
            "requires_grant": portal["requires_grant"],
            "is_enabled": True,
        },
    )
    user = User.objects.create_user(
        username=username,
        password="ProcurementTest!2026",
        first_name=username,
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    role, _ = Role.objects.get_or_create(
        code=role_code, defaults={"name": f"Role {role_code}", "is_active": True}
    )
    for mod, res, act in perms:
        p, _ = Permission.objects.get_or_create(
            module_code=mod, resource_code=res, action=act
        )
        RolePermission.objects.get_or_create(
            role=role, permission=p, scope_type=permission_scope
        )
    now = timezone.now()
    ur = UserRole.objects.create(
        user=user,
        role=role,
        department=department,
        valid_from=now - timedelta(minutes=1),
        assigned_by=user,
        is_active=True,
    )
    grant = WorkspaceGrant.objects.create(
        user_role=ur,
        workspace=workspace,
        valid_from=now - timedelta(minutes=1),
        approved_by=user,
    )
    c = APIClient()
    c.force_authenticate(user=user, token=SimpleNamespace(active_grant_id=grant.id))
    return c, user


@pytest.mark.django_db
def test_pro_policy_maker_checker_rfq_grn_inv_posting_returns_and_ap_handoff():
    from datetime import timedelta

    from apps.common.exceptions import NextCareApiError
    from apps.integration.models import IntegrationOutbox
    from apps.inventory.models import InventoryItem, StockBatch, StockMovement, Store
    from apps.procurement.contracts import acknowledge_ap_posting_contract
    from apps.procurement.models import AccountsPayableHandoff, ApHandoffStatus

    hospital = HospitalProfile.objects.create(
        hospital_code="PRO-HOSP",
        hospital_name="Procurement Hospital",
        registration_number="PRO-REG-01",
        district="Demo",
        state="AP",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
        is_active=True,
    )
    dept = Department.objects.create(hospital=hospital, code="SURG", name="Surgery")

    pro_perms = [
        ("FR-PRO", "approval_policies", PermissionAction.VIEW),
        ("FR-PRO", "approval_policies", PermissionAction.CONFIGURE),
        ("FR-PRO", "approval_policies", PermissionAction.APPROVE),
        ("FR-PRO", "suppliers", PermissionAction.VIEW),
        ("FR-PRO", "suppliers", PermissionAction.CREATE),
        ("FR-PRO", "suppliers", PermissionAction.UPDATE),
        ("FR-PRO", "requisitions", PermissionAction.VIEW),
        ("FR-PRO", "requisitions", PermissionAction.CREATE),
        ("FR-PRO", "requisitions", PermissionAction.UPDATE),
        ("FR-PRO", "requisitions", PermissionAction.APPROVE),
        ("FR-PRO", "requisitions", PermissionAction.REJECT),
        ("FR-PRO", "quotations", PermissionAction.VIEW),
        ("FR-PRO", "quotations", PermissionAction.CREATE),
        ("FR-PRO", "purchase_orders", PermissionAction.VIEW),
        ("FR-PRO", "purchase_orders", PermissionAction.CREATE),
        ("FR-PRO", "purchase_orders", PermissionAction.UPDATE),
        ("FR-PRO", "purchase_orders", PermissionAction.APPROVE),
        ("FR-PRO", "purchase_orders", PermissionAction.REJECT),
        ("FR-PRO", "goods_receipts", PermissionAction.VIEW),
        ("FR-PRO", "goods_receipts", PermissionAction.CREATE),
        ("FR-PRO", "inspections", PermissionAction.CREATE),
        ("FR-PRO", "returns", PermissionAction.VIEW),
        ("FR-PRO", "returns", PermissionAction.CREATE),
        ("FR-PRO", "returns", PermissionAction.UPDATE),
        ("FR-PRO", "supplier_invoices", PermissionAction.VIEW),
        ("FR-PRO", "supplier_invoices", PermissionAction.CREATE),
        ("FR-PRO", "supplier_invoices", PermissionAction.APPROVE),
        ("FR-PRO", "reports", PermissionAction.VIEW),
    ]
    maker_c, _maker = _pro_client_with_v4(
        username="pro.maker", role_code="R-13", perms=pro_perms
    )
    checker_c, _checker = _pro_client_with_v4(
        username="pro.checker", role_code="R-01", perms=pro_perms
    )

    store = Store.objects.create(
        hospital=hospital, store_code="CENT-PRO", name="Central Store", store_type="central"
    )
    sku = InventoryItem.objects.create(
        item_code="SUT-PRO-01",
        item_name="Silk Suture 2-0",
        category="Surgical",
        unit_of_measure="box",
        reorder_level=Decimal("2.000"),
        is_batch_tracked=True,
        is_expiry_tracked=True,
    )

    # 1. Configure & approve policy under maker-checker (self-approval forbidden)
    pol = maker_c.post(
        "/api/v1/procurement/approval-policies/",
        {
            "policy_code": "PRO-STD-2026",
            "name": "Standard Hospital Policy",
            "max_requisition_amount": "10000.00",
            "max_po_amount": "5000.00",
            "require_maker_checker": True,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="pol-create-1",
    )
    assert pol.status_code == 201, pol.content
    assert pol.json()["data"]["managed_by_administration"] is False
    pol_id = pol.json()["data"]["id"]
    assert (
        maker_c.post(
            f"/api/v1/procurement/approval-policies/{pol_id}/approve/",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY="pol-self-app",
        ).status_code
        == 403
    )
    pol_app = checker_c.post(
        f"/api/v1/procurement/approval-policies/{pol_id}/approve/",
        {"notes": "Board approved"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="pol-chk-app",
    )
    assert pol_app.status_code == 200, pol_app.content

    # 2. Supplier create + update
    sup1 = maker_c.post(
        "/api/v1/procurement/suppliers/",
        {"supplier_code": "MED-SUP-1", "name": "MedTech India"},
        format="json",
    )
    assert sup1.status_code == 201, sup1.content
    sup1_id = sup1.json()["data"]["id"]
    sup2 = maker_c.post(
        "/api/v1/procurement/suppliers/",
        {"supplier_code": "MED-SUP-2", "name": "Uninvited Vendor"},
        format="json",
    )
    sup2_id = sup2.json()["data"]["id"]
    assert (
        maker_c.patch(
            f"/api/v1/procurement/suppliers/{sup1_id}/",
            {"gstin": "37ABCDE1234F1Z5", "payment_terms_days": 30},
            format="json",
        ).status_code
        == 200
    )

    # 3. Requisition -> submit -> maker-checker approval
    req_res = maker_c.post(
        "/api/v1/procurement/requisitions/",
        {
            "department_id": str(dept.id),
            "justification": "OT replenishment",
            "lines": [
                {
                    "inventory_item_id": str(sku.id),
                    "description": "Silk Suture 2-0",
                    "quantity": "10.000",
                    "unit_of_measure": "box",
                    "estimated_unit_price": "100.00",
                }
            ],
        },
        format="json",
    )
    assert req_res.status_code == 201, req_res.content
    req_id = req_res.json()["data"]["id"]
    req_line_id = req_res.json()["data"]["lines"][0]["id"]
    assert maker_c.post(f"/api/v1/procurement/requisitions/{req_id}/submit/").status_code == 200
    assert maker_c.post(f"/api/v1/procurement/requisitions/{req_id}/approve/").status_code == 403
    assert checker_c.post(f"/api/v1/procurement/requisitions/{req_id}/approve/").status_code == 200

    # 4. RFQ + quotation comparison + selection
    rfq_res = maker_c.post(
        "/api/v1/procurement/rfqs/",
        {
            "requisition_id": req_id,
            "title": "Q4 Suture RFQ",
            "invited_supplier_ids": [sup1_id],
        },
        format="json",
    )
    assert rfq_res.status_code == 201, rfq_res.content
    rfq_id = rfq_res.json()["data"]["id"]
    assert (
        maker_c.post(
            "/api/v1/procurement/quotations/",
            {
                "rfq_id": rfq_id,
                "requisition_id": req_id,
                "supplier_id": sup2_id,
                "quotation_reference": "Q-UNINVITED",
                "quoted_at": timezone.now().isoformat(),
                "lines": [{"requisition_line_id": req_line_id, "quantity": "10.000", "unit_price": "100.00"}],
            },
            format="json",
        ).status_code
        == 400
    )
    q1 = maker_c.post(
        "/api/v1/procurement/quotations/",
        {
            "rfq_id": rfq_id,
            "requisition_id": req_id,
            "supplier_id": sup1_id,
            "quotation_reference": "Q-INVITED-1",
            "quoted_at": timezone.now().isoformat(),
            "lines": [{"requisition_line_id": req_line_id, "quantity": "10.000", "unit_price": "100.00"}],
        },
        format="json",
    )
    assert q1.status_code == 201, q1.content
    q1_id = q1.json()["data"]["id"]
    assert maker_c.post(f"/api/v1/procurement/quotations/{q1_id}/select/").status_code == 200
    assert maker_c.post(f"/api/v1/procurement/rfqs/{rfq_id}/close/").status_code == 200

    # 5. PO limit gate + approval + GRN partial acceptance -> exact-once FR-INV stock posting
    big_po = maker_c.post(
        "/api/v1/procurement/orders/",
        {
            "supplier_id": sup1_id,
            "target_store_id": str(store.id),
            "lines": [
                {
                    "inventory_item_id": str(sku.id),
                    "description": "High value PO",
                    "quantity": "10.000",
                    "unit_of_measure": "box",
                    "unit_price": "600.00",
                }
            ],
        },
        format="json",
    )
    big_po_id = big_po.json()["data"]["id"]
    assert maker_c.post(f"/api/v1/procurement/orders/{big_po_id}/submit/").status_code == 200
    assert checker_c.post(f"/api/v1/procurement/orders/{big_po_id}/approve/").status_code == 403

    po_res = maker_c.post(
        "/api/v1/procurement/orders/",
        {
            "supplier_id": sup1_id,
            "requisition_id": req_id,
            "quotation_id": q1_id,
            "target_store_id": str(store.id),
            "lines": [
                {
                    "requisition_line_id": req_line_id,
                    "inventory_item_id": str(sku.id),
                    "description": "Silk Suture 2-0",
                    "quantity": "10.000",
                    "unit_of_measure": "box",
                    "unit_price": "100.00",
                }
            ],
        },
        format="json",
    )
    assert po_res.status_code == 201, po_res.content
    po_id = po_res.json()["data"]["id"]
    po_line_id = po_res.json()["data"]["lines"][0]["id"]
    assert maker_c.post(f"/api/v1/procurement/orders/{po_id}/submit/").status_code == 200
    assert maker_c.post(f"/api/v1/procurement/orders/{po_id}/approve/").status_code == 403
    assert checker_c.post(f"/api/v1/procurement/orders/{po_id}/approve/").status_code == 200

    grn_res = maker_c.post(
        "/api/v1/procurement/goods-receipts/",
        {
            "purchase_order_id": po_id,
            "target_store_id": str(store.id),
            "delivery_reference": "CHALLAN-99",
            "received_at": timezone.now().isoformat(),
            "lines": [
                {
                    "purchase_order_line_id": po_line_id,
                    "quantity_received": "6.000",
                    "batch_number": "SUT-B1",
                    "expiry_date": (timezone.now().date() + timedelta(days=180)).isoformat(),
                }
            ],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="policy-grn-1",
    )
    assert grn_res.status_code == 201, grn_res.content
    grn_id = grn_res.json()["data"]["id"]
    grn_line_id = grn_res.json()["data"]["lines"][0]["id"]
    assert maker_c.post(f"/api/v1/procurement/orders/{po_id}/cancel/").status_code == 409

    # Inspect: 4 accepted -> FR-INV receipt once, 1 quarantined, 1 rejected
    insp_res = maker_c.post(
        f"/api/v1/procurement/goods-receipts/{grn_id}/inspect/",
        {
            "post_to_inventory": True,
            "lines": [
                {
                    "receipt_line_id": grn_line_id,
                    "result": "partially_accepted",
                    "accepted_quantity": "4.000",
                    "quarantined_quantity": "1.000",
                    "rejected_quantity": "1.000",
                    "note": "1 damaged, 1 held for QA",
                }
            ],
        },
        format="json",
    )
    assert insp_res.status_code == 200, insp_res.content
    insp_line = insp_res.json()["data"]["lines"][0]
    assert insp_line["inventory_posted"] is True
    assert insp_line["inventory_movement_number"].startswith("INVMOV-")

    batch = StockBatch.objects.get(store=store, inventory_item=sku, batch_number="SUT-B1")
    assert batch.quantity_on_hand == Decimal("4.000")
    assert StockMovement.objects.filter(stock_batch=batch).count() == 1
    assert (
        maker_c.post(
            f"/api/v1/procurement/goods-receipts/{grn_id}/post-inventory/",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY="repost-deny-1",
        ).status_code
        == 409
    )

    # 6. Purchase Return for rejected qty (cannot exceed defective qty) + dispatch
    over_ret = maker_c.post(
        "/api/v1/procurement/returns/",
        {
            "goods_receipt_id": grn_id,
            "reason": "Too much",
            "lines": [{"goods_receipt_line_id": grn_line_id, "return_source": "rejected", "quantity_returned": "2.000"}],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="ret-over-1",
    )
    assert over_ret.status_code == 409, over_ret.content

    ret_ok = maker_c.post(
        "/api/v1/procurement/returns/",
        {
            "goods_receipt_id": grn_id,
            "reason": "Torn outer seal",
            "lines": [{"goods_receipt_line_id": grn_line_id, "return_source": "rejected", "quantity_returned": "1.000"}],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="ret-ok-1",
    )
    assert ret_ok.status_code == 201, ret_ok.content
    ret_id = ret_ok.json()["data"]["id"]
    disp = maker_c.post(
        f"/api/v1/procurement/returns/{ret_id}/dispatch/",
        {"dispatch_reference": "DOCKET-77"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="ret-disp-1",
    )
    assert disp.status_code == 200, disp.content

    # 7. Supplier Invoice matching accepted qty -> AP Handoff contract (not posted until FR-FIN)
    inv_res = maker_c.post(
        "/api/v1/procurement/supplier-invoices/",
        {
            "purchase_order_id": po_id,
            "invoice_number": "SUP1-INV-001",
            "invoice_date": timezone.now().date().isoformat(),
            "submitted_amount": "400.00",
            "lines": [
                {
                    "purchase_order_line_id": po_line_id,
                    "invoiced_quantity": "4.000",
                    "unit_price": "100.00",
                }
            ],
        },
        format="json",
    )
    assert inv_res.status_code == 201, inv_res.content
    inv_id = inv_res.json()["data"]["id"]
    match = maker_c.get(f"/api/v1/procurement/supplier-invoices/{inv_id}/match/")
    assert match.status_code == 200, match.content
    assert match.json()["data"]["comparison_result"] == "exact_match"

    ap_res = maker_c.post(
        f"/api/v1/procurement/supplier-invoices/{inv_id}/handoff-ap/",
        {"notes": "Ready for finance AP"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="ap-handoff-1",
    )
    assert ap_res.status_code == 201, ap_res.content
    ap_data = ap_res.json()["data"]
    assert ap_data["status"] == ApHandoffStatus.PENDING_FINANCE_INTEGRATION
    assert ap_data["return_credit_amount"] == "0.00"
    assert ap_data["net_payable_amount"] == "400.00"
    assert IntegrationOutbox.objects.filter(
        event_type="procurement.ap_invoice_ready.v1",
        aggregate_id=ap_data["id"],
    ).exists()

    post_ap = maker_c.post(
        "/api/v1/procurement/returns/",
        {
            "goods_receipt_id": grn_id, "reason": "Accepted stock return",
            "lines": [{"goods_receipt_line_id": grn_line_id,
                       "return_source": "accepted", "quantity_returned": "1.000"}],
        },
        format="json", HTTP_IDEMPOTENCY_KEY="post-ap-return",
    )
    assert post_ap.status_code == 409, post_ap.content
    assert post_ap.json()["error"]["code"] == "AP_ADJUSTMENT_REQUIRED"
    handoff_obj = AccountsPayableHandoff.objects.get(id=ap_data["id"])
    with pytest.raises(NextCareApiError) as fin_exc:
        acknowledge_ap_posting_contract(
            handoff_id=handoff_obj.id,
            finance_reference="FIN-JRN-01",
            actor_user_id=_checker.id,
        )
    assert fin_exc.value.status_code == 424

    assert checker_c.get("/api/v1/procurement/reports/summary/").status_code == 200
    assert checker_c.get("/api/v1/procurement/reconciliation/").status_code == 200


@pytest.mark.django_db(transaction=True)
def test_pro_non_deletable_idempotency_rollback_concurrency_and_seed_demo(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from django.core.management import call_command
    from django.db import connections, transaction
    from django.test import override_settings

    from apps.administration.models import DocumentNumberSequence
    from apps.integration.models import IntegrationOutbox
    from apps.procurement.models import PurchaseReturn, PurchaseReturnStatus

    hospital = HospitalProfile.objects.create(
        hospital_code="PRO-CONC",
        hospital_name="Pro Concurrency",
        registration_number="PRO-REG-02",
        district="Demo",
        state="AP",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
        is_active=True,
    )
    dept = Department.objects.create(hospital=hospital, code="ICU", name="ICU")
    perms = [
        ("FR-PRO", "suppliers", PermissionAction.CREATE),
        ("FR-PRO", "goods_receipts", PermissionAction.VIEW),
        ("FR-PRO", "goods_receipts", PermissionAction.CREATE),
        ("FR-PRO", "inspections", PermissionAction.CREATE),
        ("FR-PRO", "returns", PermissionAction.VIEW),
        ("FR-PRO", "returns", PermissionAction.CREATE),
        ("FR-PRO", "returns", PermissionAction.UPDATE),
    ]
    client, user = _pro_client_with_v4(username="pro.conc", role_code="R-13", perms=perms)

    sup = Supplier.objects.create(hospital=hospital, supplier_code="CONC-SUP", name="Conc Supplier")
    req = PurchaseRequisition.objects.create(department=dept, requested_by=user)
    order = PurchaseOrder.objects.create(
        supplier=sup,
        requisition=req,
        created_by=user,
        status=PurchaseOrderStatus.APPROVED,
    )
    po_line = PurchaseOrderLine.objects.create(
        purchase_order=order,
        description="Gloves",
        quantity=Decimal("5.000"),
        unit_of_measure="box",
        unit_price=Decimal("20.00"),
    )

    # Concurrency guard on GRN receipt quantity cap (5.000 total; 4 threads request 3.000 each)
    def _grn_worker(idx: int) -> int:
        try:
            c = APIClient()
            grant = user.user_roles.first().workspace_grants.first()
            c.force_authenticate(user=user, token=SimpleNamespace(active_grant_id=grant.id))
            resp = c.post(
                "/api/v1/procurement/goods-receipts/",
                {
                    "purchase_order_id": str(order.id),
                    "delivery_reference": f"CH-{idx}",
                    "received_at": timezone.now().isoformat(),
                    "lines": [{"purchase_order_line_id": str(po_line.id), "quantity_received": "3.000"}],
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"concurrent-grn-{idx}",
            )
            return resp.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        codes = list(pool.map(_grn_worker, range(4)))
    assert codes.count(201) == 1, f"Expected single 201, got {codes}"
    assert GoodsReceiptLine.objects.filter(purchase_order_line=po_line).count() == 1

    # Inspect GRN as rejected so we can test return idempotency & outbox rollback
    grn = GoodsReceipt.objects.get(purchase_order=order)
    grn_line = grn.lines.get()
    assert (
        client.post(
            f"/api/v1/procurement/goods-receipts/{grn.id}/inspect/",
            {"lines": [{"receipt_line_id": str(grn_line.id), "result": "rejected"}]},
            format="json",
        ).status_code
        == 200
    )

    ret_payload = {
        "goods_receipt_id": str(grn.id),
        "reason": "Defective lot",
        "lines": [{"goods_receipt_line_id": str(grn_line.id), "return_source": "rejected", "quantity_returned": "3.000"}],
    }
    r1 = client.post(
        "/api/v1/procurement/returns/",
        ret_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="pro-ret-1",
    )
    r2 = client.post(
        "/api/v1/procurement/returns/",
        ret_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="pro-ret-1",
    )
    r3 = client.post(
        "/api/v1/procurement/returns/",
        {**ret_payload, "reason": "Changed"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="pro-ret-1",
    )
    assert r1.status_code == 201 and r2.status_code == 201
    assert r1.json()["data"]["id"] == r2.json()["data"]["id"]
    assert r3.status_code == 409
    ret_id = r1.json()["data"]["id"]

    # Rollback on outbox crash during return dispatch
    with monkeypatch.context() as mp:
        mp.setattr(
            IntegrationOutbox.objects,
            "create",
            lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("Outbox failure")),
        )
        client.raise_request_exception = False
        fail_disp = client.post(
            f"/api/v1/procurement/returns/{ret_id}/dispatch/",
            {"dispatch_reference": "D-ROLLBACK"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="pro-disp-rollback-1",
        )
        assert fail_disp.status_code == 500
    ret_obj = PurchaseReturn.objects.get(id=ret_id)
    assert ret_obj.status == PurchaseReturnStatus.DRAFT

    ok_disp = client.post(
        f"/api/v1/procurement/returns/{ret_id}/dispatch/",
        {"dispatch_reference": "D-ROLLBACK"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="pro-disp-rollback-1",
    )
    assert ok_disp.status_code == 200
    ret_obj.refresh_from_db()
    assert ret_obj.status == PurchaseReturnStatus.DISPATCHED

    # Non-deletable guards
    with transaction.atomic(), pytest.raises(PermissionError):
        sup.delete()
    with transaction.atomic(), pytest.raises(PermissionError):
        PurchaseOrder.objects.filter(id=order.id).delete()

    # seed_demo idempotency & R-03 DEPARTMENT scope invariant
    with override_settings(DEBUG=True):
        call_command("seed_demo")
        seq = DocumentNumberSequence.objects.get(document_type="PRO_PO", financial_year="2026-27")
        seq.current_value = 1099
        seq.save(update_fields=["current_value"])
        call_command("seed_demo")
    seq.refresh_from_db()
    assert seq.current_value == 1099
    r03_scopes = set(
        RolePermission.objects.filter(role__code="R-03").values_list("scope_type", flat=True)
    )
    assert r03_scopes == {ScopeType.DEPARTMENT}


@pytest.mark.django_db
def test_pro_accepted_inventory_returns_cumulative_grn_and_credit_reconciliation(monkeypatch):
    from datetime import timedelta

    from apps.integration.models import IntegrationOutbox
    from apps.inventory.models import (
        InventoryItem,
        StockBatch,
        StockMovement,
        StockMovementType,
        Store,
    )
    from apps.procurement.models import (
        ProcurementApprovalPolicy,
        PurchaseReturn,
        PurchaseReturnStatus,
    )

    hospital = HospitalProfile.objects.create(
        hospital_code="PRO-ACC",
        hospital_name="Accepted Return Hospital",
        registration_number="PRO-ACC-01",
        district="Demo",
        state="AP",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
        is_active=True,
    )
    dept_surg = Department.objects.create(hospital=hospital, code="SURG-A", name="Surgery A")
    dept_other = Department.objects.create(hospital=hospital, code="ORTH-B", name="Ortho B")

    perms = [
        ("FR-PRO", "suppliers", PermissionAction.VIEW),
        ("FR-PRO", "requisitions", PermissionAction.VIEW),
        ("FR-PRO", "purchase_orders", PermissionAction.VIEW),
        ("FR-PRO", "purchase_orders", PermissionAction.CREATE),
        ("FR-PRO", "purchase_orders", PermissionAction.APPROVE),
        ("FR-PRO", "goods_receipts", PermissionAction.VIEW),
        ("FR-PRO", "goods_receipts", PermissionAction.CREATE),
        ("FR-PRO", "inspections", PermissionAction.CREATE),
        ("FR-PRO", "returns", PermissionAction.VIEW),
        ("FR-PRO", "returns", PermissionAction.CREATE),
        ("FR-PRO", "returns", PermissionAction.UPDATE),
        ("FR-PRO", "supplier_invoices", PermissionAction.VIEW),
        ("FR-PRO", "supplier_invoices", PermissionAction.CREATE),
        ("FR-PRO", "supplier_invoices", PermissionAction.APPROVE),
    ]
    proc_c, proc_user = _pro_client_with_v4(
        username="pro.acc.user", role_code="R-13", perms=perms
    )
    other_dept_c, _other_user = _pro_client_with_v4(
        username="pro.other.dept",
        role_code="R-04",
        perms=[
            ("FR-PRO", "returns", PermissionAction.VIEW),
            ("FR-PRO", "returns", PermissionAction.CREATE),
            ("FR-PRO", "returns", PermissionAction.UPDATE),
        ],
        department=dept_other,
        permission_scope=ScopeType.DEPARTMENT,
    )

    ProcurementApprovalPolicy.objects.create(
        hospital=hospital,
        policy_code="PRO-ACC-POL",
        name="Active Policy Without Over-Receipt",
        max_po_amount=Decimal("50000.00"),
        require_maker_checker=True,
        is_approved=True,
        is_active=True,
        configured_by=proc_user,
    )

    sup = Supplier.objects.create(hospital=hospital, supplier_code="ACC-SUP", name="Accepted Supplier")
    store = Store.objects.create(hospital=hospital, store_code="STORE-ACC", name="Central", store_type="central")
    sku = InventoryItem.objects.create(
        item_code="IV-SET-01",
        item_name="IV Infusion Set",
        category="Consumable",
        unit_of_measure="box",
        reorder_level=Decimal("1.000"),
        is_batch_tracked=True,
        is_expiry_tracked=True,
    )
    req = PurchaseRequisition.objects.create(
        department=dept_surg, requested_by=proc_user, status=RequisitionStatus.APPROVED
    )
    po = PurchaseOrder.objects.create(
        supplier=sup,
        requisition=req,
        target_store=store,
        created_by=proc_user,
        status=PurchaseOrderStatus.APPROVED,
    )
    po_line = PurchaseOrderLine.objects.create(
        purchase_order=po,
        inventory_item=sku,
        description="IV Infusion Set",
        quantity=Decimal("10.000"),
        unit_of_measure="box",
        unit_price=Decimal("50.00"),
    )

    # 1. Cumulative partial GRNs cannot exceed approved PO quantity (6 + 4 = 10 OK; +1 rejected 400)
    grn1 = proc_c.post(
        "/api/v1/procurement/goods-receipts/",
        {
            "purchase_order_id": str(po.id),
            "delivery_reference": "PART-1",
            "received_at": timezone.now().isoformat(),
            "lines": [
                {
                    "purchase_order_line_id": str(po_line.id),
                    "quantity_received": "6.000",
                    "batch_number": "IV-LOT-1",
                    "expiry_date": (timezone.now().date() + timedelta(days=120)).isoformat(),
                }
            ],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="accepted-grn-1",
    )
    assert grn1.status_code == 201, grn1.content
    grn1_id = grn1.json()["data"]["id"]
    grn1_line_id = grn1.json()["data"]["lines"][0]["id"]

    grn2 = proc_c.post(
        "/api/v1/procurement/goods-receipts/",
        {
            "purchase_order_id": str(po.id),
            "delivery_reference": "PART-2",
            "received_at": timezone.now().isoformat(),
            "lines": [
                {
                    "purchase_order_line_id": str(po_line.id),
                    "quantity_received": "4.000",
                    "batch_number": "IV-LOT-2",
                    "expiry_date": (timezone.now().date() + timedelta(days=150)).isoformat(),
                }
            ],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="accepted-grn-2",
    )
    assert grn2.status_code == 201, grn2.content
    po.refresh_from_db()
    assert po.receipt_status == "received"

    grn3_over = proc_c.post(
        "/api/v1/procurement/goods-receipts/",
        {
            "purchase_order_id": str(po.id),
            "delivery_reference": "PART-OVER",
            "received_at": timezone.now().isoformat(),
            "lines": [
                {
                    "purchase_order_line_id": str(po_line.id),
                    "quantity_received": "1.000",
                    "batch_number": "IV-LOT-3",
                    "expiry_date": (timezone.now().date() + timedelta(days=150)).isoformat(),
                }
            ],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="accepted-grn-over",
    )
    assert grn3_over.status_code == 400, grn3_over.content

    # Unposted line cannot submit an accepted return
    grn2_line_id = grn2.json()["data"]["lines"][0]["id"]
    grn2_id = grn2.json()["data"]["id"]
    assert (
        proc_c.post(
            "/api/v1/procurement/returns/",
            {
                "goods_receipt_id": grn2_id,
                "reason": "Uninspected",
                "lines": [{"goods_receipt_line_id": grn2_line_id, "return_source": "accepted", "quantity_returned": "1.000"}],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="ret-unposted-1",
        ).status_code
        == 409
    )

    # Inspect remaining GRN #2 line as rejected so all GRN lines on the PO are finalized before 3-way matching
    insp2 = proc_c.post(
        f"/api/v1/procurement/goods-receipts/{grn2_id}/inspect/",
        {
            "post_to_inventory": False,
            "lines": [{"receipt_line_id": grn2_line_id, "result": "rejected"}],
        },
        format="json",
    )
    assert insp2.status_code == 200, insp2.content

    # 2. Inspect GRN #1 -> accept all 6 into FR-INV StockBatch (QOH=6.000)
    insp1 = proc_c.post(
        f"/api/v1/procurement/goods-receipts/{grn1_id}/inspect/",
        {"post_to_inventory": True, "lines": [{"receipt_line_id": grn1_line_id, "result": "passed"}]},
        format="json",
    )
    assert insp1.status_code == 200, insp1.content
    batch = StockBatch.objects.get(store=store, inventory_item=sku, batch_number="IV-LOT-1")
    assert batch.quantity_on_hand == Decimal("6.000")

    # Cross-department user cannot create purchase return on dept_surg GRN
    assert (
        other_dept_c.post(
            "/api/v1/procurement/returns/",
            {
                "goods_receipt_id": grn1_id,
                "reason": "Unauthorized dept",
                "lines": [{"goods_receipt_line_id": grn1_line_id, "return_source": "accepted", "quantity_returned": "1.000"}],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="ret-cross-dept",
        ).status_code
        == 403
    )

    # Reserve 4.000 units in FR-INV -> only 2.000 available; trying to return 3.000 must fail 409
    batch.reserved_quantity = Decimal("4.000")
    batch.save(update_fields=["reserved_quantity"])
    res_block = proc_c.post(
        "/api/v1/procurement/returns/",
        {
            "goods_receipt_id": grn1_id,
            "reason": "Exceeds unreserved balance",
            "lines": [{"goods_receipt_line_id": grn1_line_id, "return_source": "accepted", "quantity_returned": "3.000"}],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="ret-acc-reserved-block",
    )
    assert res_block.status_code == 409, res_block.content

    # Return 2.000 accepted units (fits unreserved 2.000); test atomic rollback on dispatch crash, then succeed
    ret_acc = proc_c.post(
        "/api/v1/procurement/returns/",
        {
            "goods_receipt_id": grn1_id,
            "reason": "Recall on partial accepted batch",
            "lines": [{"goods_receipt_line_id": grn1_line_id, "return_source": "accepted", "quantity_returned": "2.000"}],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="ret-acc-ok-1",
    )
    assert ret_acc.status_code == 201, ret_acc.content
    ret_acc_id = ret_acc.json()["data"]["id"]

    with monkeypatch.context() as mp:
        mp.setattr(
            IntegrationOutbox.objects,
            "create",
            lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("Outbox failure")),
        )
        proc_c.raise_request_exception = False
        fail_disp = proc_c.post(
            f"/api/v1/procurement/returns/{ret_acc_id}/dispatch/",
            {"dispatch_reference": "D-ACC-1"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="ret-acc-disp-1",
        )
        assert fail_disp.status_code == 500
    batch.refresh_from_db()
    assert batch.quantity_on_hand == Decimal("6.000")
    assert PurchaseReturn.objects.get(id=ret_acc_id).status == PurchaseReturnStatus.DRAFT

    ok_disp = proc_c.post(
        f"/api/v1/procurement/returns/{ret_acc_id}/dispatch/",
        {"dispatch_reference": "D-ACC-1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="ret-acc-disp-1",
    )
    assert ok_disp.status_code == 200, ok_disp.content
    disp_line = ok_disp.json()["data"]["lines"][0]
    assert disp_line["inventory_reversed"] is True
    assert disp_line["inventory_movement_number"].startswith("INVMOV-")

    batch.refresh_from_db()
    assert batch.quantity_on_hand == Decimal("4.000")
    assert StockMovement.objects.filter(
        stock_batch=batch, movement_type=StockMovementType.RETURN_OUT
    ).count() == 1

    # Duplicate dispatch blocked 409 (exact-once reversal)
    assert (
        proc_c.post(
            f"/api/v1/procurement/returns/{ret_acc_id}/dispatch/",
            {"dispatch_reference": "D-ACC-1"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="ret-acc-disp-dup",
        ).status_code
        == 409
    )

    # Release reservations, still cumulative return limit cannot exceed 6.000 accepted (2 returned + 5 = 7 > 6)
    batch.reserved_quantity = Decimal("0.000")
    batch.save(update_fields=["reserved_quantity"])
    cum_over = proc_c.post(
        "/api/v1/procurement/returns/",
        {
            "goods_receipt_id": grn1_id,
            "reason": "Cumulative limit breach",
            "lines": [{"goods_receipt_line_id": grn1_line_id, "return_source": "accepted", "quantity_returned": "5.000"}],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="ret-acc-cum-over",
    )
    assert cum_over.status_code == 409, cum_over.content

    # Supplier Invoice for gross accepted 6.000 (300.00) -> exact match + AP handoff deducts 100.00 credit -> net 200.00
    inv = proc_c.post(
        "/api/v1/procurement/supplier-invoices/",
        {
            "purchase_order_id": str(po.id),
            "invoice_number": "INV-ACC-01",
            "invoice_date": timezone.now().date().isoformat(),
            "submitted_amount": "300.00",
            "lines": [{"purchase_order_line_id": str(po_line.id), "invoiced_quantity": "6.000", "unit_price": "50.00"}],
        },
        format="json",
    )
    assert inv.status_code == 201, inv.content
    inv_id = inv.json()["data"]["id"]
    match = proc_c.get(f"/api/v1/procurement/supplier-invoices/{inv_id}/match/")
    assert match.status_code == 200, match.content
    assert match.json()["data"]["lines"][0]["returned_accepted_quantity"] == "2.000"
    assert match.json()["data"]["lines"][0]["net_accepted_quantity"] == "4.000"

    ap = proc_c.post(
        f"/api/v1/procurement/supplier-invoices/{inv_id}/handoff-ap/",
        {"notes": "Deducts accepted return credit"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="ap-acc-credit-1",
    )
    assert ap.status_code == 201, ap.content
    assert ap.json()["data"]["return_credit_amount"] == "100.00"
    assert ap.json()["data"]["net_payable_amount"] == "200.00"


@pytest.mark.django_db
def test_grn_inventory_rejection_and_single_ap_liability(
    related_department_procurement_context,
):
    from datetime import timedelta

    from apps.integration.models import IntegrationOutbox
    from apps.inventory.models import InventoryItem, StockBatch, StockMovement, Store
    from apps.procurement.models import AccountsPayableHandoff

    ctx = related_department_procurement_context
    store = Store.objects.create(
        hospital=ctx.authorized_department.hospital,
        store_code="GRN",
        name="Central",
        store_type="central",
    )
    item = InventoryItem.objects.create(
        item_code="GRN-GLOVE",
        item_name="Gloves",
        category="PPE",
        unit_of_measure="box",
        reorder_level=Decimal("1"),
        is_batch_tracked=True,
        is_expiry_tracked=True,
    )
    ctx.own_receipt.target_store = store
    ctx.own_receipt.save(update_fields=["target_store"])
    ctx.own_order_line.inventory_item = item
    ctx.own_order_line.save(update_fields=["inventory_item"])

    def inspect(expiry):
        return ctx.client.post(
            f"/api/v1/procurement/goods-receipts/{ctx.own_receipt.id}/inspect/",
            {
                "post_to_inventory": True,
                "lines": [
                    {
                        "receipt_line_id": str(ctx.own_receipt_line.id),
                        "result": "passed",
                        "batch_number": "GRN-01",
                        "expiry_date": expiry.isoformat(),
                    }
                ],
            },
            format="json",
        )

    today = timezone.localdate()
    rejected = inspect(today - timedelta(days=2))
    assert rejected.status_code == 409, rejected.content
    assert rejected.json()["error"]["code"] == "INVENTORY_BATCH_EXPIRED"
    ctx.own_receipt_line.refresh_from_db()
    assert ctx.own_receipt_line.inspection_status == ReceiptInspectionStatus.PENDING
    assert not StockBatch.objects.filter(inventory_item=item).exists()
    assert not StockMovement.objects.filter(inventory_item=item).exists()

    accepted = inspect(today + timedelta(days=60))
    assert accepted.status_code == 200, accepted.content
    assert StockBatch.objects.get(inventory_item=item).quantity_on_hand == Decimal("2")
    approver, _ = _procurement_api_client(
        username="ap-reviewer",
        workspace_slug="supply-chain",
        department=ctx.authorized_department,
        permission_scope=ScopeType.DEPARTMENT,
        permissions=(("supplier_invoices", PermissionAction.APPROVE),),
    )
    invoices = "/api/v1/procurement/supplier-invoices/"

    def submit(invoice_id, key):
        return approver.post(
            f"{invoices}{invoice_id}/handoff-ap/",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    first = submit(ctx.own_invoice.id, "ap-original")
    assert first.status_code == 201, first.content
    duplicate = ctx.client.post(
        invoices,
        {
            "purchase_order_id": str(ctx.own_order.id),
            "invoice_number": "SECOND-INVOICE",
            "invoice_date": today.isoformat(),
            "submitted_amount": "5.00",
            "lines": [
                {
                    "purchase_order_line_id": str(ctx.own_order_line.id),
                    "invoiced_quantity": "2.000",
                    "unit_price": "2.50",
                }
            ],
        },
        format="json",
    )
    if duplicate.status_code == 201:
        duplicate = submit(duplicate.json()["data"]["id"], "ap-duplicate")
    assert duplicate.status_code in (400, 409), duplicate.content
    assert (
        AccountsPayableHandoff.objects.filter(purchase_order=ctx.own_order).count() == 1
    )
    assert (
        IntegrationOutbox.objects.filter(
            event_type="procurement.ap_invoice_ready.v1"
        ).count()
        == 1
    )


@pytest.mark.django_db(transaction=True)
def test_concurrent_ap_invoices_share_accepted_quantity(related_department_procurement_context):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    from apps.integration.models import IntegrationOutbox
    from apps.procurement.models import AccountsPayableHandoff

    ctx = related_department_procurement_context
    url = "/api/v1/procurement/supplier-invoices/"
    duplicate = ctx.client.post(
        url,
        {
            "purchase_order_id": str(ctx.own_order.id), "invoice_number": "SECOND-AP",
            "invoice_date": "2026-12-12", "submitted_amount": "5.00",
            "lines": [{
                "purchase_order_line_id": str(ctx.own_order_line.id),
                "invoiced_quantity": "2.000", "unit_price": "2.50",
            }],
        },
        format="json",
    )
    assert duplicate.status_code == 201, duplicate.content
    inspected = ctx.client.post(
        f"/api/v1/procurement/goods-receipts/{ctx.own_receipt.id}/inspect/",
        {"post_to_inventory": False, "lines": [
            {"receipt_line_id": str(ctx.own_receipt_line.pk), "result": "passed"}
        ]},
        format="json",
    )
    assert inspected.status_code == 200, inspected.content
    ids = [ctx.own_invoice.pk, duplicate.json()["data"]["id"]]
    clients = [
        _procurement_api_client(
            username=f"reviewer-{idx}", workspace_slug="supply-chain",
            department=ctx.authorized_department, permission_scope=ScopeType.DEPARTMENT,
            permissions=(("supplier_invoices", PermissionAction.APPROVE),),
        )[0] for idx in range(2)
    ]
    barrier = Barrier(2, timeout=10)

    def submit(idx):
        try:
            barrier.wait()
            return clients[idx].post(
                f"{url}{ids[idx]}/handoff-ap/", {}, format="json",
                HTTP_IDEMPOTENCY_KEY=f"concurrent-ap-{idx}",
            ).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(submit, range(2))) == [201, 409]
    handoff = AccountsPayableHandoff.objects.get(purchase_order=ctx.own_order)
    assert handoff.net_payable_amount == Decimal("5.00")
    event = IntegrationOutbox.objects.get(event_type="procurement.ap_invoice_ready.v1")
    assert str(event.event_id) == event.payload["event_id"] == str(handoff.outbox_event_id)

@pytest.mark.django_db
def test_quotation_recording_selection_and_scope(department_requisition_context):
    context = department_requisition_context
    context.own_requisition.status = RequisitionStatus.SUBMITTED
    context.own_requisition.save(update_fields=["status"])
    line = PurchaseRequisitionLine.objects.create(
        requisition=context.own_requisition, description="Synthetic gloves",
        quantity=Decimal("2.000"), unit_of_measure="box",
    )
    supplier = Supplier.objects.create(
        hospital=context.authorized_department.hospital,
        supplier_code="QUOTE-SYN", name="Synthetic quotation supplier",
    )
    payload = {
        "requisition_id": str(context.own_requisition.id), "supplier_id": str(supplier.id),
        "quotation_reference": "SYN-QUOTE-TEST", "quoted_at": timezone.now().isoformat(),
        "lines": [{"requisition_line_id": str(line.id), "quantity": "2.000", "unit_price": "10.00"}],
    }
    path = "/api/v1/procurement/quotations/"
    first = context.client.post(path, payload, format="json", HTTP_IDEMPOTENCY_KEY="synthetic-quote-test")
    assert first.status_code == 201, first.content
    quote = first.json()["data"]
    assert quote["supplier_name"] == supplier.name
    assert quote["requisition_number"] == context.own_requisition.requisition_number
    replay = context.client.post(path, payload, format="json", HTTP_IDEMPOTENCY_KEY="synthetic-quote-test")
    assert replay.status_code == 201, replay.content
    assert replay.json()["data"]["id"] == quote["id"]
    denied = context.client.post(path, {**payload, "requisition_id": str(context.other_requisition.id)}, format="json")
    assert denied.status_code == 403
    selected = context.client.post(path + quote["id"] + "/select/", {}, format="json")
    assert selected.status_code == 200, selected.content
    listing = context.client.get(path, {"selected": "true"})
    assert listing.status_code == 200
    assert [row["id"] for row in listing.json()["data"]] == [quote["id"]]
    comparison = context.client.get(path + "compare/" + str(context.own_requisition.id) + "/")
    assert comparison.status_code == 200, comparison.content
    assert comparison.json()["data"]["quotations"][0]["quoted_total"] == "20.00"

@pytest.mark.django_db
def test_purchase_order_workspace_scope_and_lifecycle(department_requisition_context):
    context = department_requisition_context
    context.own_requisition.status = RequisitionStatus.SUBMITTED
    context.own_requisition.save(update_fields=["status"])
    line = PurchaseRequisitionLine.objects.create(
        requisition=context.own_requisition, description="Synthetic gloves",
        quantity=Decimal("2.000"), unit_of_measure="box",
    )
    supplier = Supplier.objects.create(
        hospital=context.authorized_department.hospital, supplier_code="PO-SYN", name="Synthetic order supplier",
    )
    role = context.user.user_roles.get().role
    permission, _ = Permission.objects.get_or_create(module_code="FR-PRO", resource_code="purchase_orders", action=PermissionAction.UPDATE)
    RolePermission.objects.get_or_create(role=role, permission=permission, scope_type=ScopeType.DEPARTMENT)
    payload = {"supplier_id": str(supplier.id), "requisition_id": str(context.own_requisition.id),
               "lines": [{"requisition_line_id": str(line.id), "description": line.description,
                          "quantity": "2.000", "unit_of_measure": "box", "unit_price": "10.00"}]}
    path = "/api/v1/procurement/orders/"
    first = context.client.post(path, payload, format="json", HTTP_IDEMPOTENCY_KEY="synthetic-po-test")
    assert first.status_code == 201, first.content
    order = first.json()["data"]
    assert order["supplier_name"] == supplier.name
    assert order["requisition_number"] == context.own_requisition.requisition_number
    replay = context.client.post(path, payload, format="json", HTTP_IDEMPOTENCY_KEY="synthetic-po-test")
    assert replay.status_code == 201
    assert replay.json()["data"]["id"] == order["id"]
    denied = context.client.post(path, {**payload, "requisition_id": str(context.other_requisition.id)}, format="json")
    assert denied.status_code == 403
    submitted = context.client.post(path + order["id"] + "/submit/", {}, format="json")
    assert submitted.status_code == 200, submitted.content
    assert submitted.json()["data"]["status"] == "pending_approval"
    listing = context.client.get(path, {"status": "pending_approval"})
    assert listing.status_code == 200
    assert [row["id"] for row in listing.json()["data"]] == [order["id"]]

@pytest.mark.django_db
def test_goods_receipt_workspace_scope_and_inspection(department_requisition_context):
    context = department_requisition_context
    supplier = Supplier.objects.create(hospital=context.authorized_department.hospital,
        supplier_code="GRN-SYN", name="Synthetic receipt supplier")
    order = PurchaseOrder.objects.create(po_number="SYN-GRN-TEST", supplier=supplier,
        requisition=context.own_requisition, created_by=context.user, status=PurchaseOrderStatus.APPROVED)
    line = PurchaseOrderLine.objects.create(purchase_order=order, description="Synthetic gloves",
        quantity=Decimal("5.000"), unit_of_measure="box", unit_price=Decimal("10.00"))
    role = context.user.user_roles.get().role
    for resource, action in [("goods_receipts", PermissionAction.VIEW), ("goods_receipts", PermissionAction.CREATE),
                             ("inspections", PermissionAction.CREATE)]:
        permission, _ = Permission.objects.get_or_create(module_code="FR-PRO", resource_code=resource, action=action)
        RolePermission.objects.get_or_create(role=role, permission=permission, scope_type=ScopeType.DEPARTMENT)
    path = "/api/v1/procurement/goods-receipts/"
    payload = {"purchase_order_id": str(order.id), "received_at": timezone.now().isoformat(),
               "lines": [{"purchase_order_line_id": str(line.id), "quantity_received": "2.000"}]}
    first = context.client.post(path, payload, format="json", HTTP_IDEMPOTENCY_KEY="synthetic-grn-test")
    assert first.status_code == 201, first.content
    receipt = first.json()["data"]
    assert receipt["po_number"] == order.po_number
    replay = context.client.post(path, payload, format="json", HTTP_IDEMPOTENCY_KEY="synthetic-grn-test")
    assert replay.status_code == 201 and replay.json()["data"]["id"] == receipt["id"]
    other = PurchaseOrder.objects.create(po_number="SYN-GRN-OTHER", supplier=supplier,
        requisition=context.other_requisition, created_by=context.user, status=PurchaseOrderStatus.APPROVED)
    denied = context.client.post(path, {**payload, "purchase_order_id": str(other.id)}, format="json",
        HTTP_IDEMPOTENCY_KEY="synthetic-grn-denied")
    assert denied.status_code == 403
    inspected = context.client.post(path + receipt["id"] + "/inspect/",
        {"post_to_inventory": False, "lines": [{"receipt_line_id": receipt["lines"][0]["id"], "result": "partially_accepted",
            "accepted_quantity": "1.000", "rejected_quantity": "1.000", "quarantined_quantity": "0.000"}]},
        format="json", HTTP_IDEMPOTENCY_KEY="synthetic-inspect")
    assert inspected.status_code == 200, inspected.content
    assert inspected.json()["data"]["lines"][0]["inventory_posted"] is False
    listing = context.client.get(path, {"inspection_status": "partially_accepted"})
    assert listing.status_code == 200 and len(listing.json()["data"]) == 1

@pytest.mark.django_db
def test_purchase_return_workspace_options_are_scoped_and_deduct_drafts(department_requisition_context):
    context = department_requisition_context
    role = context.user.user_roles.get().role
    for resource, action in [("returns", PermissionAction.VIEW), ("returns", PermissionAction.CREATE),
                             ("returns", PermissionAction.UPDATE), ("goods_receipts", PermissionAction.VIEW),
                             ("goods_receipts", PermissionAction.CREATE)]:
        permission, _ = Permission.objects.get_or_create(module_code="FR-PRO", resource_code=resource, action=action)
        RolePermission.objects.get_or_create(role=role, permission=permission, scope_type=ScopeType.DEPARTMENT)
    supplier = Supplier.objects.create(hospital=context.authorized_department.hospital, supplier_code="RET-SYN", name="Synthetic supplier")
    order = PurchaseOrder.objects.create(po_number="RET-PO", supplier=supplier, requisition=context.own_requisition,
                                         created_by=context.user, status=PurchaseOrderStatus.APPROVED)
    line = PurchaseOrderLine.objects.create(purchase_order=order, description="Synthetic item", quantity=Decimal("5"),
                                            unit_of_measure="box", unit_price=Decimal("10"))
    receipt = GoodsReceipt.objects.create(grn_number="RET-GRN", purchase_order=order, received_by=context.user, received_at=timezone.now())
    receipt_line = GoodsReceiptLine.objects.create(goods_receipt=receipt, purchase_order_line=line, quantity_received=Decimal("5"),
        rejected_quantity=Decimal("3"), quarantined_quantity=Decimal("2"), inspection_status=ReceiptInspectionStatus.PARTIALLY_ACCEPTED)
    other_order = PurchaseOrder.objects.create(po_number="RET-OTHER", supplier=supplier, requisition=context.other_requisition,
                                               created_by=context.user, status=PurchaseOrderStatus.APPROVED)
    other_receipt = GoodsReceipt.objects.create(grn_number="RET-OTHER-GRN", purchase_order=other_order, received_by=context.user, received_at=timezone.now())
    options = f"/api/v1/procurement/goods-receipts/{receipt.id}/return-options/"
    assert context.client.get(options).json()["data"][0]["sources"] == {"rejected": "3.000", "quarantined": "2.000"}
    assert context.client.get(f"/api/v1/procurement/goods-receipts/{other_receipt.id}/return-options/").status_code in (403, 404)
    payload = {"goods_receipt_id": str(receipt.id), "reason": "Synthetic defect", "lines": [
        {"goods_receipt_line_id": str(receipt_line.id), "return_source": "rejected", "quantity_returned": "1.000"}]}
    response = context.client.post("/api/v1/procurement/returns/", payload, format="json", HTTP_IDEMPOTENCY_KEY="return-synthetic")
    assert response.status_code == 201, response.content
    assert response.json()["data"]["supplier_name"] == supplier.name
    assert context.client.get(options).json()["data"][0]["sources"]["rejected"] == "2.000"
    assert context.client.get("/api/v1/procurement/returns/", {"status": "draft"}).json()["data"][0]["return_number"]
    assert context.client.post("/api/v1/procurement/returns/", {**payload, "goods_receipt_id": str(other_receipt.id)},
        format="json", HTTP_IDEMPOTENCY_KEY="return-other").status_code == 403

def test_procurement_export_respects_date_range_and_department(department_requisition_context):
    ctx = department_requisition_context
    role = UserRole.objects.get(user=ctx.user).role
    permission, _ = Permission.objects.get_or_create(
        module_code="FR-PRO", resource_code="reports", action=PermissionAction.VIEW
    )
    RolePermission.objects.get_or_create(role=role, permission=permission, scope_type=ScopeType.DEPARTMENT)
    url = "/api/v1/procurement/reports/requisitions/export/"
    assert ctx.client.get(url, {"date_from": "2026-12-31", "date_to": "2026-01-01"}).status_code == 400
    assert ctx.client.get(url, {"date_from": "invalid"}).status_code == 400
    with patch("apps.reporting.exports.build_reporting_pdf", return_value=b"%PDF-test") as build:
        response = ctx.client.get(url, {"file_type": "pdf", "date_from": "2000-01-01", "date_to": "2099-12-31"}, HTTP_ACCEPT="application/json")
        assert response.status_code == 200, response.content
        rows = build.call_args.kwargs["sections"][0]["rows"]
        assert len(rows) == 1
        assert rows[0][1] == ctx.authorized_department.name
    with patch("apps.reporting.exports.build_reporting_pdf", return_value=b"%PDF-test") as build:
        response = ctx.client.get(url, {"date_to": "1900-01-01"}, HTTP_ACCEPT="application/json")
        assert response.status_code == 200
        assert build.call_args.kwargs["sections"][0]["rows"] == []
