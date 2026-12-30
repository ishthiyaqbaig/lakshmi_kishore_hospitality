"""Feature-completion regression source. Execution deferred until acceptance."""
from datetime import datetime
from unittest.mock import Mock
from django.test import SimpleTestCase, TestCase
from rest_framework.exceptions import ValidationError
from .tests import _setup_qlt_env
from .test_canonical_fixture import CanonicalQualityFixtureTests
from .models import IncidentStatus, QualityStatusHistory
from .operations import field_contract
from .serializers import QualityIncidentCreateSerializer

class QualityOperationContractTests(SimpleTestCase):
    def test_serializer_metadata_preserves_required_fields_and_severity_choices(self):
        fields={n:field_contract(n,f) for n,f in QualityIncidentCreateSerializer().fields.items()}
        self.assertTrue(fields['description']['required'])
        self.assertEqual(fields['occurred_at']['type'],'datetime-local')
        self.assertIn('critical_sentinel',[c['value'] for c in fields['severity']['choices']])

class QualityCompletionDatabaseTests(TestCase):
    def test_search_and_sort_are_scoped_and_allowlisted(self):
        env=_setup_qlt_env()
        response=env['admin_client'].get('/api/v1/quality/incidents/',{'ordering':'password'})
        self.assertEqual(response.status_code,400)

    def test_metadata_requires_authentication(self):
        from rest_framework.test import APIClient
        self.assertIn(APIClient().get('/api/v1/quality/operations/').status_code,(401,403))

    def test_report_requires_export_permission(self):
        from apps.iam.models import RolePermission
        env=_setup_qlt_env()
        RolePermission.objects.filter(permission__module_code='FR-QLT',permission__action='export').delete()
        response=env['admin_client'].get('/api/v1/quality/reports/incidents/export/')
        self.assertEqual(response.status_code,403)

    def test_review_cannot_skip_findings(self):
        env=_setup_qlt_env()
        helper=CanonicalQualityFixtureTests()
        category=helper._category(env,'REVIEW-GATE')
        incident=helper._incident(env,category,'REVIEW-GATE',helper._ist(1))
        incident.status=IncidentStatus.UNDER_INVESTIGATION
        incident.save()
        response=env['admin_client'].post(f'/api/v1/quality/workflow/incidents/{incident.id}/review/',{'notes':'Review without findings'},format='json')
        self.assertEqual(response.status_code,400)
        incident.refresh_from_db()
        self.assertEqual(incident.status,IncidentStatus.UNDER_INVESTIGATION)
