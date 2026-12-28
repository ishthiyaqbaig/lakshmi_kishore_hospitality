from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.administration.models import HospitalProfile
from apps.iam.models import AccountState, User

from .models import (
    IdentificationStatus,
    MortuaryRecord,
    StorageAllocation,
    StorageUnit,
    StorageUnitStatus,
)
from .serializers import (
    MortuaryDocumentReferenceSerializer,
    PreservationInspectionSerializer,
)
from .services import allocate_storage, release_blockers
from .views import MortuaryDocumentUploadUnavailableView


class MortuaryValidationTests(SimpleTestCase):
    def test_sensor_readings_fail_closed_without_hardware_integration(self):
        with self.assertRaises(ValidationError):
            PreservationInspectionSerializer().validate({"reading_source": "sensor"})

    def test_document_reference_requires_secure_file_service_id(self):
        with self.assertRaises(ValidationError):
            MortuaryDocumentReferenceSerializer().validate({"external_document_file_id": None})

    def test_release_blockers_include_unverified_identity_and_external_documents(self):
        record = SimpleNamespace(
            status="received",
            identification_status=IdentificationStatus.PENDING,
            identification_verified_at=None,
            case_status="none",
            patient_id=None,
            external_death_verification_status="pending",
            documents=SimpleNamespace(filter=lambda **kwargs: SimpleNamespace(values_list=lambda *args, **values: [], exists=lambda: False)),
        )
        blockers = release_blockers(record)
        self.assertIn("IDENTITY_NOT_VERIFIED", blockers)
        self.assertIn("EXTERNAL_DEATH_DECLARATION_NOT_VERIFIED", blockers)
        self.assertIn("DOCUMENT_RELEASE_AUTHORIZATION_NOT_VERIFIED", blockers)

    @patch("apps.mortuary.services.get_mrd_clearance_for_patient_or_encounter")
    def test_patient_release_requires_mrd_clearance(self, clearance):
        clearance.return_value = {"is_cleared": False, "blocking_reasons": ["MRD_CLEARANCE_PENDING"]}
        documents = SimpleNamespace(
            filter=lambda **kwargs: SimpleNamespace(values_list=lambda *args, **values: ["release_authorization"])
        )
        source_encounter_id = "encounter-id"
        record = SimpleNamespace(
            status="in_storage",
            identification_status=IdentificationStatus.IDENTIFIED,
            identification_verified_at=datetime.now(UTC),
            case_status="none",
            patient_id="patient-id",
            admission_id=None,
            source_encounter_id=source_encounter_id,
            documents=documents,
        )
        self.assertIn("MRD_CLEARANCE_PENDING", release_blockers(record))
        clearance.assert_called_once_with(
            patient_id="patient-id", admission_id=None, encounter_id=source_encounter_id
        )


class MortuaryStoragePostgresTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.user = User.objects.create_user(
            "mortuary-test-user",
            password="test-password",
            first_name="Mortuary",
            last_name="Operator",
            account_state=AccountState.ACTIVE,
            is_active=True,
        )
        self.hospital = HospitalProfile.objects.create(
            hospital_code="MORTEST",
            hospital_name="Mortuary Test Hospital",
            timezone_name="Asia/Kolkata",
        )
        self.request = SimpleNamespace(user=self.user, META={}, auth=None)

    def make_record(self, tag):
        return MortuaryRecord.objects.create(
            hospital=self.hospital,
            mortuary_number=f"MOR-TEST-{tag}",
            external_identity_name=f"External person {tag}",
            received_at=timezone.now(),
            received_by=self.user,
            created_by=self.user,
            identification_tag=f"TAG-{tag}",
        )

    def make_unit(self, code, capacity=1):
        return StorageUnit.objects.create(
            hospital=self.hospital,
            code=code,
            name=f"Unit {code}",
            capacity=capacity,
            created_by=self.user,
        )

    def test_capacity_and_active_record_allocation_are_transactional(self):
        first = self.make_record("001")
        second = self.make_record("002")
        unit = self.make_unit("COLD-01")
        allocate_storage(self.request, first, storage_unit_id=unit.id)
        with self.assertRaises(ValidationError):
            allocate_storage(self.request, second, storage_unit_id=unit.id)
        self.assertEqual(StorageAllocation.objects.filter(storage_unit=unit, is_active=True).count(), 1)
        unit.refresh_from_db()
        self.assertEqual(unit.status, StorageUnitStatus.OCCUPIED)

    def test_reassignment_preserves_prior_allocation_history(self):
        record = self.make_record("003")
        first = self.make_unit("COLD-02")
        second = self.make_unit("COLD-03")
        allocate_storage(self.request, record, storage_unit_id=first.id)
        allocate_storage(self.request, record, storage_unit_id=second.id)
        allocations = StorageAllocation.objects.filter(record=record).order_by("allocated_at")
        self.assertEqual(allocations.count(), 2)
        self.assertEqual(allocations.filter(is_active=True).count(), 1)
        self.assertIsNotNone(allocations.first().released_at)
        first.refresh_from_db()
        self.assertEqual(first.status, StorageUnitStatus.AVAILABLE)

class MortuaryUploadAuditTests(SimpleTestCase):
    @patch("apps.mortuary.views.audit")
    @patch("apps.mortuary.views.get_record")
    def test_unavailable_upload_is_fail_closed_and_audited(self, get_record, audit):
        record = SimpleNamespace(id="synthetic-record-id")
        get_record.return_value = record
        request = SimpleNamespace(request_id="synthetic-request-id", user=object())

        response = MortuaryDocumentUploadUnavailableView().post(request, record.id)

        self.assertEqual(response.status_code, 424)
        audit.assert_called_once_with(
            request,
            action="mortuary.document_upload_blocked",
            resource_type="MortuaryRecord",
            resource_id=record.id,
            after={"reason": "document_service_unavailable"},
        )
