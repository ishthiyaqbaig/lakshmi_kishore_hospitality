from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from django.test import SimpleTestCase
from django.utils import timezone

from apps.common.exceptions import NextCareApiError

from .models import PrescriptionStatus
from .pdf import render_prescription_pdf
from .services import _validate_encounter_for_rx_write, get_authorized_prescription


class PrescriptionCompletionTests(SimpleTestCase):
    def test_encounter_with_patient_from_another_hospital_cannot_prescribe(self):
        encounter = SimpleNamespace(
            patient=SimpleNamespace(hospital_id=uuid4()),
            department=SimpleNamespace(hospital_id=uuid4()),
        )
        with self.assertRaises(NextCareApiError) as error:
            _validate_encounter_for_rx_write(encounter)
        self.assertEqual(error.exception.status_code, 409)

    @patch("apps.prescriptions.services._resolve_active_pharmacist_or_admin_context")
    @patch("apps.prescriptions.services._prescription_queryset")
    @patch("apps.prescriptions.services._caller_role_and_grant", return_value=("R-06", None))
    def test_pharmacist_cannot_read_another_hospitals_finalized_prescription(
        self, caller, queryset, authorize
    ):
        row = queryset.return_value.filter.return_value.first.return_value
        row.patient.hospital_id = uuid4()
        row.status = PrescriptionStatus.FINALIZED
        grant = Mock()
        grant.user_role.department.hospital_id = uuid4()
        authorize.return_value = "R-06", grant
        with self.assertRaises(NextCareApiError) as error:
            get_authorized_prescription(Mock(), str(uuid4()))
        self.assertEqual(error.exception.status_code, 404)

    @patch("apps.administration.presentation.resolve_presentation", return_value={})
    @patch("apps.prescriptions.pdf.build_hospital_pdf_document")
    @patch("apps.prescriptions.pdf._resolve_hospital_header", return_value=("Hospital", []))
    def test_pdf_uses_patient_hospital_and_current_version(self, header, build, presentation):
        rx = Mock(
            status=PrescriptionStatus.FINALIZED, version=3, finalized_at=timezone.now(),
            valid_until=None, prescription_number="RX-TEST",
            prescriber_name_snapshot="Synthetic clinician",
            prescriber_registration_number_snapshot="TEST",
            department_name_snapshot="OPD", clinical_instructions="",
        )
        rx.patient.full_name = "Synthetic patient"
        rx.patient.uhid = "TEST-UHID"
        rx.encounter.encounter_number = "ENC-TEST"
        rx.items.all.return_value.order_by.return_value = []
        render_prescription_pdf(rx)
        header.assert_called_once_with(rx.patient.hospital)
        self.assertIs(presentation.call_args.args[0], rx.patient.hospital)
        metadata = dict(build.call_args.kwargs["metadata_rows"])
        self.assertEqual(metadata["Version"], "3")
        self.assertEqual(metadata["Encounter Reference"], "ENC-TEST")
