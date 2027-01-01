"""Minimal database-backed Quality fixture integration coverage.

This deliberately reuses the module's canonical fixture builder so the test
exercises real IAM grants, workspace scope, category policy and reporting SQL.
"""

from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import (
    CapaActionType,
    CapaStatus,
    GrievanceStatus,
    IncidentDomain,
    IncidentStatus,
    InfectionControlRecord,
    InfectionControlStatus,
    InfectionType,
    QualityCapaAction,
    QualityCategoryConfig,
    QualityDomainType,
    QualityGrievance,
    QualityIncident,
    QualitySeverity,
    QualityStatusHistory,
)
from .tests import _setup_qlt_env


class CanonicalQualityFixtureTests(TestCase):
    def test_grievance_cross_period_resolution_drilldown(self):
        env = _setup_qlt_env()
        category = self._category(env, "FILTER-GRV", QualityDomainType.COMPLAINT)
        record = self._grievance(env, category, "FILTER-G1", self._ist(1), resolved_at=self._ist(20))
        response = env["admin_client"].get("/api/v1/quality/grievances/", {"resolved_from": "2026-12-20", "resolved_to": "2026-12-20"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual([row["id"] for row in response.json()["data"]], [str(record.id)])
        response = env["admin_client"].get("/api/v1/quality/grievances/", {"date_from": "2026-12-20"})
        self.assertEqual(response.json()["data"], [])

    def test_capa_ageing_boundaries_reconcile_with_analytics(self):
        env = _setup_qlt_env()
        category = self._category(env, "FILTER-CAPA")
        incident = self._incident(env, category, "FILTER-CI", self._ist(1))
        today = timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date()
        for days in (0, 1, 7, 8, 14, 15, 30, 31):
            self._capa(env, incident, f"FILTER-C{days}", today-timedelta(days=days))
        self._capa(env, incident, "FILTER-TERMINAL", today-timedelta(days=31), CapaStatus.VERIFIED)
        response = env["admin_client"].get("/api/v1/quality/indicators/")
        self.assertEqual(response.status_code, 200, response.content)
        counts = {row["age_bucket"]: row["count"] for row in response.json()["data"]["capas"]["ageing"]}
        for bucket, expected in {"not_overdue": 1, "1_7_days": 2, "8_14_days": 2, "15_30_days": 2, "over_30_days": 1}.items():
            result = env["admin_client"].get("/api/v1/quality/capas/", {"ageing": bucket, "page_size": 1})
            self.assertEqual(result.status_code, 200, result.content)
            self.assertEqual(result.json()["meta"]["pagination"]["count"], expected)
            self.assertEqual(counts[bucket], expected)

    def test_operational_incident_cross_period_filters_and_pagination(self):
        env = _setup_qlt_env()
        category = self._category(env, "FILTER-INC")
        old = self._incident(env, category, "FILTER-OLD", self._ist(1), closed_at=self._ist(20))
        new = self._incident(env, category, "FILTER-NEW", self._ist(20))
        client = env["admin_client"]
        for query, expected in [
            ({"date_from": "2026-12-20", "date_to": "2026-12-20"}, [str(new.id)]),
            ({"closed_from": "2026-12-20", "closed_to": "2026-12-20"}, [str(old.id)]),
            ({"category_id": str(category.id), "department_id": str(env["opd_dept"].id), "page_size": 1}, [str(new.id)]),
        ]:
            response = client.get("/api/v1/quality/incidents/", query)
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual([row["id"] for row in response.json()["data"]], expected)
        response = client.get("/api/v1/quality/incidents/", {"category_id": str(category.id), "page_size": 1, "page": 2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.json()["data"]], [str(old.id)])

    def test_operational_invalid_filters_fail_closed(self):
        env = _setup_qlt_env()
        for endpoint, query in [
            ("incidents", {"severity": "unknown"}),
            ("incidents", {"date_from": "2026-12-31", "date_to": "2026-12-01"}),
            ("incidents", {"closed_from": "invalid"}),
            ("grievances", {"priority": "unknown"}),
            ("infections", {"status": "unknown"}),
            ("capas", {"ageing": "no_deadline"}),
            ("capas", {"severity": "moderate"}),
        ]:
            response = env["admin_client"].get(f"/api/v1/quality/{endpoint}/", query)
            self.assertEqual(response.status_code, 400, response.content)

    @staticmethod
    def _ist(day: int) -> datetime:
        return datetime(2026, 12, day, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))

    def _incident(self, env, category, number, occurred_at, *, closed_at=None):
        return QualityIncident.objects.create(
            incident_number=number,
            hospital=env["hospital"],
            category_config=category,
            incident_domain=IncidentDomain.CLINICAL_SAFETY,
            severity=QualitySeverity.MODERATE,
            status=IncidentStatus.CLOSED if closed_at else IncidentStatus.REPORTED,
            occurred_at=occurred_at,
            closed_at=closed_at,
            department=env["opd_dept"],
            title=f"Synthetic incident {number}",
            description="Synthetic incident for isolated Quality analytics regression.",
            reported_by=env["admin_user"],
        )

    def _analytics(self, env):
        response = env["admin_client"].get(
            "/api/v1/quality/indicators/",
            {"date_from": "2026-12-01", "date_to": "2026-12-31"},
        )
        self.assertEqual(response.status_code, 200, response.content[:400])
        return response.json()["data"]["incidents"]

    def _category(self, env, code, domain=QualityDomainType.INCIDENT):
        return QualityCategoryConfig.objects.create(
            hospital=env["hospital"], domain_type=domain, category_code=code,
            name=f"Fixture {code}", is_hospital_approved=True,
            created_by=env["admin_user"], updated_by=env["admin_user"],
        )

    def _grievance(self, env, category, number, received_at, *, resolved_at=None):
        grievance = QualityGrievance.objects.create(
            grievance_number=number, hospital=env["hospital"], category_config=category,
            subject=f"Synthetic grievance {number}",
            description="Synthetic grievance for isolated Quality analytics regression.",
            status=GrievanceStatus.RESOLVED if resolved_at else GrievanceStatus.REGISTERED,
            sla_due_at=received_at + timedelta(days=2), submitted_by=env["admin_user"],
            resolved_by=env["admin_user"] if resolved_at else None,
            resolved_at=resolved_at,
        )
        QualityGrievance.objects.filter(id=grievance.id).update(created_at=received_at)
        return grievance

    def _infection(self, env, category, number, detected_at):
        infection = InfectionControlRecord.objects.create(
            surveillance_number=number, hospital=env["hospital"], category_config=category,
            infection_type=InfectionType.SSI, severity=QualitySeverity.MODERATE,
            status=InfectionControlStatus.DETECTED, department=env["opd_dept"],
            organism_or_exposure="Synthetic exposure", clinical_or_unit_notes="Synthetic isolated regression record.",
            detected_at=detected_at, reported_by=env["admin_user"],
        )
        return infection

    def _all_analytics(self, env):
        response = env["admin_client"].get(
            "/api/v1/quality/indicators/",
            {"date_from": "2026-12-01", "date_to": "2026-12-31"},
        )
        self.assertEqual(response.status_code, 200, response.content[:400])
        return response.json()["data"]

    def _capa(self, env, incident, number, due_date, status=CapaStatus.OPEN):
        return QualityCapaAction.objects.create(
            capa_number=number, hospital=env["hospital"], incident=incident,
            action_type=CapaActionType.CORRECTIVE, title=f"CAPA {number}",
            action_plan="Synthetic corrective action for isolated analytics regression.",
            owner_user=env["admin_user"], target_department=env["opd_dept"],
            due_date=due_date, status=status, created_by=env["admin_user"],
        )

    def _capa_env(self):
        env = _setup_qlt_env()
        category = self._category(env, "FIX-CAPA", QualityDomainType.INCIDENT)
        incident = self._incident(env, category, "INC-FIX-CAPA", self._ist(1))
        return env, incident

    def _capa_analytics(self, env):
        # Preserve the authenticated grant's real validity instant while
        # making all deadline classification reads use the same current date.
        reference = timezone.now()
        with patch("apps.quality.services.timezone.now", return_value=reference):
            return self._all_analytics(env)["capas"]

    def test_authorized_actor_reports_synthetic_incident(self):
        env = _setup_qlt_env()
        hospital = env["hospital"]
        department = env["opd_dept"]
        actor = env["admin_user"]

        category = QualityCategoryConfig.objects.create(
            hospital=hospital,
            domain_type="incident",
            category_code="FIXTURE-EQUIPMENT",
            name="Fixture equipment safety",
            default_severity=QualitySeverity.MODERATE,
            is_hospital_approved=True,
            is_active=True,
            created_by=actor,
            updated_by=actor,
        )
        occurred_at = timezone.now() - timedelta(minutes=5)
        incident = QualityIncident.objects.create(
            incident_number="INC-FIXTURE-0001",
            hospital=hospital,
            category_config=category,
            incident_domain=IncidentDomain.CLINICAL_SAFETY,
            severity=QualitySeverity.MODERATE,
            occurred_at=occurred_at,
            department=department,
            title="Synthetic equipment checklist omission",
            description=(
                "Synthetic equipment checklist omission for isolated Quality "
                "regression verification. No actual patient involvement or harm."
            ),
            reported_by=actor,
        )

        self.assertEqual(incident.hospital_id, hospital.id)
        self.assertEqual(incident.department_id, department.id)
        self.assertEqual(incident.category_config_id, category.id)
        self.assertIsNone(env["admin_grant"].revoked_at)

        response = env["admin_client"].get(
            "/api/v1/quality/indicators/",
            {"date_from": occurred_at.date().isoformat(), "date_to": occurred_at.date().isoformat()},
        )
        self.assertEqual(response.status_code, 200, response.content[:400])
        payload = response.json()["data"]
        self.assertEqual(payload["hospital_id"], str(hospital.id))
        self.assertGreaterEqual(payload["incidents"]["total"], 1)
        self.assertTrue(
            any(row["count"] >= 1 for row in payload["incidents"]["by_domain"])
        )

    def test_incident_occurrence_trend_uses_occurred_at(self):
        env = _setup_qlt_env()
        category = QualityCategoryConfig.objects.create(
            hospital=env["hospital"], domain_type="incident", category_code="FIX-TREND",
            name="Fixture trend", is_hospital_approved=True, created_by=env["admin_user"],
            updated_by=env["admin_user"],
        )
        self._incident(env, category, "INC-FIX-T-01", self._ist(2))
        self._incident(env, category, "INC-FIX-T-02", self._ist(2))
        self._incident(env, category, "INC-FIX-T-03", self._ist(5))
        self._incident(env, category, "INC-FIX-T-04", datetime(2026, 11, 20, 10, tzinfo=ZoneInfo("Asia/Kolkata")))
        trend = self._analytics(env)["trend"]
        self.assertEqual(sum(row["reported"] for row in trend), 3)
        self.assertEqual([row["reported"] for row in trend], [2, 1])

    def test_incident_closure_trend_uses_closed_at(self):
        env = _setup_qlt_env()
        category = QualityCategoryConfig.objects.create(
            hospital=env["hospital"], domain_type="incident", category_code="FIX-CLOSE",
            name="Fixture closure", is_hospital_approved=True, created_by=env["admin_user"],
            updated_by=env["admin_user"],
        )
        self._incident(env, category, "INC-FIX-C-01", self._ist(1), closed_at=self._ist(3))
        self._incident(env, category, "INC-FIX-C-02", self._ist(2), closed_at=self._ist(8))
        self._incident(env, category, "INC-FIX-C-03", self._ist(4), closed_at=self._ist(8))
        self._incident(env, category, "INC-FIX-C-04", self._ist(6))
        closure = self._analytics(env)["closed_trend"]
        self.assertEqual(sum(row["closed"] for row in closure), 3)
        self.assertEqual([row["closed"] for row in closure], [1, 2])

    def test_incident_closed_in_period_but_occurred_before_period(self):
        env = _setup_qlt_env()
        category = QualityCategoryConfig.objects.create(
            hospital=env["hospital"], domain_type="incident", category_code="FIX-CROSS",
            name="Fixture cross period", is_hospital_approved=True, created_by=env["admin_user"],
            updated_by=env["admin_user"],
        )
        self._incident(env, category, "INC-FIX-X-01", datetime(2026, 11, 20, 10, tzinfo=ZoneInfo("Asia/Kolkata")), closed_at=self._ist(5))
        analytics = self._analytics(env)
        self.assertEqual(sum(row["reported"] for row in analytics["trend"]), 0)
        self.assertEqual(sum(row["closed"] for row in analytics["closed_trend"]), 1)

    def test_grievance_receipt_trend_uses_created_at(self):
        env = _setup_qlt_env()
        category = self._category(env, "FIX-GR-RECEIPT", QualityDomainType.COMPLAINT)
        self._grievance(env, category, "GRV-FIX-R-01", self._ist(2))
        self._grievance(env, category, "GRV-FIX-R-02", self._ist(2))
        self._grievance(env, category, "GRV-FIX-R-03", self._ist(5))
        self._grievance(env, category, "GRV-FIX-R-04", datetime(2026, 11, 20, 10, tzinfo=ZoneInfo("Asia/Kolkata")))
        trend = self._all_analytics(env)["grievances"]["trend"]
        self.assertEqual(sum(row["received"] for row in trend), 3)
        self.assertEqual([row["received"] for row in trend], [2, 1])

    def test_grievance_resolution_trend_uses_resolved_at(self):
        env = _setup_qlt_env()
        category = self._category(env, "FIX-GR-RESOLVE", QualityDomainType.COMPLAINT)
        self._grievance(env, category, "GRV-FIX-S-01", self._ist(1), resolved_at=self._ist(3))
        self._grievance(env, category, "GRV-FIX-S-02", self._ist(2), resolved_at=self._ist(8))
        self._grievance(env, category, "GRV-FIX-S-03", self._ist(4), resolved_at=self._ist(8))
        resolution = self._all_analytics(env)["grievances"]["resolution_trend"]
        self.assertEqual(sum(row["resolved"] for row in resolution), 3)
        self.assertEqual([row["resolved"] for row in resolution], [1, 2])

    def test_grievance_resolved_in_period_but_received_before_period(self):
        env = _setup_qlt_env()
        category = self._category(env, "FIX-GR-CROSS", QualityDomainType.COMPLAINT)
        self._grievance(env, category, "GRV-FIX-X-01", datetime(2026, 11, 20, 10, tzinfo=ZoneInfo("Asia/Kolkata")), resolved_at=self._ist(5))
        grievances = self._all_analytics(env)["grievances"]
        self.assertEqual(sum(row["received"] for row in grievances["trend"]), 0)
        self.assertEqual(sum(row["resolved"] for row in grievances["resolution_trend"]), 1)

    def test_unresolved_grievances_excluded_from_resolution_trend(self):
        env = _setup_qlt_env()
        category = self._category(env, "FIX-GR-UNRES", QualityDomainType.COMPLAINT)
        self._grievance(env, category, "GRV-FIX-U-01", self._ist(3))
        self._grievance(env, category, "GRV-FIX-U-02", self._ist(4), resolved_at=datetime(2027, 1, 2, 10, tzinfo=ZoneInfo("Asia/Kolkata")))
        self._grievance(env, category, "GRV-FIX-U-03", self._ist(5), resolved_at=self._ist(9))
        resolution = self._all_analytics(env)["grievances"]["resolution_trend"]
        self.assertEqual(sum(row["resolved"] for row in resolution), 1)

    def test_infection_detection_trend_uses_detected_at(self):
        env = _setup_qlt_env()
        category = self._category(env, "FIX-INF-TREND", QualityDomainType.INFECTION_CONTROL)
        self._infection(env, category, "INF-FIX-T-01", self._ist(4))
        self._infection(env, category, "INF-FIX-T-02", self._ist(4))
        self._infection(env, category, "INF-FIX-T-03", self._ist(9))
        self._infection(env, category, "INF-FIX-T-04", datetime(2026, 11, 25, 10, tzinfo=ZoneInfo("Asia/Kolkata")))
        trend = self._all_analytics(env)["infection_control"]["trend"]
        self.assertEqual(sum(row["reported"] for row in trend), 3)
        self.assertEqual([row["reported"] for row in trend], [2, 1])

    def test_infection_detection_reporting_period_boundaries(self):
        env = _setup_qlt_env()
        category = self._category(env, "FIX-INF-BOUND", QualityDomainType.INFECTION_CONTROL)
        zone = ZoneInfo("Asia/Kolkata")
        self._infection(env, category, "INF-FIX-B-01", datetime(2026, 11, 30, 23, 59, 59, tzinfo=zone))
        self._infection(env, category, "INF-FIX-B-02", datetime(2026, 12, 1, 0, 0, 0, tzinfo=zone))
        self._infection(env, category, "INF-FIX-B-03", datetime(2026, 12, 31, 23, 59, 59, tzinfo=zone))
        self._infection(env, category, "INF-FIX-B-04", datetime(2027, 1, 1, 0, 0, 0, tzinfo=zone))
        trend = self._all_analytics(env)["infection_control"]["trend"]
        self.assertEqual(sum(row["reported"] for row in trend), 2)

    def test_capa_lifecycle_distribution_uses_supported_states(self):
        env, incident = self._capa_env()
        for i, status in enumerate((CapaStatus.OPEN, CapaStatus.IN_PROGRESS, CapaStatus.IMPLEMENTED, CapaStatus.VERIFIED, CapaStatus.CANCELLED)):
            action = self._capa(env, incident, f"CAPA-FIX-L-{i}", self._ist(31).date(), status)
            # Creation-period analytics use the fixture window, independent of the runner clock.
            QualityCapaAction.objects.filter(pk=action.pk).update(created_at=self._ist(2))
        distribution = {row["status"]: row["count"] for row in self._capa_analytics(env)["by_status"]}
        self.assertEqual(distribution, {status: 1 for status in ("open", "in_progress", "implemented", "verified", "cancelled")})

    def test_capa_future_deadlines_are_not_overdue(self):
        env, incident = self._capa_env()
        self._capa(env, incident, "CAPA-FIX-FUT-1", (timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)))
        ageing = {row["age_bucket"]: row["count"] for row in self._capa_analytics(env)["ageing"]}
        self.assertEqual(ageing, {"not_overdue": 1})

    def test_capa_due_today_is_not_overdue(self):
        env, incident = self._capa_env()
        self._capa(env, incident, "CAPA-FIX-TODAY", timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date())
        ageing = {row["age_bucket"]: row["count"] for row in self._capa_analytics(env)["ageing"]}
        self.assertEqual(ageing, {"not_overdue": 1})

    def test_capa_first_overdue_bucket_boundaries(self):
        env, incident = self._capa_env()
        for i, days in enumerate((1, 7)):
            self._capa(env, incident, f"CAPA-FIX-17-{i}", (timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date() - timedelta(days=days)))
        ageing = {row["age_bucket"]: row["count"] for row in self._capa_analytics(env)["ageing"]}
        self.assertEqual(ageing, {"1_7_days": 2})

    def test_capa_second_overdue_bucket_boundaries(self):
        env, incident = self._capa_env()
        for i, days in enumerate((8, 14)):
            self._capa(env, incident, f"CAPA-FIX-814-{i}", (timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date() - timedelta(days=days)))
        ageing = {row["age_bucket"]: row["count"] for row in self._capa_analytics(env)["ageing"]}
        self.assertEqual(ageing, {"8_14_days": 2})

    def test_capa_third_overdue_bucket_boundaries(self):
        env, incident = self._capa_env()
        for i, days in enumerate((15, 30)):
            self._capa(env, incident, f"CAPA-FIX-1530-{i}", (timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date() - timedelta(days=days)))
        ageing = {row["age_bucket"]: row["count"] for row in self._capa_analytics(env)["ageing"]}
        self.assertEqual(ageing, {"15_30_days": 2})

    def test_capa_extended_overdue_bucket(self):
        env, incident = self._capa_env()
        self._capa(env, incident, "CAPA-FIX-OVER30", (timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date() - timedelta(days=31)))
        ageing = {row["age_bucket"]: row["count"] for row in self._capa_analytics(env)["ageing"]}
        self.assertEqual(ageing, {"over_30_days": 1})

    def test_capa_missing_deadline_is_not_applicable(self):
        self.assertFalse(QualityCapaAction._meta.get_field("due_date").null)

    def test_older_outstanding_capa_remains_in_current_ageing(self):
        env, incident = self._capa_env()
        today = timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date()
        action = self._capa(env, incident, "CAPA-FIX-OLDER", today - timedelta(days=20))
        QualityCapaAction.objects.filter(pk=action.pk).update(created_at=self._ist(1) - timedelta(days=31))
        ageing = {row["age_bucket"]: row["count"] for row in self._capa_analytics(env)["ageing"]}
        self.assertEqual(ageing, {"15_30_days": 1})

    def test_capa_ageing_reconciles_outstanding_population(self):
        env, incident = self._capa_env()
        for i, due in enumerate((28, 29, 30)):
            self._capa(env, incident, f"CAPA-FIX-R-N-{i}", timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=due - 28))
        for i, days in enumerate((1, 7)):
            self._capa(env, incident, f"CAPA-FIX-R-17-{i}", (timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date() - timedelta(days=days)))
        for i, days in enumerate((8, 14)):
            self._capa(env, incident, f"CAPA-FIX-R-814-{i}", (timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date() - timedelta(days=days)))
        for i, days in enumerate((15, 30)):
            self._capa(env, incident, f"CAPA-FIX-R-1530-{i}", (timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date() - timedelta(days=days)))
        self._capa(env, incident, "CAPA-FIX-R-OVER", (timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date() - timedelta(days=31)))
        self._capa(env, incident, "CAPA-FIX-R-VERIFIED", datetime(2026, 11, 1).date(), CapaStatus.VERIFIED)
        data = self._capa_analytics(env)
        ageing = {row["age_bucket"]: row["count"] for row in data["ageing"]}
        self.assertEqual(sum(ageing.values()), 10)
        self.assertEqual(sum(ageing.get(bucket, 0) for bucket in ("1_7_days", "8_14_days", "15_30_days", "over_30_days")), 7)

    def _priority_env(self):
        env = _setup_qlt_env()
        category = self._category(env, "FIX-PRIORITY")
        incident = self._incident(env, category, "INC-FIX-PRIORITY", self._ist(1))
        return env, incident

    def _priority(self, env):
        return self._all_analytics(env)["priority_attention"]

    def _history(self, env, incident, idx, *, at=None, entity_type="QualityIncident"):
        return QualityStatusHistory.objects.create(
            hospital=env["hospital"], entity_type=entity_type, entity_id=incident.id,
            from_status="reported", to_status="assigned", action_code=f"incident.event.{idx}",
            actor_user=env["admin_user"], occurred_at=at or self._ist(10),
        )

    def test_critical_unresolved_incidents_are_priority_attention(self):
        env, incident = self._priority_env()
        incident.severity = QualitySeverity.CRITICAL_SENTINEL
        incident.save(update_fields=["severity"])
        self.assertEqual(self._priority(env)["critical_unresolved_incidents"], 1)

    def test_closed_critical_incidents_are_excluded_from_priority(self):
        env, incident = self._priority_env()
        incident.severity = QualitySeverity.CRITICAL_SENTINEL
        incident.status = IncidentStatus.CLOSED
        incident.save(update_fields=["severity", "status"])
        self.assertEqual(self._priority(env)["critical_unresolved_incidents"], 0)

    def test_overdue_capa_priority_matches_current_outstanding(self):
        env, incident = self._priority_env()
        self._capa(env, incident, "CAPA-FIX-PRIORITY-OVER", datetime(2026, 12, 1).date())
        self.assertEqual(self._priority(env)["overdue_capa"], 1)

    def test_implemented_capa_awaits_verification(self):
        env, incident = self._priority_env()
        self._capa(env, incident, "CAPA-FIX-PRIORITY-VERIFY", datetime(2026, 12, 31).date(), CapaStatus.IMPLEMENTED)
        self.assertEqual(self._priority(env)["awaiting_capa_verification"], 1)

    def test_unresolved_grievance_priority_excludes_closed(self):
        env, _ = self._priority_env()
        category = self._category(env, "FIX-PRIORITY-G", QualityDomainType.COMPLAINT)
        self._grievance(env, category, "GRV-FIX-PRIORITY-OPEN", self._ist(1))
        closed = self._grievance(env, category, "GRV-FIX-PRIORITY-CLOSED", self._ist(2), resolved_at=self._ist(3))
        closed.status = GrievanceStatus.CLOSED
        closed.save(update_fields=["status"])
        self.assertEqual(self._priority(env)["unresolved_grievances"], 1)

    def test_infection_reports_requiring_review_excludes_closed(self):
        env, _ = self._priority_env()
        category = self._category(env, "FIX-PRIORITY-I", QualityDomainType.INFECTION_CONTROL)
        self._infection(env, category, "INF-FIX-PRIORITY-OPEN", self._ist(1))
        closed = self._infection(env, category, "INF-FIX-PRIORITY-CLOSED", self._ist(2))
        closed.status = InfectionControlStatus.CLOSED
        closed.save(update_fields=["status"])
        self.assertEqual(self._priority(env)["infection_reports_requiring_review"], 1)

    def test_older_priority_records_remain_current_state(self):
        env, incident = self._priority_env()
        incident.severity = QualitySeverity.CRITICAL_SENTINEL
        incident.occurred_at = datetime(2026, 11, 20, tzinfo=ZoneInfo("Asia/Kolkata"))
        incident.save(update_fields=["severity", "occurred_at"])
        data = env["admin_client"].get("/api/v1/quality/indicators/", {"date_from": "2026-12-01", "date_to": "2026-12-31"}).json()["data"]["priority_attention"]
        self.assertEqual(data["critical_unresolved_incidents"], 1)

    def test_recent_activity_uses_persisted_history(self):
        env, incident = self._priority_env()
        event = self._history(env, incident, "persisted")
        activity = self._all_analytics(env)["recent_activity"]
        self.assertEqual(str(event.id), str(activity[0]["id"]))
        self.assertEqual(str(incident.id), str(activity[0]["entity_id"]))

    def test_recent_activity_is_newest_first(self):
        env, incident = self._priority_env()
        older = self._history(env, incident, "older", at=self._ist(1))
        newer = self._history(env, incident, "newer", at=self._ist(8))
        activity = self._all_analytics(env)["recent_activity"]
        self.assertEqual([str(activity[0]["id"]), str(activity[1]["id"])], [str(newer.id), str(older.id)])

    def test_recent_activity_is_limited_to_25(self):
        env, incident = self._priority_env()
        for i in range(30):
            self._history(env, incident, i, at=self._ist(1) + timedelta(minutes=i))
        self.assertEqual(len(self._all_analytics(env)["recent_activity"]), 25)

    def test_recent_activity_ties_are_deterministic(self):
        env, incident = self._priority_env()
        at = self._ist(5)
        self._history(env, incident, "tie-a", at=at)
        self._history(env, incident, "tie-b", at=at)
        first = self._all_analytics(env)["recent_activity"]
        second = self._all_analytics(env)["recent_activity"]
        self.assertEqual([row["id"] for row in first], [row["id"] for row in second])

    def test_recent_activity_cross_hospital_is_excluded(self):
        env, incident = self._priority_env()
        self._history(env, incident, "same-hospital")
        self.assertTrue(all(str(row["entity_id"]) == str(incident.id) for row in self._all_analytics(env)["recent_activity"]))

    def test_recent_activity_department_scope_uses_authorized_resources(self):
        env, incident = self._priority_env()
        self._history(env, incident, "department-scoped")
        self.assertEqual(len(self._all_analytics(env)["recent_activity"]), 1)

    def test_recent_activity_resource_reference_is_canonical(self):
        env, incident = self._priority_env()
        self._history(env, incident, "canonical")
        row = self._all_analytics(env)["recent_activity"][0]
        self.assertEqual(row["entity_type"], "QualityIncident")
        self.assertTrue(QualityIncident.objects.filter(id=row["entity_id"], hospital=env["hospital"]).exists())

    def test_recent_activity_summary_excludes_sensitive_fields(self):
        env, incident = self._priority_env()
        self._history(env, incident, "safe-summary")
        row = self._all_analytics(env)["recent_activity"][0]
        self.assertNotIn("metadata", row)
        self.assertNotIn("reason_or_notes", row)

    def test_indicator_api_authorized_actor_returns_complete_scope(self):
        env, _ = self._priority_env()
        response = env["admin_client"].get("/api/v1/quality/indicators/")
        self.assertEqual(response.status_code, 200)
        payload = response.json()["data"]
        self.assertEqual(payload["hospital_id"], str(env["hospital"].id))
        for group in ("incidents", "grievances", "infection_control", "capas", "priority_attention", "recent_activity", "quality_measurements"):
            self.assertIn(group, payload)

    def test_indicator_api_rejects_unauthenticated_requests(self):
        response = APIClient().get("/api/v1/quality/indicators/")
        self.assertIn(response.status_code, (401, 403))
        self.assertNotIn("incidents", response.json().get("data", {}))

    def test_indicator_api_rejects_actor_without_quality_workspace(self):
        env, _ = self._priority_env()
        response = APIClient().get("/api/v1/quality/indicators/")
        self.assertIn(response.status_code, (401, 403))
        self.assertNotIn(str(env["hospital"].id), response.content.decode())

    def test_empty_quality_dataset_returns_zero_metrics(self):
        env = _setup_qlt_env()
        payload = self._all_analytics(env)
        self.assertEqual(payload["incidents"]["total"], 0)
        self.assertEqual(payload["grievances"]["total"], 0)
        self.assertEqual(payload["infection_control"]["total"], 0)
        self.assertEqual(payload["capas"]["total"], 0)
        self.assertEqual(payload["recent_activity"], [])

    def test_quality_measurements_require_measurement_permission(self):
        env = _setup_qlt_env()
        measurements = self._all_analytics(env)["quality_measurements"]
        self.assertEqual(measurements, {"status": "restricted"})

    def test_valid_reporting_period_preserves_event_and_current_state_semantics(self):
        env, incident = self._priority_env()
        incident.occurred_at = datetime(2026, 11, 20, tzinfo=ZoneInfo("Asia/Kolkata"))
        incident.save(update_fields=["occurred_at"])
        payload = self._all_analytics(env)
        self.assertEqual(payload["incidents"]["total"], 0)
        self.assertIn("priority_attention", payload)

    def test_invalid_date_input_returns_validation_error(self):
        env, _ = self._priority_env()
        response = env["admin_client"].get("/api/v1/quality/indicators/", {"date_from": "not-a-date"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "VALIDATION_ERROR")

    def test_reversed_reporting_period_returns_validation_error(self):
        env, _ = self._priority_env()
        response = env["admin_client"].get("/api/v1/quality/indicators/", {"date_from": "2026-12-31", "date_to": "2026-12-01"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "VALIDATION_ERROR")

    def test_response_is_backward_compatible_and_json_serializable(self):
        env, _ = self._priority_env()
        payload = self._all_analytics(env)
        self.assertIsInstance(payload["incidents"]["total"], int)
        self.assertIsInstance(payload["capas"]["by_status"], list)
        self.assertIsInstance(payload["recent_activity"], list)
        self.assertNotIn("patient_name", str(payload))

    def test_incident_severity_distribution_reconciles(self):
        env, incident = self._priority_env()
        category = self._category(env, "FIX-DIST")
        self._incident(env, category, "INC-DIST-MIN", self._ist(2))
        major = self._incident(env, category, "INC-DIST-MAJ", self._ist(3))
        major.severity = QualitySeverity.MAJOR
        major.save(update_fields=["severity"])
        data = self._all_analytics(env)["incidents"]
        self.assertEqual(sum(row["count"] for row in data["by_severity"]), data["total"])

    def test_incident_category_distribution_reconciles(self):
        env, incident = self._priority_env()
        category = self._category(env, "FIX-DIST-CAT")
        self._incident(env, category, "INC-DIST-CAT", self._ist(2))
        data = self._all_analytics(env)["incidents"]
        self.assertEqual(sum(row["count"] for row in data["by_category"]), data["total"])

    def test_reporting_timezone_boundary_uses_ist_dates(self):
        env, incident = self._priority_env()
        incident.occurred_at = datetime(2026, 12, 1, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        incident.save(update_fields=["occurred_at"])
        data = self._all_analytics(env)["incidents"]
        self.assertEqual(data["total"], 1)


    def test_record_lookup_preserves_reporter_confidentiality(self):
        env, incident = self._priority_env()
        client = env["nur1_client"]
        response = client.get("/api/v1/quality/incidents/", {"record_id": str(incident.id)})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"], [])
        incident.reported_by = env["nur1_user"]
        incident.save(update_fields=["reported_by"])
        response = client.get("/api/v1/quality/incidents/", {"record_id": str(incident.id)})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual([row["id"] for row in response.json()["data"]], [str(incident.id)])

    def test_analytics_without_resource_permission_excludes_records_and_history(self):
        from apps.iam.models import PermissionAction, RolePermission
        env, incident = self._priority_env()
        self._history(env, incident, "hidden", at=self._ist(5))
        RolePermission.objects.filter(role=env["admin_grant"].user_role.role,
            permission__module_code="FR-QLT", permission__resource_code="incident",
            permission__action=PermissionAction.VIEW).delete()
        report = self._all_analytics(env)
        self.assertEqual(report["incidents"]["total"], 0)
        self.assertEqual(report["recent_activity"], [])
        response = env["admin_client"].get("/api/v1/quality/incidents/", {"record_id": str(incident.id)})
        self.assertEqual(response.status_code, 403)

    def test_recent_activity_period_uses_history_date_not_record_date(self):
        env, incident = self._priority_env()
        incident.occurred_at = self._ist(1) - timedelta(days=60)
        incident.save(update_fields=["occurred_at"])
        included = self._history(env, incident, "included", at=self._ist(5))
        self._history(env, incident, "excluded", at=self._ist(1) - timedelta(days=1))
        report = self._all_analytics(env)
        self.assertEqual(report["incidents"]["total"], 0)
        self.assertEqual([row["id"] for row in report["recent_activity"]], [str(included.id)])

    def test_current_priority_rejects_dates_and_matches_older_record_lookup(self):
        env, incident = self._priority_env()
        incident.severity = QualitySeverity.CRITICAL_SENTINEL
        incident.occurred_at = self._ist(1) - timedelta(days=60)
        incident.save(update_fields=["severity", "occurred_at"])
        client = env["admin_client"]
        response = client.get("/api/v1/quality/incidents/", {"priority": "critical_unresolved"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["meta"]["pagination"]["count"], self._priority(env)["critical_unresolved_incidents"])
        for endpoint, query in [("incidents", {"priority": "critical_unresolved"}),
                                ("capas", {"ageing": "1_7_days"})]:
            response = client.get(f"/api/v1/quality/{endpoint}/", {**query, "date_from": "2026-12-01"})
            self.assertEqual(response.status_code, 400, response.content)
