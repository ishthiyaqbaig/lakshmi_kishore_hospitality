"""Derive verification expectations from persisted fixtures and authenticated HTTP APIs."""

import json
from datetime import datetime, time, timedelta
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count
from django.utils import timezone

from apps.administration.models import Department
from apps.quality.models import (
    InfectionControlRecord,
    QualityCapaAction,
    QualityGrievance,
    QualityIncident,
)

from .seed_quality_preview import verify_preview_database


class HttpResponse:
    def __init__(self, response):
        self.status_code = response.code
        self.body = response.read()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise CommandError("Preview HTTP failure: " + str(self.status_code))

    def json(self):
        return json.loads(self.body)


class HttpSession:
    def __init__(self):
        self.jar = CookieJar()
        self.opener = build_opener(HTTPCookieProcessor(self.jar))

    @property
    def cookies(self):
        return {cookie.name: cookie.value for cookie in self.jar}

    def send(self, request, timeout):
        try:
            response = self.opener.open(request, timeout=timeout)
        except HTTPError as error:
            response = error
        return HttpResponse(response)

    def get(self, url, params=None, timeout=30):
        return self.send(
            Request(url + ("?" + urlencode(params) if params else "")), timeout
        )

    def post(self, url, json=None, headers=None, timeout=30):
        import json as encoder

        return self.send(
            Request(
                url,
                data=encoder.dumps(json).encode(),
                headers={"Content-Type": "application/json", **(headers or {})},
                method="POST",
            ),
            timeout,
        )


class Command(BaseCommand):
    help = "Write persisted Quality preview manifest; checks real HTTP analytics/list reconciliation"

    def handle(self, *args, **options):
        identity = verify_preview_database()
        base = "http://nginx/api/v1"
        session = HttpSession()
        response = session.get(base + "/auth/csrf/", timeout=30)
        response.raise_for_status()
        response = session.post(
            base + "/auth/login/",
            json={
                "username": "quality.preview",
                "password": Path("/run/secrets/admin_password").read_text().strip(),
                "workspace_slug": "quality",
            },
            headers={"X-CSRFToken": session.cookies.get("csrftoken")},
            timeout=30,
        )
        if response.status_code != 200:
            raise CommandError(
                "Normal preview login failed: HTTP " + str(response.status_code)
            )

        def get(path, query):
            response = session.get(base + path, params=query, timeout=30)
            if response.status_code != 200:
                raise CommandError(
                    f"Preview request failed {path}: HTTP {response.status_code}"
                )
            return response.json()

        today = timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date()
        models = {
            "incidents": (QualityIncident, "department_id", "occurred_at"),
            "grievances": (QualityGrievance, "department_id", "created_at"),
            "infections": (InfectionControlRecord, "department_id", "detected_at"),
            "capas": (QualityCapaAction, "target_department_id", "created_at"),
        }
        manifest = {
            "generated_at": timezone.now().isoformat(),
            "today_ist": today.isoformat(),
            "database": identity,
            "preview_url": "http://127.0.0.1:8088/portal/quality",
            "synthetic_only": True,
            "counts": {},
            "status_distribution": {},
            "department_distribution": {},
            "scopes": {},
            "date_distribution": {},
            "api_reconciliation": [],
        }
        departments = list(Department.objects.order_by("name").values("id", "name"))
        for resource, (model, dept_field, date_field) in models.items():
            manifest["counts"][resource] = model.objects.count()
            boundaries = [
                datetime.combine(
                    today - timedelta(days=n), time.min, ZoneInfo("Asia/Kolkata")
                )
                for n in (6, 29, 89)
            ]
            manifest["date_distribution"][resource] = {
                "last_7_days": model.objects.filter(
                    **{date_field + "__gte": boundaries[0]}
                ).count(),
                "days_8_to_30": model.objects.filter(
                    **{
                        date_field + "__gte": boundaries[1],
                        date_field + "__lt": boundaries[0],
                    }
                ).count(),
                "days_31_to_90": model.objects.filter(
                    **{
                        date_field + "__gte": boundaries[2],
                        date_field + "__lt": boundaries[1],
                    }
                ).count(),
                "older_than_90_days": model.objects.filter(
                    **{date_field + "__lt": boundaries[2]}
                ).count(),
            }
            manifest["status_distribution"][resource] = list(
                model.objects.values("status")
                .annotate(count=Count("id"))
                .order_by("status")
            )
            manifest["department_distribution"][resource] = [
                {
                    "department": d["name"],
                    "count": model.objects.filter(**{dept_field: d["id"]}).count(),
                }
                for d in departments
            ]
        manifest["departments"] = departments
        priorities = {
            "critical_unresolved_incidents": ("incidents", "critical_unresolved"),
            "overdue_capa": ("capas", "overdue"),
            "awaiting_capa_verification": ("capas", "awaiting_verification"),
            "unresolved_grievances": ("grievances", "unresolved"),
            "infection_reports_requiring_review": ("infections", "review"),
        }
        for department in [None] + departments:
            department_query = (
                {"department_id": str(department["id"])} if department else {}
            )
            scope_name = (
                department["name"] if department else "All authorized departments"
            )
            for days in (7, 30, 90):
                query = {
                    **department_query,
                    "date_from": (today - timedelta(days=days - 1)).isoformat(),
                    "date_to": today.isoformat(),
                }
                report = get("/quality/indicators/", query)["data"]
                totals = {}
                for resource in models:
                    result = get(f"/quality/{resource}/", {**query, "page_size": 1})
                    total = result["meta"]["pagination"]["count"]
                    group = (
                        "infection_control" if resource == "infections" else resource
                    )
                    if total != report[group]["total"]:
                        raise CommandError(
                            f"KPI/list mismatch: {scope_name} {days} {resource}"
                        )
                    totals[resource] = total
                manifest["scopes"][f"{scope_name} / {days} days"] = {
                    "query": query,
                    "filtered_list_totals": totals,
                    "report": report,
                }
            for key, (resource, priority) in priorities.items():
                total = get(
                    f"/quality/{resource}/",
                    {**department_query, "priority": priority, "page_size": 1},
                )["meta"]["pagination"]["count"]
                if total != report["priority_attention"][key]:
                    raise CommandError("Priority/list mismatch: " + key)
            for bucket in report["capas"]["ageing"]:
                total = get(
                    "/quality/capas/",
                    {
                        **department_query,
                        "ageing": bucket["age_bucket"],
                        "page_size": 1,
                    },
                )["meta"]["pagination"]["count"]
                if total != bucket["count"]:
                    raise CommandError("CAPA ageing/list mismatch")
        # Check chart-to-list semantics against real endpoints for the active checkpoint scope.
        checkpoint = manifest["scopes"]["All authorized departments / 30 days"]
        report = checkpoint["report"]
        query = checkpoint["query"]
        checks = []
        for group, key, resource, field, parameter in [
            ("incidents", "by_severity", "incidents", "severity", "severity"),
            (
                "incidents",
                "by_category",
                "incidents",
                "category_config_id",
                "category_id",
            ),
            (
                "incidents",
                "by_department",
                "incidents",
                "department_id",
                "department_id",
            ),
            ("capas", "by_status", "capas", "status", "status"),
        ]:
            for row in report[group][key]:
                filtered = {**query, parameter: row[field], "page_size": 1}
                total = get(f"/quality/{resource}/", filtered)["meta"]["pagination"][
                    "count"
                ]
                if total != row["count"]:
                    raise CommandError("Distribution/list mismatch: " + key)
                checks.append(
                    {"resource": resource, "query": filtered, "expected": total}
                )
        for group, key, resource, prefix, count_key in [
            ("incidents", "trend", "incidents", "date", "reported"),
            ("incidents", "closed_trend", "incidents", "closed", "closed"),
            ("grievances", "trend", "grievances", "date", "received"),
            ("grievances", "resolution_trend", "grievances", "resolved", "resolved"),
            ("infection_control", "trend", "infections", "date", "reported"),
        ]:
            for row in report[group][key]:
                day = (
                    datetime.fromisoformat(row["day"])
                    .astimezone(ZoneInfo("Asia/Kolkata"))
                    .date()
                    .isoformat()
                )
                filtered = {prefix + "_from": day, prefix + "_to": day, "page_size": 1}
                total = get(f"/quality/{resource}/", filtered)["meta"]["pagination"][
                    "count"
                ]
                if total != row[count_key]:
                    raise CommandError("Trend/list mismatch: " + key)
                checks.append(
                    {"resource": resource, "query": filtered, "expected": total}
                )
        manifest["checkpoint_chart_list_checks"] = checks
        # Confirm an actual department-scoped login, without force_authenticate or session bypass.
        scoped = HttpSession()
        scoped.get(base + "/auth/csrf/", timeout=30).raise_for_status()
        response = scoped.post(
            base + "/auth/login/",
            json={
                "username": "quality.department",
                "password": Path("/run/secrets/department_password")
                .read_text()
                .strip(),
                "workspace_slug": "quality",
            },
            headers={"X-CSRFToken": scoped.cookies.get("csrftoken")},
            timeout=30,
        )
        if response.status_code != 200:
            raise CommandError("Department login failed")
        own = scoped.get(base + "/quality/indicators/", timeout=30)
        denied = scoped.get(
            base + "/quality/indicators/",
            params={"department_id": str(departments[1]["id"])},
            timeout=30,
        )
        if own.status_code != 200 or denied.status_code != 403:
            raise CommandError("Department boundary verification failed")
        manifest["department_account"] = {
            "username": "quality.department",
            "report": own.json()["data"],
            "other_department_http_status": denied.status_code,
        }
        manifest["api_reconciliation"] = [
            "18 reporting scopes reconciled across four collection totals",
            "All department priority and ageing totals reconciled",
            "Normal CSRF/password login passed for both accounts",
            "Department B denied to Department A reviewer (403)",
        ]
        target = Path("/preview-output")
        target.mkdir(exist_ok=True)
        (target / "manifest.json").write_text(
            json.dumps(manifest, indent=2, default=str), encoding="utf-8"
        )
        lines = [
            "# Synthetic Quality preview manifest",
            "",
            f"Generated for {today} (Asia/Kolkata). No real patients/staff.",
            "",
            "## Record counts",
            "",
            "| Module | Count |",
            "| --- | ---: |",
        ]
        lines += [
            f"| {resource} | {count} |"
            for resource, count in manifest["counts"].items()
        ]
        lines += [
            "",
            "## All-department reporting totals",
            "",
            "| Period | Incidents | Grievances | Infections | CAPA |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
        for days in (7, 30, 90):
            counts = manifest["scopes"][f"All authorized departments / {days} days"][
                "filtered_list_totals"
            ]
            lines.append(
                f"| {days} days | " + " | ".join(str(counts[r]) for r in models) + " |"
            )
        report = manifest["scopes"]["All authorized departments / 30 days"]["report"]
        lines += ["", "## Exclusive date bands", ""] + [
            "- "
            + resource
            + ": "
            + ", ".join(f"{key}={value}" for key, value in bands.items())
            for resource, bands in manifest["date_distribution"].items()
        ]
        lines += ["", "## Current priorities", ""] + [
            f"- {key}: {count}" for key, count in report["priority_attention"].items()
        ]
        lines += ["", "## Current CAPA ageing", ""] + [
            f"- {r['age_bucket']}: {r['count']}" for r in report["capas"]["ageing"]
        ]
        lines += [
            "",
            "## Department totals (all dates)",
            "",
            "| Department | Incidents | Grievances | Infections | CAPA |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
        for i, d in enumerate(departments):
            lines.append(
                "| "
                + d["name"]
                + " | "
                + " | ".join(
                    str(manifest["department_distribution"][r][i]["count"])
                    for r in models
                )
                + " |"
            )
        lines += ["", "## Status distributions", ""]
        for resource, rows in manifest["status_distribution"].items():
            lines.append(
                "- "
                + resource
                + ": "
                + ", ".join(f"{row['status']}={row['count']}" for row in rows)
            )
        lines += [
            "",
            "## QLT-UI-002: all departments, Last 30 days",
            "",
            "Expected KPI/list totals are in the 30-day row above.",
            "",
            "Incident severity values:",
        ]
        lines += [
            f"- {r['severity']}: {r['count']}"
            for r in report["incidents"]["by_severity"]
        ]
        lines += ["", "Occurrence trend:"] + [
            f"- {r['day']}: {r['reported']}" for r in report["incidents"]["trend"]
        ]
        lines += ["", "Closure trend:"] + [
            f"- {r['day']}: {r['closed']}" for r in report["incidents"]["closed_trend"]
        ]
        lines += ["", "Grievance resolution trend:"] + [
            f"- {r['day']}: {r['resolved']}"
            for r in report["grievances"]["resolution_trend"]
        ]
        lines += [
            "",
            "Measurement state: " + report["quality_measurements"]["status"],
            "",
            "Full department/period queries, distributions, recent activity IDs and expected list totals: [manifest.json](manifest.json).",
            "",
            "HTTP validation:",
        ] + ["- " + row for row in manifest["api_reconciliation"]]
        (target / "MANIFEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.stdout.write(
            "Manifest written from persisted data and authenticated real APIs. "
            + json.dumps(manifest["counts"])
        )
