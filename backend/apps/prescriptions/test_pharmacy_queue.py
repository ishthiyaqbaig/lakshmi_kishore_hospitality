import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from django.db import close_old_connections
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import (
    Department,
    DocumentNumberSequence,
    HospitalProfile,
    ServiceCatalog,
    Tariff,
)
from apps.appointments.models import VisitType
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.billing.models import BillingChargeRequest, OutpatientPayerSelection
from apps.common.exceptions import NextCareApiError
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
from apps.integration.models import IntegrationOutbox
from apps.inventory.models import (
    InventoryCategory,
    InventoryItem,
    StockBatch,
    StockBatchStatus,
    StockMovement,
    StockMovementType,
    Store,
    StoreType,
)
from apps.opd.models import Encounter, EncounterStatus
from apps.patients.models import Patient, PatientType
from apps.prescriptions.models import (
    Medicine,
    MedicineDosageForm,
    PharmacyBillingServiceMapping,
    Prescription,
    PrescriptionItem,
    PrescriptionStatus,
)

from . import pharmacy
from .pharmacy import (
    PharmacyDispenseReturnView,
    PharmacyDispenseView,
    PharmacyQueueView,
    _dispense_remaining_quantity,
)


@pytest.mark.django_db(transaction=True)
def test_pharmacy_partial_dispense_emits_persisted_tariff_backed_billing_event_once():
    movement_id = uuid.uuid4()
    occurred_at = timezone.now()
    prescription = SimpleNamespace(
        patient_id=uuid.uuid4(), encounter_id=uuid.uuid4(), prescribed_by_id=uuid.uuid4()
    )
    item = SimpleNamespace(medicine_name_snapshot="Synthetic medicine")
    mapping = SimpleNamespace(service=SimpleNamespace(service_code="MED-SVC-SYNTH", tax_code=""))
    issue = {"movement_id": str(movement_id), "quantity_issued": "1.250"}
    with (
        patch.object(pharmacy.StockMovement.objects, "only") as movement_lookup,
        patch.object(pharmacy, "schedule_outbox_dispatch") as dispatch,
    ):
        persisted_actor = uuid.uuid4()
        persisted_correlation = uuid.uuid4()
        movement_lookup.return_value.get.return_value = SimpleNamespace(
            occurred_at=occurred_at,
            performed_by_id=persisted_actor,
            correlation_id=persisted_correlation,
        )
        first = pharmacy._emit_dispense_billing_events(
            issues=[issue],
            item=item,
            prescription=prescription,
            mapping=mapping,
            admission_id=None,
            payer_category="SELF_PAY",
            actor_id=uuid.uuid4(),
            correlation_id=uuid.uuid4(),
        )
        second = pharmacy._emit_dispense_billing_events(
            issues=[issue],
            item=item,
            prescription=prescription,
            mapping=mapping,
            admission_id=None,
            payer_category="SELF_PAY",
            actor_id=uuid.uuid4(),
            correlation_id=uuid.uuid4(),
        )
    assert first == second
    assert IntegrationOutbox.objects.filter(event_id=first[0]).count() == 1
    event = IntegrationOutbox.objects.get(event_id=first[0])
    assert event.event_type == "billing.charge_requested.v1"
    assert event.payload["service_code"] == "MED-SVC-SYNTH"
    assert event.payload["quantity"] == "1.250"
    assert event.payload["unit_price"] is None
    assert event.payload["payer_category"] == "SELF_PAY"
    dispatch.assert_called_once()


class PharmacyQueueTests(SimpleTestCase):
    def test_anonymous_client_is_denied(self):
        response = APIClient().get("/api/v1/pharmacy/queue/")
        self.assertIn(response.status_code, (401, 403))

    def test_anonymous_pharmacy_dispense_is_denied(self):
        response = APIClient().post(
            f"/api/v1/pharmacy/prescriptions/{uuid.uuid4()}/dispense/",
            {"item_id": str(uuid.uuid4()), "quantity": "1.000"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="pharmacy-anonymous-dispense",
        )
        self.assertIn(response.status_code, (401, 403))

    def test_anonymous_pharmacy_stock_is_denied(self):
        response = APIClient().get("/api/v1/pharmacy/stock/")
        self.assertIn(response.status_code, (401, 403))

    def test_partial_stock_does_not_expand_prescribed_quantity(self):
        remaining = _dispense_remaining_quantity(
            prescribed=Decimal("3.000"),
            issued=Decimal("1.000"),
            reserved=Decimal("0.500"),
            requested=Decimal("1.500"),
        )
        self.assertEqual(remaining, Decimal("1.500"))

    def test_overdispensing_after_cumulative_issues_is_rejected(self):
        with self.assertRaises(NextCareApiError) as exc:
            _dispense_remaining_quantity(
                prescribed=Decimal("2.000"),
                issued=Decimal("1.500"),
                reserved=Decimal("0.250"),
                requested=Decimal("0.500"),
            )
        self.assertEqual(exc.exception.status_code, 409)

    def test_missing_prescription_returns_404_and_mismatched_encounter_returns_409(self):
        department = SimpleNamespace(id=uuid.uuid4(), hospital_id=uuid.uuid4())
        request = SimpleNamespace(
            data={"item_id": str(uuid.uuid4()), "quantity": "1.000"},
            headers={"Idempotency-Key": "dispense-missing-check"},
            active_grant=SimpleNamespace(user_role=SimpleNamespace(department=department, role=SimpleNamespace(code="R-06"))),
            user=SimpleNamespace(id=uuid.uuid4()),
            request_id=uuid.uuid4(),
        )
        prescriptions = Mock()
        prescriptions.objects.filter.return_value.first.return_value = None
        with patch.object(pharmacy, "Prescription", prescriptions):
            with self.assertRaises(NextCareApiError) as exc:
                PharmacyDispenseView().post(request, uuid.uuid4())
            self.assertEqual(exc.exception.status_code, 404)
            self.assertEqual(exc.exception.code, "PRESCRIPTION_NOT_FOUND")

        mismatched_rx = SimpleNamespace(
            id=uuid.uuid4(),
            patient_id=uuid.uuid4(),
            department_id=uuid.uuid4(),
            status=PrescriptionStatus.FINALIZED,
            finalized_at=object(),
            valid_until=None,
            encounter=SimpleNamespace(patient_id=uuid.uuid4(), department_id=uuid.uuid4()),
        )
        prescriptions.objects.filter.return_value.first.return_value = mismatched_rx
        with patch.object(pharmacy, "Prescription", prescriptions):
            with self.assertRaises(NextCareApiError) as exc:
                PharmacyDispenseView().post(request, mismatched_rx.id)
            self.assertEqual(exc.exception.status_code, 409)
            self.assertEqual(exc.exception.code, "PRESCRIPTION_CONTEXT_MISMATCH")

    def test_dispense_locks_store_before_availability_and_reports_backorder(self):
        prescription_id, item_id, reservation_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        hospital_id, department_id, actor_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        department = SimpleNamespace(id=department_id, hospital_id=hospital_id)
        prescription = SimpleNamespace(
            id=prescription_id,
            status=PrescriptionStatus.FINALIZED,
            finalized_at=object(),
            valid_until=None,
            prescription_number="RX-TEST-1",
        )
        item = SimpleNamespace(
            id=item_id,
            medicine_id=uuid.uuid4(),
            quantity=Decimal("3.000"),
            medicine_code_snapshot="MED-1",
        )
        store = SimpleNamespace(id=uuid.uuid4())
        prescriptions = Mock()
        prescriptions.objects.filter.return_value.first.return_value = prescription
        prescriptions.objects.select_for_update.return_value.get.return_value = prescription
        items = Mock()
        items.objects.filter.return_value.first.return_value = item
        items.objects.select_for_update.return_value.get.return_value = item
        stores = Mock()
        stores.objects.filter.return_value.first.return_value = store
        stores.objects.select_for_update.return_value.filter.return_value.first.return_value = store
        movements = Mock()
        movements.objects.filter.return_value.aggregate.return_value = {"total": None}
        reservations = Mock()
        reservations.objects.filter.return_value = []
        reservations.objects.get.return_value = SimpleNamespace(reserved_quantity=Decimal("1.000"))
        issue = {"quantity_issued": "1.000", "movement_id": str(uuid.uuid4())}
        mapping = Mock(service=SimpleNamespace(is_active=True))
        billing_mappings = Mock()
        billing_mappings.objects.select_for_update.return_value.select_related.return_value.filter.return_value.first.return_value = mapping

        completed = {}

        def execute(*, work_fn, scope, raw_idempotency_key, **_kwargs):
            cache_key = (scope, raw_idempotency_key)
            if cache_key in completed:
                status_code, body = completed[cache_key]
                return status_code, body, True
            status_code, body = work_fn()
            completed[cache_key] = (status_code, body)
            return status_code, body, False

        request = SimpleNamespace(
            data={"item_id": str(item_id), "quantity": "2.000"},
            headers={"Idempotency-Key": "dispense-partial-1"},
            active_grant=SimpleNamespace(user_role=SimpleNamespace(department=department, role=SimpleNamespace(code="R-06"))),
            user=SimpleNamespace(id=actor_id),
            request_id=uuid.uuid4(),
        )
        api_responses = []
        with (
            patch.object(pharmacy, "Prescription", prescriptions),
            patch.object(pharmacy, "PrescriptionItem", items),
            patch.object(pharmacy, "Store", stores),
            patch.object(pharmacy, "StockMovement", movements),
            patch.object(pharmacy, "StockReservation", reservations),
            patch.object(pharmacy, "PharmacyBillingServiceMapping", billing_mappings),
            patch.object(pharmacy, "_resolve_pharmacy_payer_context", return_value=(None, "SELF_PAY")),
            patch.object(pharmacy, "_emit_dispense_billing_events", return_value=[str(uuid.uuid4())]) as billing_events,
            patch.object(pharmacy, "get_pharmacy_stock_availability", side_effect=[{"total_available_quantity": "1.000"}, {"total_available_quantity": "0.000"}]) as availability,
            patch.object(pharmacy, "reserve_stock_for_pharmacy_fefo", return_value={"reservation_ids": [str(reservation_id)]}) as reserve,
            patch.object(pharmacy, "issue_reserved_stock_for_pharmacy", return_value=issue) as issue_stock,
            patch.object(pharmacy, "execute_idempotent_operation", side_effect=execute),
            patch.object(pharmacy, "record_audit_event"),
            patch.object(pharmacy, "api_success", side_effect=lambda data, **kwargs: (api_responses.append(data) or SimpleNamespace(status_code=kwargs["status"]))),
        ):
            response = pharmacy.PharmacyDispenseView().post(request, prescription_id)
            replay = pharmacy.PharmacyDispenseView().post(request, prescription_id)
            request.headers["Idempotency-Key"] = "dispense-zero-eligible"
            zero_stock = pharmacy.PharmacyDispenseView().post(request, prescription_id)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(replay.status_code, 201)
        self.assertEqual(zero_stock.status_code, 200)
        stores.objects.select_for_update.assert_called()
        self.assertEqual(reserve.call_count, 1)
        self.assertEqual(reserve.call_args.kwargs["quantity"], Decimal("1.000"))
        self.assertEqual(api_responses[-1]["dispensed_quantity"], "0")
        self.assertEqual(api_responses[-1]["backorder_quantity"], "2.000")
        self.assertEqual(issue_stock.call_count, 1)
        self.assertEqual(api_responses[0]["billing_handoff"], "queued_authoritative_tariff_resolution")
        billing_events.assert_called_once()
        availability.assert_called()

    @patch("apps.prescriptions.pharmacy.paginate_queryset")
    @patch("apps.prescriptions.pharmacy.list_prescriptions_queryset")
    def test_queue_applies_eligibility_after_canonical_scope(self, list_prescriptions, paginate):
        request = Mock()
        PharmacyQueueView().get(request)
        list_prescriptions.assert_called_once_with(request)
        args, kwargs = list_prescriptions.return_value.filter.call_args
        self.assertEqual(kwargs["status"], PrescriptionStatus.FINALIZED)
        self.assertFalse(kwargs["finalized_at__isnull"])
        self.assertIn("valid_until__gte", {field for field, _ in args[0].children})
        self.assertIs(paginate.call_args.args[0], list_prescriptions.return_value.filter.return_value)


class PharmacyReturnContractTests(TestCase):
    @patch("apps.prescriptions.pharmacy.record_audit_event")
    @patch("apps.prescriptions.pharmacy.reverse_pharmacy_issue_contract")
    @patch("apps.prescriptions.pharmacy.StockMovement.objects")
    def test_return_uses_stable_issue_identity_and_inventory_idempotency(
        self, movements, reverse, _audit
    ):
        movement_id = uuid.uuid4()
        actor_id = uuid.uuid4()
        department = SimpleNamespace(id=uuid.uuid4(), hospital_id=uuid.uuid4())
        role = SimpleNamespace(code="R-06")
        request = SimpleNamespace(
            data={"quantity": "1.250", "disposition": "quarantine", "reason": "Package returned"},
            headers={"Idempotency-Key": "pharmacy-return-001"},
            active_grant=SimpleNamespace(
                user_role=SimpleNamespace(department=department, role=role)
            ),
            user=SimpleNamespace(id=actor_id),
            request_id=uuid.uuid4(),
        )
        movement = SimpleNamespace(id=movement_id, quantity_delta=Decimal("-2.000"))
        movements.select_related.return_value.filter.return_value.first.return_value = movement
        reverse.return_value = {"return_id": str(uuid.uuid4()), "disposition": "quarantine"}

        response = PharmacyDispenseReturnView().post(request, movement_id)

        self.assertEqual(response.status_code, 201)
        reverse.assert_called_once_with(
            original_movement_id=movement_id,
            idempotency_key="pharmacy-return-001",
            quantity=Decimal("1.250"),
            disposition="quarantine",
            reason="Package returned",
            actor_user_id=actor_id,
            correlation_id=request.request_id,
        )

    @patch("apps.prescriptions.pharmacy.StockMovement.objects")
    def test_return_exceeding_movement_quantity_is_rejected_before_contract(self, movements):
        movement_id = uuid.uuid4()
        department = SimpleNamespace(id=uuid.uuid4(), hospital_id=uuid.uuid4())
        request = SimpleNamespace(
            data={"quantity": "3.000", "disposition": "quarantine", "reason": "Too much"},
            headers={"Idempotency-Key": "pharmacy-return-over"},
            active_grant=SimpleNamespace(
                user_role=SimpleNamespace(department=department, role=SimpleNamespace(code="R-06"))
            ),
            user=SimpleNamespace(id=uuid.uuid4()),
            request_id=uuid.uuid4(),
        )
        movements.select_related.return_value.filter.return_value.first.return_value = SimpleNamespace(
            id=movement_id, quantity_delta=Decimal("-2.000")
        )
        with self.assertRaises(NextCareApiError) as exc:
            PharmacyDispenseReturnView().post(request, movement_id)
        self.assertEqual(exc.exception.status_code, 409)
        self.assertEqual(exc.exception.code, "RETURN_EXCEEDS_ISSUED")


def _seed_phm_integration_env():
    fx = seed_appointment_fixtures()
    admin_user = fx["rec_grant"].approved_by
    hospital = fx["hospital"]
    now = timezone.now()

    for doc_type, prefix in [
        ("PRESCRIPTION", "RX"),
        ("INV_RES", "INVRES"),
        ("INV_MOV", "INVMOV"),
        ("INV_RET", "INVRET"),
    ]:
        DocumentNumberSequence.objects.get_or_create(
            document_type=doc_type,
            financial_year="2026-27",
            defaults={"prefix": prefix, "current_value": 1000, "padding_length": 6},
        )

    phm_dept, _ = Department.objects.get_or_create(
        hospital=hospital,
        code="PHM",
        defaults={"name": "Hospital Pharmacy", "is_clinical": False, "allows_appointments": False, "is_active": True},
    )
    phm_role, _ = Role.objects.get_or_create(
        code="R-06",
        defaults={"name": "Pharmacist", "is_system_role": True, "is_active": True},
    )
    phm_ws, _ = Workspace.objects.get_or_create(
        slug="pharmacy",
        defaults={"portal_index": 13, "name": "Pharmacy", "audience": "staff", "requires_grant": True},
    )
    for mod, res, act in [
        ("FR-PHM", "dispensation", PermissionAction.DISPENSE),
        ("FR-RX", "prescription", PermissionAction.VIEW),
        ("FR-RX", "medicine", PermissionAction.VIEW),
    ]:
        perm, _ = Permission.objects.get_or_create(module_code=mod, resource_code=res, action=act)
        RolePermission.objects.get_or_create(role=phm_role, permission=perm, scope_type=ScopeType.DEPARTMENT)

    phm_user = User.objects.create_user(
        username=f"phm.int.{uuid.uuid4().hex[:6]}",
        password="test-password-123",
        first_name="Pharmacy",
        last_name="Tester",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    phm_ur = UserRole.objects.create(
        user=phm_user,
        role=phm_role,
        department=phm_dept,
        valid_from=now - timedelta(minutes=5),
        assigned_by=admin_user,
    )
    phm_grant = WorkspaceGrant.objects.create(
        user_role=phm_ur,
        workspace=phm_ws,
        valid_from=now - timedelta(minutes=5),
        approved_by=admin_user,
    )

    phm_store = Store.objects.create(
        hospital=hospital,
        department=phm_dept,
        store_code=f"PHM-STORE-{uuid.uuid4().hex[:4].upper()}",
        name="Main Pharmacy Store",
        store_type=StoreType.PHARMACY,
        is_active=True,
    )
    med = Medicine.objects.create(
        medicine_code=f"MED-{uuid.uuid4().hex[:6].upper()}",
        generic_name="Paracetamol",
        brand_name="TestPara",
        strength="500 mg",
        dosage_form=MedicineDosageForm.TABLET,
        applicable_routes=["oral"],
        default_route="oral",
        is_active=True,
        created_by=admin_user,
        updated_by=admin_user,
    )
    category, _ = InventoryCategory.objects.get_or_create(
        code="PHARMA",
        defaults={"hospital": hospital, "name": "Pharmaceuticals", "is_active": True},
    )
    inv_item = InventoryItem.objects.create(
        item_code=med.medicine_code,
        item_name="Paracetamol 500mg",
        category="PHARMA",
        category_ref=category,
        unit_of_measure="tablet",
        reorder_level=Decimal("3.000"),
        fefo_enabled=True,
        is_batch_tracked=True,
        is_expiry_tracked=True,
        is_active=True,
    )
    service, _ = ServiceCatalog.objects.get_or_create(
        service_code=f"SVC-{med.medicine_code}",
        defaults={"name": "Paracetamol Tablet", "service_category": "PHARMACY", "department": phm_dept, "is_active": True},
    )
    Tariff.objects.create(
        service=service,
        payer_category="SELF_PAY",
        unit_price=Decimal("10.00"),
        effective_from=now - timedelta(days=1),
        is_active=True,
    )
    PharmacyBillingServiceMapping.objects.create(
        hospital=hospital,
        medicine=med,
        service=service,
        is_active=True,
        configured_by_id=admin_user.id,
    )

    today = timezone.localdate()
    # Expired batch (must never be selected)
    StockBatch.objects.create(
        inventory_item=inv_item,
        store=phm_store,
        batch_number="BATCH-EXP",
        received_at=now - timedelta(days=30),
        expiry_date=today - timedelta(days=1),
        unit_cost=Decimal("4.00"),
        quantity_on_hand=Decimal("50.000"),
        status=StockBatchStatus.AVAILABLE,
    )
    # Quarantined batch (must never be selected)
    StockBatch.objects.create(
        inventory_item=inv_item,
        store=phm_store,
        batch_number="BATCH-QUAR",
        received_at=now - timedelta(days=20),
        expiry_date=today + timedelta(days=20),
        unit_cost=Decimal("4.00"),
        quantity_on_hand=Decimal("50.000"),
        status=StockBatchStatus.QUARANTINED,
        quarantine_reason="QC hold",
    )
    # Earlier-expiry eligible FEFO batch (3 units)
    batch_early = StockBatch.objects.create(
        inventory_item=inv_item,
        store=phm_store,
        batch_number="BATCH-EARLY",
        received_at=now - timedelta(days=10),
        expiry_date=today + timedelta(days=15),
        unit_cost=Decimal("5.00"),
        quantity_on_hand=Decimal("3.000"),
        status=StockBatchStatus.AVAILABLE,
    )
    # Later-expiry eligible FEFO batch (4 units)
    batch_late = StockBatch.objects.create(
        inventory_item=inv_item,
        store=phm_store,
        batch_number="BATCH-LATE",
        received_at=now - timedelta(days=5),
        expiry_date=today + timedelta(days=90),
        unit_cost=Decimal("5.50"),
        quantity_on_hand=Decimal("4.000"),
        status=StockBatchStatus.AVAILABLE,
    )

    return {
        **fx,
        "phm_dept": phm_dept,
        "phm_user": phm_user,
        "phm_grant": phm_grant,
        "phm_store": phm_store,
        "med": med,
        "inv_item": inv_item,
        "batch_early": batch_early,
        "batch_late": batch_late,
    }


def _create_finalized_rx(env, *, suffix: str, quantity: Decimal = Decimal("5.000"), valid_until=None):
    patient = Patient.objects.create(
        hospital=env["hospital"],
        uhid=f"UHID-PHM-{suffix}",
        first_name="Test",
        last_name=f"Patient{suffix}",
        age_years_estimate=32,
        patient_type=PatientType.REGULAR,
    )
    encounter = Encounter.objects.create(
        encounter_number=f"ENC-PHM-{suffix}",
        patient=patient,
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        visit_type=VisitType.NEW,
        status=EncounterStatus.IN_PROGRESS,
    )
    OutpatientPayerSelection.objects.create(
        hospital=env["hospital"],
        patient=patient,
        encounter=encounter,
        payer_category="SELF_PAY",
        selected_by_id=env["rec_user"].id,
    )
    rx = Prescription.objects.create(
        prescription_number=f"RX-PHM-{suffix}",
        encounter=encounter,
        patient=patient,
        doctor=env["doc_profile_1"],
        department=env["opd_dept"],
        prescribed_by=env["doc_user_1"],
        status=PrescriptionStatus.DRAFT,
        clinical_instructions="Take after meals",
        valid_until=valid_until,
    )
    item = PrescriptionItem.objects.create(
        prescription=rx,
        line_number=1,
        medicine=env["med"],
        medicine_code_snapshot=env["med"].medicine_code,
        medicine_name_snapshot=env["med"].generic_name,
        generic_name_snapshot=env["med"].generic_name,
        brand_name_snapshot=env["med"].brand_name,
        strength_snapshot=env["med"].strength,
        dosage_form_snapshot=env["med"].dosage_form,
        dose=Decimal("1.000"),
        dose_unit="tablet",
        route="oral",
        frequency="TID",
        duration=2,
        quantity=quantity,
    )
    rx.status = PrescriptionStatus.FINALIZED
    rx.finalized_by = env["doc_user_1"]
    rx.finalized_at = timezone.now()
    rx.save()
    return rx, item


def _configure_synthetic_phm_billing_tariffs(
    settings, *, hospital, admin_user_id, service
):
    """Supply isolated test-only tariff approval evidence for FR-PHM charges."""
    from copy import deepcopy

    from apps.finance.models import FinanceTaxConfiguration

    now = timezone.now()
    FinanceTaxConfiguration.objects.get_or_create(
        hospital=hospital,
        tax_code="SYNTHETIC-TAX",
        defaults={
            "tax_name": "Synthetic test tax",
            "rate_percent": Decimal("0.0000"),
            "effective_from": timezone.localdate() - timedelta(days=365),
            "is_active": True,
            "is_hospital_approved": True,
            "approved_by_id": admin_user_id,
            "approved_at": now,
        },
    )
    if service.tax_code != "SYNTHETIC-TAX":
        service.tax_code = "SYNTHETIC-TAX"
        service.save(update_fields=["tax_code"])
    policy = deepcopy(settings.BILLING_POLICY)
    tariffs = policy.setdefault(str(hospital.id), {}).setdefault("tariffs", {})
    for tariff in Tariff.objects.filter(service=service):
        if tariff.effective_to is None:
            tariff.effective_to = now + timedelta(days=365)
            tariff.save(update_fields=["effective_to"])
        tariffs[str(tariff.pk)] = {
            "approved": True,
            "approval": "SYNTHETIC-TEST-ONLY",
            "version": "test-1",
            "unit": "each",
            "price": str(tariff.unit_price),
            "service": service.service_code,
            "payer": tariff.payer_category,
            "tax_code": service.tax_code,
            "department": str(service.department_id),
        }
    settings.BILLING_POLICY = policy


@pytest.mark.django_db(transaction=True)
def test_phm_end_to_end_queue_fefo_dispense_history_returns_and_isolation(settings):
    env = _seed_phm_integration_env()
    svc = ServiceCatalog.objects.get(service_code=f"SVC-{env['med'].medicine_code}")
    _configure_synthetic_phm_billing_tariffs(
        settings, hospital=env["hospital"], admin_user_id=env["rec_grant"].approved_by_id, service=svc
    )
    phm_client = APIClient()
    _attach_session(phm_client, env["phm_user"], env["phm_grant"])

    valid_rx, valid_item = _create_finalized_rx(env, suffix="01", quantity=Decimal("6.000"))
    expired_rx, _ = _create_finalized_rx(
        env,
        suffix="EXP",
        quantity=Decimal("2.000"),
        valid_until=timezone.localdate() - timedelta(days=1),
    )

    # 1. Queue excludes expired valid_until prescriptions
    queue_res = phm_client.get("/api/v1/pharmacy/queue/")
    assert queue_res.status_code == 200
    queued_ids = {row["id"] for row in queue_res.json()["data"]}
    assert str(valid_rx.id) in queued_ids
    assert str(expired_rx.id) not in queued_ids

    # 2. Missing prescription returns 404 (not 409)
    missing_res = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{uuid.uuid4()}/dispense/",
        data={"item_id": str(valid_item.id), "quantity": "1.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-missing-404",
    )
    assert missing_res.status_code == 404
    assert missing_res.json()["error"]["code"] == "PRESCRIPTION_NOT_FOUND"

    # 3. Stock endpoint reports FEFO-eligible stock (3 + 4 = 7), excluding expired/quarantined
    stock_res = phm_client.get(f"/api/v1/pharmacy/stock/?item_codes={env['med'].medicine_code}")
    assert stock_res.status_code == 200
    stock_data = stock_res.json()["data"]
    assert stock_data["store_configured"] is True
    assert stock_data["items"][0]["total_available_quantity"] == "7.000"
    assert [b["batch_number"] for b in stock_data["items"][0]["batches"]] == ["BATCH-EARLY", "BATCH-LATE"]

    # 4. Partial FEFO dispense of 4.000 consumes all 3.000 from BATCH-EARLY + 1.000 from BATCH-LATE
    dispense_res = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{valid_rx.id}/dispense/",
        data={"item_id": str(valid_item.id), "quantity": "4.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-disp-1",
    )
    assert dispense_res.status_code == 201
    disp_data = dispense_res.json()["data"]
    assert disp_data["dispensed_quantity"] == "4.000"
    assert len(disp_data["issue_movements"]) == 2
    env["batch_early"].refresh_from_db()
    env["batch_late"].refresh_from_db()
    assert env["batch_early"].quantity_on_hand == Decimal("0.000")
    assert env["batch_late"].quantity_on_hand == Decimal("3.000")
    assert BillingChargeRequest.objects.filter(source_module="FR-PHM").count() == 2

    # 5. Over-prescribed follow-up dispense (> remaining 2.000) is rejected with 409
    over_res = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{valid_rx.id}/dispense/",
        data={"item_id": str(valid_item.id), "quantity": "2.500"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-disp-over",
    )
    assert over_res.status_code == 409

    # 6. Partial return against first movement + history includes return & billing status
    first_movement_id = disp_data["issue_movements"][0]["movement_id"]
    ret_res = phm_client.post(
        f"/api/v1/pharmacy/dispensations/{first_movement_id}/returns/",
        data={"quantity": "1.000", "disposition": "restock", "reason": "Unused strip"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-ret-1",
    )
    assert ret_res.status_code == 201

    # Excessive return exceeding remaining returnable (3.000 - 1.000 = 2.000) rejected
    ret_over = phm_client.post(
        f"/api/v1/pharmacy/dispensations/{first_movement_id}/returns/",
        data={"quantity": "2.500", "disposition": "restock", "reason": "Too much"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-ret-over",
    )
    assert ret_over.status_code == 409

    hist_res = phm_client.get(f"/api/v1/pharmacy/prescriptions/{valid_rx.id}/history/")
    assert hist_res.status_code == 200
    hist_data = hist_res.json()["data"]
    assert len(hist_data["dispenses"]) == 2
    first_hist = next(d for d in hist_data["dispenses"] if d["movement_id"] == first_movement_id)
    assert first_hist["returned_quantity"] == "1.000"
    assert first_hist["remaining_returnable_quantity"] == "2.000"
    assert first_hist["store_name"]
    assert first_hist["performed_by_name"]
    assert len(first_hist["returns"]) == 1
    assert first_hist["returns"][0]["returned_by_name"]
    assert first_hist["billing_status"]["charge_status"] is not None
    assert len(hist_data["returns"]) == 1
    assert hist_data["returns"][0]["returned_by_name"]


@pytest.mark.django_db(transaction=True)
def test_phm_concurrent_dispenses_across_prescriptions_never_oversell_or_crash():
    env = _seed_phm_integration_env()
    # Available eligible stock is 7.000 (3 early + 4 late).
    rx1, item1 = _create_finalized_rx(env, suffix="C1", quantity=Decimal("5.000"))
    rx2, item2 = _create_finalized_rx(env, suffix="C2", quantity=Decimal("5.000"))

    def worker(idx: int):
        close_old_connections()
        rx, item = (rx1, item1) if idx == 0 else (rx2, item2)
        client = APIClient()
        _attach_session(client, env["phm_user"], env["phm_grant"])
        res = client.post(
            f"/api/v1/pharmacy/prescriptions/{rx.id}/dispense/",
            data={"item_id": str(item.id), "quantity": "5.000"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"phm-conc-{idx}",
        )
        close_old_connections()
        return res.status_code, Decimal(res.json()["data"]["dispensed_quantity"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, [0, 1]))

    statuses = [r[0] for r in results]
    dispensed_total = sum(r[1] for r in results)
    assert all(code in (200, 201) for code in statuses), f"Unexpected statuses: {results}"
    assert dispensed_total == Decimal("7.000")
    env["batch_early"].refresh_from_db()
    env["batch_late"].refresh_from_db()
    assert env["batch_early"].quantity_on_hand == Decimal("0.000")
    assert env["batch_late"].quantity_on_hand == Decimal("0.000")


@pytest.mark.django_db(transaction=True)
def test_phm_stock_expired_blocked_disposed_zero_stock_and_billing_isolation_guards():
    env = _seed_phm_integration_env()
    phm_client = APIClient()
    _attach_session(phm_client, env["phm_user"], env["phm_grant"])

    now = timezone.now()
    today = timezone.localdate()

    # Blocked and disposed batches alongside expired-in-DB-available & quarantined batches
    StockBatch.objects.create(
        inventory_item=env["inv_item"],
        store=env["phm_store"],
        batch_number="BATCH-BLK",
        received_at=now - timedelta(days=5),
        expiry_date=today + timedelta(days=60),
        unit_cost=Decimal("5.00"),
        quantity_on_hand=Decimal("10.000"),
        status=StockBatchStatus.BLOCKED,
    )
    StockBatch.objects.create(
        inventory_item=env["inv_item"],
        store=env["phm_store"],
        batch_number="BATCH-DISP",
        received_at=now - timedelta(days=5),
        expiry_date=today + timedelta(days=60),
        unit_cost=Decimal("5.00"),
        quantity_on_hand=Decimal("10.000"),
        status=StockBatchStatus.DISPOSED,
    )

    # Active pharmacy Medicine + InventoryItem with ZERO batches in store
    zero_med = Medicine.objects.create(
        medicine_code=f"MED-ZERO-{uuid.uuid4().hex[:5].upper()}",
        generic_name="Amoxicillin",
        brand_name="ZeroAmox",
        strength="250 mg",
        dosage_form=MedicineDosageForm.CAPSULE,
        applicable_routes=["oral"],
        default_route="oral",
        is_active=True,
        created_by=env["rec_user"],
        updated_by=env["rec_user"],
    )
    InventoryItem.objects.create(
        item_code=zero_med.medicine_code,
        item_name="Amoxicillin 250mg Zero",
        category="PHARMA",
        category_ref=env["inv_item"].category_ref,
        unit_of_measure="capsule",
        reorder_level=Decimal("5.000"),
        fefo_enabled=True,
        is_batch_tracked=True,
        is_expiry_tracked=True,
        is_active=True,
    )

    # 1. Stock view reports zero-stock SKU accurately & sets available_quantity="0.000" on expired/blocked/disposed/quarantined
    stock_all = phm_client.get("/api/v1/pharmacy/stock/").json()["data"]
    zero_entry = next(i for i in stock_all["items"] if i["item_code"] == zero_med.medicine_code)
    assert zero_entry["total_available_quantity"] in ("0", "0.000")
    assert zero_entry["reorder_level"] == "5.000"
    assert zero_entry["is_low_stock"] is True

    by_batch = {b["batch_number"]: b for b in stock_all["batches"]}
    assert by_batch["BATCH-EXP"]["status"] == "expired"
    assert by_batch["BATCH-EXP"]["is_expired"] is True
    assert by_batch["BATCH-EXP"]["available_quantity"] == "0.000"
    assert by_batch["BATCH-QUAR"]["available_quantity"] == "0.000"
    assert by_batch["BATCH-BLK"]["available_quantity"] == "0.000"
    assert by_batch["BATCH-DISP"]["available_quantity"] == "0.000"

    # ?status=available excludes DB-available expired batch; ?status=expired includes it
    avail_only = phm_client.get("/api/v1/pharmacy/stock/?status=available").json()["data"]["batches"]
    assert {b["batch_number"] for b in avail_only} == {"BATCH-EARLY", "BATCH-LATE"}
    exp_only = phm_client.get("/api/v1/pharmacy/stock/?status=expired").json()["data"]["batches"]
    assert "BATCH-EXP" in {b["batch_number"] for b in exp_only}

    # 2. Zero / negative dispense quantities rejected (400); repeated partial + replay + conflict
    rx, item = _create_finalized_rx(env, suffix="PART", quantity=Decimal("6.000"))
    assert phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx.id}/dispense/",
        data={"item_id": str(item.id), "quantity": "0"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-zero-qty",
    ).status_code == 400
    assert phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx.id}/dispense/",
        data={"item_id": str(item.id), "quantity": "-2.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-neg-qty",
    ).status_code == 400

    # Partial 2.000 with replay (same key & payload replays 201 response without duplicate movements) + key conflict (409)
    p1 = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx.id}/dispense/",
        data={"item_id": str(item.id), "quantity": "2.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-partial-key-1",
    )
    assert p1.status_code == 201
    p1_replay = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx.id}/dispense/",
        data={"item_id": str(item.id), "quantity": "2.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-partial-key-1",
    )
    assert p1_replay.status_code == 201
    assert p1_replay.json()["data"]["issue_movements"] == p1.json()["data"]["issue_movements"]
    assert StockMovement.objects.filter(
        source_module="FR-PHM",
        movement_type=StockMovementType.ISSUE,
        reference_type="Dispensation",
        reference_id=item.id,
    ).count() == 1
    p1_conflict = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx.id}/dispense/",
        data={"item_id": str(item.id), "quantity": "1.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-partial-key-1",
    )
    assert p1_conflict.status_code == 409

    # Second partial dispense (3.000); cumulative 5.000 leaves 1.000 remaining
    p2 = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx.id}/dispense/",
        data={"item_id": str(item.id), "quantity": "3.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-partial-key-2",
    )
    assert p2.status_code == 201

    # 3. Missing payer context (424) & missing billing mapping (424) fail closed without deducting remaining stock
    rx_no_payer, item_no_payer = _create_finalized_rx(env, suffix="NOPAY", quantity=Decimal("1.000"))
    OutpatientPayerSelection.objects.filter(encounter=rx_no_payer.encounter).delete()
    env["batch_late"].refresh_from_db()
    qty_before = env["batch_late"].quantity_on_hand
    fail_payer = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx_no_payer.id}/dispense/",
        data={"item_id": str(item_no_payer.id), "quantity": "1.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-fail-payer",
    )
    assert fail_payer.status_code == 424
    assert fail_payer.json()["error"]["code"] == "PAYER_CONTEXT_REQUIRED"
    env["batch_late"].refresh_from_db()
    assert env["batch_late"].quantity_on_hand == qty_before

    PharmacyBillingServiceMapping.objects.filter(hospital=env["hospital"], medicine=env["med"]).update(is_active=False)
    fail_map = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx.id}/dispense/",
        data={"item_id": str(item.id), "quantity": "1.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-fail-map",
    )
    assert fail_map.status_code == 424
    assert fail_map.json()["error"]["code"] == "PHARMACY_BILLING_MAPPING_REQUIRED"
    env["batch_late"].refresh_from_db()
    assert env["batch_late"].quantity_on_hand == qty_before

    # 4. Role & hospital isolation: R-03 Doctor denied (403); Hospital B pharmacist gets 404
    doc_client = APIClient()
    _attach_session(doc_client, env["doc_user_1"], env["doc1_grant"])
    assert doc_client.get("/api/v1/pharmacy/queue/").status_code == 403
    assert doc_client.get("/api/v1/pharmacy/stock/").status_code == 403

    hosp_b = HospitalProfile.objects.create(hospital_code="HOSP-PHM-B", hospital_name="Branch B", is_active=True)
    dept_b = Department.objects.create(hospital=hosp_b, code="PHM-B", name="Pharmacy B", is_clinical=False, allows_appointments=False, is_active=True)
    r06 = Role.objects.get(code="R-06")
    phm_ws = Workspace.objects.get(slug="pharmacy")
    user_b = User.objects.create(username="phm.branch.b", first_name="Branch", last_name="Pharm", identity_type=IdentityType.STAFF, account_state=AccountState.ACTIVE, is_active=True)
    ur_b = UserRole.objects.create(user=user_b, role=r06, department=dept_b, valid_from=now, assigned_by=env["rec_user"], is_active=True)
    grant_b = WorkspaceGrant.objects.create(user_role=ur_b, workspace=phm_ws, valid_from=now, approved_by=env["rec_user"])
    client_b = APIClient()
    _attach_session(client_b, user_b, grant_b)

    assert client_b.get(f"/api/v1/pharmacy/prescriptions/{rx.id}/history/").status_code == 404
    mov_id = p1.json()["data"]["issue_movements"][0]["movement_id"]
    assert client_b.post(
        f"/api/v1/pharmacy/dispensations/{mov_id}/returns/",
        data={"quantity": "1.000", "disposition": "restock", "reason": "Cross hospital"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-cross-ret",
    ).status_code == 404


@pytest.mark.django_db(transaction=True)
def test_phm_permission_blocks_users_without_department_and_preserves_r06_and_r01():
    env = _seed_phm_integration_env()
    now = timezone.now()
    rx, item = _create_finalized_rx(env, suffix="PERM", quantity=Decimal("3.000"))

    phm_client = APIClient()
    _attach_session(phm_client, env["phm_user"], env["phm_grant"])

    # R-06 with PHM department can access queue, stock, dispense, history, returns,
    # and cannot override department_id to another department
    assert phm_client.get("/api/v1/pharmacy/queue/").status_code == 200
    assert phm_client.get("/api/v1/pharmacy/stock/").status_code == 200
    assert phm_client.get(f"/api/v1/prescriptions/?department_id={env['opd_dept'].id}").status_code == 403
    disp = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx.id}/dispense/",
        data={"item_id": str(item.id), "quantity": "1.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-perm-disp-1",
    )
    assert disp.status_code == 201
    mov_id = disp.json()["data"]["issue_movements"][0]["movement_id"]
    assert phm_client.get(f"/api/v1/pharmacy/prescriptions/{rx.id}/history/").status_code == 200

    # R-06 user WITHOUT a department is denied 403 across all Pharmacy endpoints
    r06 = Role.objects.get(code="R-06")
    phm_ws = Workspace.objects.get(slug="pharmacy")
    null_user = User.objects.create(
        username="phm.no.dept",
        first_name="NoDept",
        last_name="Pharm",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    null_ur = UserRole.objects.create(
        user=null_user,
        role=r06,
        department=None,
        valid_from=now,
        assigned_by=env["rec_user"],
        is_active=True,
    )
    null_grant = WorkspaceGrant.objects.create(
        user_role=null_ur,
        workspace=phm_ws,
        valid_from=now,
        approved_by=env["rec_user"],
    )
    null_client = APIClient()
    _attach_session(null_client, null_user, null_grant)

    assert null_client.get("/api/v1/pharmacy/queue/").status_code == 403
    assert null_client.get("/api/v1/pharmacy/stock/").status_code == 403
    assert null_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx.id}/dispense/",
        data={"item_id": str(item.id), "quantity": "1.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-null-disp",
    ).status_code == 403
    assert null_client.get(f"/api/v1/pharmacy/prescriptions/{rx.id}/history/").status_code == 403
    assert null_client.post(
        f"/api/v1/pharmacy/dispensations/{mov_id}/returns/",
        data={"quantity": "1.000", "disposition": "quarantine", "reason": "Unauthorized check"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-null-ret",
    ).status_code == 403

    # R-01 Admin (hospital-scoped) preserves billing-mapping access without department
    adm_role, _ = Role.objects.get_or_create(
        code="R-01",
        defaults={"name": "Administrator", "is_system_role": True, "is_active": True},
    )
    adm_ws, _ = Workspace.objects.get_or_create(
        slug="administration",
        defaults={"portal_index": 0, "name": "Administration", "audience": "staff", "requires_grant": True},
    )
    adm_perm_view, _ = Permission.objects.get_or_create(
        module_code="FR-RX", resource_code="medicine", action=PermissionAction.VIEW
    )
    RolePermission.objects.get_or_create(
        role=adm_role, permission=adm_perm_view, scope_type=ScopeType.HOSPITAL
    )
    adm_user = User.objects.create(
        username="adm.phm.check",
        first_name="Admin",
        last_name="Checker",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    adm_ur = UserRole.objects.create(
        user=adm_user,
        role=adm_role,
        department=None,
        valid_from=now,
        assigned_by=env["rec_user"],
        is_active=True,
    )
    adm_grant = WorkspaceGrant.objects.create(
        user_role=adm_ur,
        workspace=adm_ws,
        valid_from=now,
        approved_by=env["rec_user"],
    )
    adm_client = APIClient()
    _attach_session(adm_client, adm_user, adm_grant)
    assert adm_client.get("/api/v1/prescriptions/pharmacy-billing-mappings/").status_code == 200
    assert adm_client.get("/api/v1/pharmacy/queue/").status_code == 403
    assert adm_client.get("/api/v1/pharmacy/stock/").status_code == 403

    # R-06 return works cleanly with valid PHM department
    assert (
        phm_client.post(
            f"/api/v1/pharmacy/dispensations/{mov_id}/returns/",
            data={"quantity": "1.000", "disposition": "restock", "reason": "Verified return"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="phm-perm-ret-1",
        ).status_code
        == 201
    )


@pytest.mark.django_db(transaction=True)
def test_phm_dispensing_history_list_blocked_batches_and_billing_readiness(settings):
    env = _seed_phm_integration_env()
    svc = ServiceCatalog.objects.get(service_code=f"SVC-{env['med'].medicine_code}")
    _configure_synthetic_phm_billing_tariffs(
        settings, hospital=env["hospital"], admin_user_id=env["rec_grant"].approved_by_id, service=svc
    )
    now = timezone.now()
    today = timezone.localdate()

    # Add a recalled/blocked batch to verify exclusion from FEFO & summary accounting
    StockBatch.objects.create(
        inventory_item=env["inv_item"],
        store=env["phm_store"],
        batch_number="BATCH-RECALLED-BLOCKED",
        received_at=now - timedelta(days=15),
        expiry_date=today + timedelta(days=10),
        unit_cost=Decimal("4.50"),
        quantity_on_hand=Decimal("25.000"),
        status=StockBatchStatus.BLOCKED,
        quarantine_reason="Manufacturer recall hold",
    )

    # Register an unmapped active inventory medicine without PharmacyBillingServiceMapping
    Medicine.objects.create(
        medicine_code="MED-UNMAPPED-01",
        generic_name="Unmapped Syrup",
        strength="100 ml",
        dosage_form=MedicineDosageForm.SYRUP,
        is_active=True,
        created_by=env["rec_user"],
        updated_by=env["rec_user"],
    )
    unmapped_cat, _ = InventoryCategory.objects.get_or_create(
        code="PHARMA",
        defaults={"hospital": env["hospital"], "name": "Pharmaceuticals", "is_active": True},
    )
    unmapped_inv = InventoryItem.objects.create(
        item_code="MED-UNMAPPED-01",
        item_name="Unmapped Syrup",
        category="PHARMA",
        category_ref=unmapped_cat,
        unit_of_measure="bottle",
        reorder_level=Decimal("5.000"),
        fefo_enabled=True,
        is_batch_tracked=True,
        is_expiry_tracked=True,
        is_active=True,
    )
    StockBatch.objects.create(
        inventory_item=unmapped_inv,
        store=env["phm_store"],
        batch_number="BATCH-UNMAPPED-01",
        received_at=now - timedelta(days=2),
        expiry_date=today + timedelta(days=120),
        unit_cost=Decimal("10.00"),
        quantity_on_hand=Decimal("8.000"),
        status=StockBatchStatus.AVAILABLE,
    )

    phm_client = APIClient()
    _attach_session(phm_client, env["phm_user"], env["phm_grant"])

    # Stock summary excludes blocked batch from available stock & exposes billing mapping status
    stock_res = phm_client.get("/api/v1/pharmacy/stock/")
    assert stock_res.status_code == 200
    stock_data = stock_res.json()["data"]
    assert stock_data["summary"]["blocked_batches"] == 1
    assert stock_data["summary"]["unmapped_billing_items"] == 1
    by_code = {row["item_code"]: row for row in stock_data["items"]}
    assert by_code[env["med"].medicine_code]["total_available_quantity"] == "7.000"
    assert by_code[env["med"].medicine_code]["has_billing_mapping"] is True
    assert by_code["MED-UNMAPPED-01"]["has_billing_mapping"] is False

    # Dispense 5.000 (consumes 3.000 from BATCH-EARLY and 2.000 from BATCH-LATE)
    rx, item = _create_finalized_rx(env, suffix="HIST1", quantity=Decimal("5.000"))
    disp_res = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx.id}/dispense/",
        data={"item_id": str(item.id), "quantity": "5.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-hist-disp-1",
    )
    assert disp_res.status_code == 201
    movements = disp_res.json()["data"]["issue_movements"]
    assert len(movements) == 2

    early_mov_id = next(
        m["movement_id"]
        for m in movements
        if m["batch_id"] == str(env["batch_early"].id)
    )
    ret_res = phm_client.post(
        f"/api/v1/pharmacy/dispensations/{early_mov_id}/returns/",
        data={"quantity": "3.000", "disposition": "quarantine", "reason": "Seal damaged"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-hist-ret-1",
    )
    assert ret_res.status_code == 201

    # Department-wide Dispensing History API returns paginated, linked records
    hist_res = phm_client.get("/api/v1/pharmacy/dispensations/")
    assert hist_res.status_code == 200
    rows = hist_res.json()["data"]
    assert len(rows) == 2
    assert {row["prescription_number"] for row in rows} == {rx.prescription_number}
    assert {row["patient_uhid"] for row in rows} == {"UHID-PHM-HIST1"}
    by_batch = {row["batch_number"]: row for row in rows}
    assert by_batch["BATCH-EARLY"]["returned_quantity"] == "3.000"
    assert by_batch["BATCH-EARLY"]["remaining_returnable_quantity"] == "0.000"
    assert by_batch["BATCH-EARLY"]["returns"][0]["disposition"] == "quarantine"
    assert by_batch["BATCH-EARLY"]["billing_status"]["outbox_status"] in ("pending", "published")
    assert by_batch["BATCH-EARLY"]["billing_status"]["charge_status"] is not None
    assert by_batch["BATCH-LATE"]["remaining_returnable_quantity"] == "2.000"

    # Search, date range, and return_status filters
    from zoneinfo import ZoneInfo

    ist_today = now.astimezone(ZoneInfo("Asia/Kolkata")).date()
    assert len(phm_client.get("/api/v1/pharmacy/dispensations/?search=BATCH-EARLY").json()["data"]) == 1
    assert len(phm_client.get("/api/v1/pharmacy/dispensations/?search=UHID-PHM-HIST1").json()["data"]) == 2
    assert len(phm_client.get("/api/v1/pharmacy/dispensations/?return_status=has_returns").json()["data"]) == 1
    assert len(phm_client.get("/api/v1/pharmacy/dispensations/?return_status=fully_returned").json()["data"]) == 1
    assert len(phm_client.get("/api/v1/pharmacy/dispensations/?return_status=returnable").json()["data"]) == 1
    assert len(phm_client.get(f"/api/v1/pharmacy/dispensations/?date_from={ist_today.isoformat()}&date_to={ist_today.isoformat()}").json()["data"]) == 2
    assert phm_client.get("/api/v1/pharmacy/dispensations/?date_from=2026-12-10&date_to=2026-12-01").status_code == 400
    assert phm_client.get("/api/v1/pharmacy/dispensations/?return_status=invalid").status_code == 400

    # Unauthorized non-R-06 role and isolated foreign pharmacy department
    doc_client = APIClient()
    _attach_session(doc_client, env["doc_user_1"], env["doc1_grant"])
    assert doc_client.get("/api/v1/pharmacy/dispensations/").status_code == 403

    r06 = Role.objects.get(code="R-06")
    phm_ws = Workspace.objects.get(slug="pharmacy")
    other_dept = Department.objects.create(
        hospital=env["hospital"],
        code="PHM-ALT",
        name="Alt Pharmacy",
        is_clinical=False,
        is_active=True,
    )
    other_u = User.objects.create(
        username="phm.alt.dept",
        first_name="Alt",
        last_name="Pharm",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    other_ur = UserRole.objects.create(
        user=other_u, role=r06, department=other_dept, valid_from=now, assigned_by=env["rec_user"], is_active=True
    )
    other_grant = WorkspaceGrant.objects.create(
        user_role=other_ur, workspace=phm_ws, valid_from=now, approved_by=env["rec_user"]
    )
    other_client = APIClient()
    _attach_session(other_client, other_u, other_grant)
    assert other_client.get("/api/v1/pharmacy/dispensations/").json()["data"] == []


@pytest.mark.django_db(transaction=True)
def test_phm_doctor_rx_to_billing_e2e_insurance_tariff_and_safety_blocks(settings):
    from apps.insurance.models import (
        InsurerMaster,
        PatientInsurancePolicy,
        PolicyStatus,
    )
    from apps.patients.models import IdentityStatus

    env = _seed_phm_integration_env()
    now = timezone.now()
    today = pharmacy._today_ist()
    hospital = env["hospital"]
    admin_user = env["rec_grant"].approved_by
    svc = ServiceCatalog.objects.get(service_code=f"SVC-{env['med'].medicine_code}")
    _configure_synthetic_phm_billing_tariffs(
        settings, hospital=hospital, admin_user_id=admin_user.id, service=svc
    )

    # Give Doctor R-03 permissions for full Rx creation & finalization via API
    r03 = env["doc1_grant"].user_role.role
    for mod, res, act in [
        ("FR-RX", "prescription", PermissionAction.VIEW),
        ("FR-RX", "prescription", PermissionAction.CREATE),
        ("FR-RX", "prescription", PermissionAction.UPDATE),
        ("FR-RX", "prescription", PermissionAction.APPROVE),
        ("FR-RX", "medicine", PermissionAction.VIEW),
    ]:
        perm, _ = Permission.objects.get_or_create(module_code=mod, resource_code=res, action=act)
        RolePermission.objects.get_or_create(role=r03, permission=perm, scope_type=ScopeType.DEPARTMENT)

    # Give Admin R-01 permissions to configure PharmacyBillingServiceMapping via API
    adm_role, _ = Role.objects.get_or_create(
        code="R-01",
        defaults={"name": "Administrator", "is_system_role": True, "is_active": True},
    )
    adm_ws, _ = Workspace.objects.get_or_create(
        slug="administration",
        defaults={"portal_index": 0, "name": "Administration", "audience": "staff", "requires_grant": True},
    )
    for act in (PermissionAction.VIEW, PermissionAction.CONFIGURE):
        perm, _ = Permission.objects.get_or_create(
            module_code="FR-RX", resource_code="medicine", action=act
        )
        RolePermission.objects.get_or_create(
            role=adm_role, permission=perm, scope_type=ScopeType.HOSPITAL
        )
    adm_ur = UserRole.objects.create(
        user=admin_user, role=adm_role, department=None, valid_from=now - timedelta(minutes=5), assigned_by=admin_user
    )
    adm_grant = WorkspaceGrant.objects.create(
        user_role=adm_ur, workspace=adm_ws, valid_from=now - timedelta(minutes=5), approved_by=admin_user
    )
    adm_client = APIClient()
    _attach_session(adm_client, admin_user, adm_grant)

    # Configure mapping via API (verifying service_code whitespace trimming and R-01 guard)
    service = ServiceCatalog.objects.get(service_code=f"SVC-{env['med'].medicine_code}")
    map_res = adm_client.put(
        "/api/v1/prescriptions/pharmacy-billing-mappings/",
        data={"medicine_id": str(env["med"].id), "service_code": f" {service.service_code} ", "is_active": True},
        format="json",
    )
    assert map_res.status_code == 200
    assert map_res.json()["data"]["service_code"] == service.service_code

    phm_client = APIClient()
    _attach_session(phm_client, env["phm_user"], env["phm_grant"])
    assert (
        phm_client.put(
            "/api/v1/prescriptions/pharmacy-billing-mappings/",
            data={"medicine_id": str(env["med"].id), "service_code": service.service_code, "is_active": True},
            format="json",
        ).status_code
        == 403
    )

    # Patient with active insurance policy & INSURANCE encounter
    patient = Patient.objects.create(
        hospital=hospital,
        uhid="UHID-PHM-E2E",
        first_name="E2E",
        last_name="Insured",
        age_years_estimate=40,
        patient_type=PatientType.REGULAR,
    )
    encounter = Encounter.objects.create(
        encounter_number="ENC-PHM-E2E",
        patient=patient,
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        visit_type=VisitType.NEW,
        status=EncounterStatus.IN_PROGRESS,
    )
    insurer = InsurerMaster.objects.create(
        hospital=hospital,
        insurer_code="INS-PHM-1",
        name="Synthetic Health Insurer",
        payer_category="INSURANCE",
        is_active=True,
        created_by=admin_user,
        updated_by=admin_user,
    )
    policy = PatientInsurancePolicy.objects.create(
        policy_record_number="POLREC-PHM-1",
        hospital=hospital,
        patient=patient,
        insurer=insurer,
        policy_number="POL-PHM-1",
        valid_from=today - timedelta(days=5),
        valid_to=today + timedelta(days=30),
        status=PolicyStatus.ACTIVE,
        created_by=admin_user,
        updated_by=admin_user,
    )
    OutpatientPayerSelection.objects.create(
        hospital=hospital,
        patient=patient,
        encounter=encounter,
        payer_category="INSURANCE",
        insurance_policy=policy,
        selected_by_id=env["rec_user"].id,
    )

    # 1. Doctor creates draft and finalizes Prescription via API
    doc_client = APIClient()
    _attach_session(doc_client, env["doc_user_1"], env["doc1_grant"])
    create_rx = doc_client.post(
        "/api/v1/prescriptions/",
        data={
            "encounter_id": str(encounter.id),
            "clinical_instructions": "After food",
            "valid_until": (today + timedelta(days=3)).isoformat(),
            "items": [
                {
                    "medicine_id": str(env["med"].id),
                    "dose": "1.000",
                    "dose_unit": "tablet",
                    "route": "oral",
                    "frequency": "BD",
                    "duration": 2,
                    "duration_unit": "days",
                    "quantity": "4.000",
                }
            ],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="rx-e2e-create",
    )
    assert create_rx.status_code == 201
    rx_id = create_rx.json()["data"]["id"]
    item_id = create_rx.json()["data"]["items"][0]["id"]

    fin_rx = doc_client.post(
        f"/api/v1/prescriptions/{rx_id}/finalize/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY="rx-e2e-finalize",
    )
    assert fin_rx.status_code == 200

    # 2. Missing INSURANCE tariff fails closed 424 BEFORE deducting any stock!
    qty_early_before = StockBatch.objects.get(id=env["batch_early"].id).quantity_on_hand
    no_tariff = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx_id}/dispense/",
        data={"item_id": item_id, "quantity": "2.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-e2e-no-tariff",
    )
    assert no_tariff.status_code == 424
    assert no_tariff.json()["error"]["code"] == "TARIFF_NOT_CONFIGURED"
    env["batch_early"].refresh_from_db()
    assert env["batch_early"].quantity_on_hand == qty_early_before

    # Configure active INSURANCE tariff -> expired policy blocked (424) before stock deduction
    Tariff.objects.create(
        service=service,
        payer_category="INSURANCE",
        unit_price=Decimal("12.50"),
        effective_from=now - timedelta(days=1),
        is_active=True,
    )
    _configure_synthetic_phm_billing_tariffs(
        settings, hospital=hospital, admin_user_id=admin_user.id, service=service
    )
    policy.valid_to = today - timedelta(days=1)
    policy.save(update_fields=["valid_to"])
    exp_pol = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx_id}/dispense/",
        data={"item_id": item_id, "quantity": "2.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-e2e-exp-policy",
    )
    assert exp_pol.status_code == 424
    assert exp_pol.json()["error"]["code"] == "PAYER_CONTEXT_INVALID"
    env["batch_early"].refresh_from_db()
    assert env["batch_early"].quantity_on_hand == qty_early_before

    # Restore valid policy -> inactive/recalled Medicine blocked (424) with no stock deduction
    policy.valid_to = today + timedelta(days=30)
    policy.save(update_fields=["valid_to"])
    env["med"].is_active = False
    env["med"].save(update_fields=["is_active"])
    stock_inactive = phm_client.get(f"/api/v1/pharmacy/stock/?item_codes={env['med'].medicine_code}").json()["data"]
    assert stock_inactive["items"][0]["medicine_active"] is False
    assert stock_inactive["items"][0]["expired_batch_count"] == 1
    assert stock_inactive["items"][0]["quarantined_batch_count"] == 1
    rec_block = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx_id}/dispense/",
        data={"item_id": item_id, "quantity": "2.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-e2e-recalled-med",
    )
    assert rec_block.status_code == 424
    assert rec_block.json()["error"]["code"] == "MEDICINE_UNAVAILABLE"
    env["batch_early"].refresh_from_db()
    assert env["batch_early"].quantity_on_hand == qty_early_before

    # Restore active medicine -> merged patient blocked (409 PRESCRIPTION_PATIENT_MERGED)
    env["med"].is_active = True
    env["med"].save(update_fields=["is_active"])
    patient.identity_status = IdentityStatus.MERGED
    patient.save(update_fields=["identity_status"])
    merged_res = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx_id}/dispense/",
        data={"item_id": item_id, "quantity": "2.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-e2e-merged-pat",
    )
    assert merged_res.status_code == 409
    assert merged_res.json()["error"]["code"] == "PRESCRIPTION_PATIENT_MERGED"

    # Restore patient -> authorized dispense of 4.000 succeeds (3.000 FEFO early + 1.000 late)
    patient.identity_status = IdentityStatus.VERIFIED
    patient.save(update_fields=["identity_status"])
    disp = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{rx_id}/dispense/",
        data={"item_id": item_id, "quantity": "4.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-e2e-dispense-ok",
    )
    assert disp.status_code == 201
    assert disp.json()["data"]["dispensed_quantity"] == "4.000"
    env["batch_early"].refresh_from_db()
    env["batch_late"].refresh_from_db()
    assert env["batch_early"].quantity_on_hand == Decimal("0.000")
    assert env["batch_late"].quantity_on_hand == Decimal("3.000")

    # Verify BillingChargeRequest records persisted with INSURANCE payer & 12.50 tariff
    e2e_mov_ids = [uuid.UUID(m["movement_id"]) for m in disp.json()["data"]["issue_movements"]]
    charges = BillingChargeRequest.objects.filter(
        source_module="FR-PHM", source_record_id__in=e2e_mov_ids
    )
    assert charges.count() == 2
    assert {c.payer_category for c in charges} == {"INSURANCE"}
    assert sum((c.net_amount for c in charges), Decimal("0.00")) == Decimal("50.00")

    # Verify dispensing history & ledger reflect persisted data (page refresh simulation)
    ledger = phm_client.get(f"/api/v1/pharmacy/dispensations/?search={patient.uhid}").json()["data"]
    assert len(ledger) == 2
    assert {r["billing_status"]["payer_category"] for r in ledger} == {"INSURANCE"}
    assert {r["billing_status"]["service_code"] for r in ledger} == {service.service_code}

    # Expired valid_until prescription rejected 409 on dispense
    exp_rx, exp_item = _create_finalized_rx(
        env,
        suffix="E2E-EXP",
        quantity=Decimal("1.000"),
        valid_until=today - timedelta(days=1),
    )
    exp_res = phm_client.post(
        f"/api/v1/pharmacy/prescriptions/{exp_rx.id}/dispense/",
        data={"item_id": str(exp_item.id), "quantity": "1.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="phm-e2e-expired-rx",
    )
    assert exp_res.status_code == 409
    assert exp_res.json()["error"]["code"] == "PRESCRIPTION_NOT_DISPENSABLE"
