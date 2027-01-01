"""Focused real-auth API diagnostics; write checks are rolled back in preview DB."""

import json
import uuid
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.quality.models import QualityMeasurementApproval as Approval
from apps.quality.models import QualityMeasurementDefinition as Definition
from apps.quality.models import QualityMeasurementEntry as Entry

from .quality_preview_manifest import HttpSession
from .seed_quality_preview import verify_preview_database


class Command(BaseCommand):
    help = "Verify measurement APIs in isolated preview; rollback all diagnostic writes"

    def handle(self, *args, **options):
        identity = verify_preview_database()
        checks = []

        def expect(condition, label):
            if not condition:
                raise CommandError("FAIL: " + label)
            checks.append(label)

        base = "http://api-web:8000/api/v1"
        session = HttpSession()
        session.get(base + "/auth/csrf/").raise_for_status()
        login = session.post(
            base + "/auth/login/",
            json={
                "username": "quality.preview",
                "password": Path("/run/secrets/admin_password").read_text().strip(),
                "workspace_slug": "quality",
            },
            headers={"X-CSRFToken": session.cookies.get("csrftoken")},
        )
        expect(login.status_code == 200, "Normal HTTP authentication succeeds")
        response = session.get(base + "/quality/measurements/")
        expect(response.status_code == 200, "Running real backend serves measurements")
        data = response.json()["data"]
        expect(len(data["definitions"]) >= 5, "Persisted synthetic definitions visible")
        expect(
            all(d["status"] == "synthetic" for d in data["definitions"]),
            "Preview targets are explicitly synthetic",
        )
        expected = Entry.objects.filter(
            correction__isnull=True,
            measured_on__range=(data["date_from"], data["date_to"]),
        ).count()
        expect(
            sum(d["active_count"] for d in data["definitions"]) == expected,
            "Default report reconciles persisted observations within returned dates",
        )
        response = session.get(base + "/quality/indicators/")
        expect(
            response.status_code == 200
            and response.json()["data"]["quality_measurements"]["status"]
            == "available",
            "Overview exposes available capability",
        )
        response = session.get(base + "/quality/operations/")
        expect(response.status_code == 200, "Quality operation metadata loads")
        baseline = (
            Definition.objects.count(),
            Entry.objects.count(),
            Approval.objects.count(),
        )
        with transaction.atomic():

            def client(username, secret):
                c = APIClient(enforce_csrf_checks=True)
                c.get("/api/v1/auth/csrf/", HTTP_HOST="127.0.0.1")
                result = c.post(
                    "/api/v1/auth/login/",
                    {
                        "username": username,
                        "password": Path("/run/secrets/" + secret).read_text().strip(),
                        "workspace_slug": "quality",
                    },
                    format="json",
                    HTTP_HOST="127.0.0.1",
                    HTTP_X_CSRFTOKEN=c.cookies["csrftoken"].value,
                )
                expect(
                    result.status_code == 200,
                    username + " authenticates normally for rollback diagnostics",
                )
                return c

            admin = client("quality.preview", "admin_password")
            department = client("quality.department", "department_password")

            def post(c, payload, key=None):
                return c.post(
                    "/api/v1/quality/measurements/",
                    payload,
                    format="json",
                    HTTP_HOST="127.0.0.1",
                    HTTP_X_CSRFTOKEN=c.cookies["csrftoken"].value,
                    HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()),
                )

            def get(c, query=""):
                return c.get(
                    "/api/v1/quality/measurements/" + query, HTTP_HOST="127.0.0.1"
                )

            scoped = get(department)
            expect(
                scoped.status_code == 200
                and len(scoped.data["data"]["definitions"]) == 1,
                "Department reader sees only its own series",
            )
            allowed = scoped.data["data"]["definitions"][0]["department_id"]
            other = next(
                d for d in data["definitions"] if d["department_id"] != allowed
            )
            expect(
                get(department, "?department_id=" + other["department_id"]).status_code
                == 403,
                "Cross-department reading denied",
            )
            definition = data["definitions"][0]
            config = {
                "operation": "configure",
                "department_id": definition["department_id"],
                "code": "synthetic-rollback-diagnostic",
                "name": "SYNTHETIC rolled-back diagnostic",
                "unit": "demo units",
                "target_kind": "range",
                "lower_target": "40",
                "upper_target": "60",
            }
            expect(
                post(department, config).status_code == 403,
                "View-only account cannot configure",
            )
            bad = {**config, "lower_target": "70"}
            expect(post(admin, bad).status_code == 400, "Invalid target range rejected")
            key = str(uuid.uuid4())
            created = post(admin, config, key)
            expect(created.status_code == 201, "Authorized configuration persists")
            definition_id = created.data["data"]["id"]
            expect(
                Definition.objects.get(id=definition_id).is_synthetic,
                "Preview forces synthetic classification",
            )
            expect(
                post(admin, config, key).status_code == 200
                and Definition.objects.filter(code=config["code"]).count() == 1,
                "Configuration retries are idempotent",
            )
            revised = post(admin, {**config, "upper_target": "65"})
            expect(
                revised.status_code == 201
                and Definition.objects.get(id=revised.data["data"]["id"]).version == 2,
                "Revision creates version 2 without replacing history",
            )
            approval = {
                "operation": "approve",
                "definition_id": definition_id,
                "reference": "Synthetic diagnostic reference",
                "rationale": "Demonstration only",
            }
            expect(
                post(admin, approval).status_code == 400,
                "Synthetic target approval rejected",
            )
            record = {
                "operation": "record",
                "definition_id": definition_id,
                "measured_on": timezone.localdate().isoformat(),
                "value": "42",
                "notes": "SYNTHETIC rollback diagnostic",
            }
            expect(
                post(department, record).status_code == 403,
                "View-only account cannot record",
            )
            key = str(uuid.uuid4())
            expect(
                post(admin, record, key).status_code == 201,
                "Authorized measurement entry succeeds",
            )
            expect(
                post(admin, record, key).status_code == 200
                and Entry.objects.filter(definition_id=definition_id).count() == 1,
                "Entry retry does not duplicate evidence",
            )
            original = Entry.objects.get(definition_id=definition_id)
            corrected = post(
                admin,
                {
                    **record,
                    "supersedes_id": str(original.id),
                    "value": "45",
                    "notes": "Corrected synthetic diagnostic",
                },
            )
            expect(
                corrected.status_code == 201
                and Entry.objects.filter(definition_id=definition_id).count() == 2,
                "Correction preserves original evidence",
            )
            report = get(admin).data["data"]
            d = next(d for d in report["definitions"] if d["id"] == definition_id)
            expect(
                d["active_count"] == 1 and len(d["entries"]) == 2,
                "Corrected observation counted once in reports",
            )
            expect(
                post(
                    admin,
                    {
                        **record,
                        "supersedes_id": str(original.id),
                        "value": "46",
                        "notes": "Duplicate correction",
                    },
                ).status_code
                == 400,
                "Repeated correction of superseded evidence rejected",
            )
            transaction.set_rollback(True)
        expect(
            baseline
            == (
                Definition.objects.count(),
                Entry.objects.count(),
                Approval.objects.count(),
            ),
            "All diagnostic writes rolled back; fixture counts preserved",
        )
        result = {
            "database": identity,
            "checks": checks,
            "passed": len(checks),
            "full_regression_run": False,
        }
        Path("/preview-output/measurement-checks.json").write_text(
            json.dumps(result, indent=2)
        )
        self.stdout.write(json.dumps(result, indent=2))
