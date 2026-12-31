"""Configurable, versioned measurement evidence. No built-in clinical thresholds."""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.views import APIView

from apps.administration.models import Department
from apps.common.audit import record_audit_event
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.services import has_scoped_permission

from . import services as svc
from .models import QualityMeasurementApproval as Approval
from .models import QualityMeasurementDefinition as Definition
from .models import QualityMeasurementEntry as Entry
from .permissions import (
    QLT_READ_ROLE_CODES,
    QLT_READ_WORKSPACES,
    QualityPortalPermission,
)


class DefinitionInput(serializers.Serializer):
    department_id = serializers.UUIDField()
    code = serializers.SlugField(max_length=64)
    name = serializers.CharField(max_length=160)
    description = serializers.CharField(
        max_length=4000, required=False, allow_blank=True, default=""
    )
    unit = serializers.CharField(max_length=40)
    target_kind = serializers.ChoiceField(
        choices=["none", "minimum", "maximum", "range"]
    )
    lower_target = serializers.DecimalField(
        max_digits=18, decimal_places=4, required=False, allow_null=True, default=None
    )
    upper_target = serializers.DecimalField(
        max_digits=18, decimal_places=4, required=False, allow_null=True, default=None
    )
    is_synthetic = serializers.BooleanField(default=False)

    def validate(self, data):
        kind, lower, upper = (
            data["target_kind"],
            data["lower_target"],
            data["upper_target"],
        )
        if (kind in ("minimum", "range")) != (lower is not None) or (
            kind in ("maximum", "range")
        ) != (upper is not None):
            raise serializers.ValidationError(
                "Supply only the bounds required by the chosen target type."
            )
        if kind == "range" and lower > upper:
            raise serializers.ValidationError(
                "Lower target must not exceed upper target."
            )
        return data


class EntryInput(serializers.Serializer):
    definition_id = serializers.UUIDField()
    measured_on = serializers.DateField()
    value = serializers.DecimalField(max_digits=18, decimal_places=4)
    notes = serializers.CharField(
        max_length=4000, required=False, allow_blank=True, default=""
    )
    supersedes_id = serializers.UUIDField(required=False, allow_null=True, default=None)

    def validate(self, data):
        if data["measured_on"] > timezone.localdate():
            raise serializers.ValidationError(
                "Measurement date cannot be in the future."
            )
        if data["supersedes_id"] and not data["notes"].strip():
            raise serializers.ValidationError("A correction requires an explanation.")
        return data


class ApprovalInput(serializers.Serializer):
    definition_id = serializers.UUIDField()
    reference = serializers.CharField(max_length=500)
    rationale = serializers.CharField(max_length=4000)


class ReportInput(serializers.Serializer):
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    department_id = serializers.UUIDField(required=False)

    def validate(self, data):
        data.setdefault("date_to", timezone.localdate())
        data.setdefault("date_from", data["date_to"] - timedelta(days=29))
        if data["date_from"] > data["date_to"]:
            raise serializers.ValidationError("Start date must not follow end date.")
        if (data["date_to"] - data["date_from"]).days > 366:
            raise serializers.ValidationError("Select at most 367 reporting days.")
        return data


def actor_for(request, action):
    return svc.resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "measurement", action)],
        audit_resource_type="QualityMeasurement",
    )


def definitions(actor):
    qs = Definition.objects.filter(hospital=actor.hospital).select_related(
        "department", "approval"
    )
    if not actor.is_hospital_scoped:
        if not actor.department_id:
            raise PermissionDenied("Department assignment required.")
        qs = qs.filter(department_id=actor.department_id)
    return qs


def assessment(definition, value):
    if definition.target_kind == "none":
        return "No target configured"
    if not definition.is_synthetic and not hasattr(definition, "approval"):
        return "Draft target — not assessed"
    met = (definition.lower_target is None or value >= definition.lower_target) and (
        definition.upper_target is None or value <= definition.upper_target
    )
    return ("Illustrative only: " if definition.is_synthetic else "") + (
        "within target" if met else "outside target"
    )


def definition_data(obj):
    approval = getattr(obj, "approval", None)
    return dict(
        id=str(obj.id),
        department_id=str(obj.department_id),
        department=obj.department.name,
        code=obj.code,
        version=obj.version,
        name=obj.name,
        description=obj.description,
        unit=obj.unit,
        target_kind=obj.target_kind,
        lower_target=str(obj.lower_target) if obj.lower_target is not None else None,
        upper_target=str(obj.upper_target) if obj.upper_target is not None else None,
        is_synthetic=obj.is_synthetic,
        status="synthetic"
        if obj.is_synthetic
        else ("approved" if approval else "draft"),
        approval_reference=approval.reference if approval else None,
        approved_at=approval.created_at.isoformat() if approval else None,
    )


def measurement_report(request):
    actor = actor_for(request, PermissionAction.VIEW)
    form = ReportInput(data=request.query_params)
    form.is_valid(raise_exception=True)
    filters = form.validated_data
    qs = definitions(actor)
    if filters.get("department_id"):
        dept = filters["department_id"]
        if not actor.is_hospital_scoped and dept != actor.department_id:
            raise PermissionDenied("Cannot access another department.")
        if not Department.objects.filter(
            id=dept, hospital=actor.hospital, is_active=True
        ).exists():
            raise ValidationError("Invalid department.")
        qs = qs.filter(department_id=dept)
    data = []
    for definition in qs:
        row = definition_data(definition)
        entries = list(
            definition.entries.filter(
                measured_on__range=(filters["date_from"], filters["date_to"])
            ).select_related("correction")
        )
        row["entries"] = [
            dict(
                id=str(e.id),
                measured_on=e.measured_on.isoformat(),
                value=str(e.value),
                notes=e.notes,
                supersedes_id=str(e.supersedes_id) if e.supersedes_id else None,
                superseded=hasattr(e, "correction"),
                assessment=assessment(definition, e.value),
            )
            for e in entries
        ]
        row["active_count"] = sum(not hasattr(e, "correction") for e in entries)
        data.append(row)
    departments = Department.objects.filter(hospital=actor.hospital, is_active=True)
    if not actor.is_hospital_scoped:
        departments = departments.filter(id=actor.department_id)
    permissions = {
        action: has_scoped_permission(
            actor.user,
            actor.grant,
            module_code="FR-QLT",
            resource_code="measurement",
            action=action,
            department_id=filters.get("department_id") or actor.department_id,
        )
        for action in ["create", "configure", "approve"]
    }
    return dict(
        status="available" if data else "unconfigured",
        definitions=data,
        departments=list(departments.values("id", "name")),
        permissions=permissions,
        date_from=filters["date_from"].isoformat(),
        date_to=filters["date_to"].isoformat(),
    )


def measurement_summary(request):
    try:
        report = measurement_report(request)
        return dict(
            status=report["status"],
            definition_count=len(report["definitions"]),
            entry_count=sum(d["active_count"] for d in report["definitions"]),
        )
    except PermissionDenied:
        return dict(status="restricted")
    except ValidationError:
        return dict(status="range_not_supported")


class QualityMeasurementView(APIView):
    permission_classes = [QualityPortalPermission]
    allowed_workspaces = QLT_READ_WORKSPACES
    allowed_role_codes = QLT_READ_ROLE_CODES

    def get(self, request):
        return api_success(measurement_report(request), request=request)

    def post(self, request):
        operation = request.data.get("operation")
        contract = {
            "configure": (PermissionAction.CONFIGURE, DefinitionInput),
            "record": (PermissionAction.CREATE, EntryInput),
            "approve": (PermissionAction.APPROVE, ApprovalInput),
        }
        if operation not in contract:
            raise ValidationError("Unknown measurement operation.")
        action, serializer = contract[operation]
        actor = actor_for(request, action)
        form = serializer(data=request.data)
        form.is_valid(raise_exception=True)
        payload = form.validated_data

        def work():
            with transaction.atomic():
                if operation == "configure":
                    department = (
                        Department.objects.select_for_update()
                        .filter(
                            id=payload["department_id"],
                            hospital=actor.hospital,
                            is_active=True,
                        )
                        .first()
                    )
                    if not department:
                        raise ValidationError("Invalid department.")
                    if (
                        not actor.is_hospital_scoped
                        and department.id != actor.department_id
                    ):
                        raise PermissionDenied("Cannot configure another department.")
                    prior = Definition.objects.filter(
                        hospital=actor.hospital,
                        department=department,
                        code=payload["code"],
                    )
                    synthetic = payload[
                        "is_synthetic"
                    ] or settings.SETTINGS_MODULE.endswith(".quality_preview")
                    if prior.exists() and prior.first().is_synthetic != synthetic:
                        raise ValidationError(
                            "Synthetic classification cannot change across revisions."
                        )
                    version = (prior.aggregate(v=Max("version"))["v"] or 0) + 1
                    values = {
                        k: v
                        for k, v in payload.items()
                        if k not in ("department_id", "is_synthetic")
                    }
                    obj = Definition.objects.create(
                        hospital=actor.hospital,
                        department=department,
                        created_by=actor.user,
                        version=version,
                        is_synthetic=synthetic,
                        **values,
                    )
                else:
                    obj = (
                        definitions(actor)
                        .select_for_update(of=("self",))
                        .filter(id=payload["definition_id"])
                        .first()
                    )
                    if not obj:
                        raise NotFound()
                    if operation == "approve":
                        if obj.is_synthetic:
                            raise ValidationError(
                                "Synthetic targets cannot receive clinical approval."
                            )
                        if obj.target_kind == "none":
                            raise ValidationError("Configure a target before approval.")
                        if obj.created_by_id == actor.user.id:
                            raise PermissionDenied(
                                "A separate authorized approver is required."
                            )
                        if hasattr(obj, "approval"):
                            raise ValidationError("This version is already approved.")
                        Approval.objects.create(
                            definition=obj,
                            approved_by=actor.user,
                            reference=payload["reference"],
                            rationale=payload["rationale"],
                        )
                    else:
                        previous = None
                        if payload["supersedes_id"]:
                            previous = Entry.objects.filter(
                                id=payload["supersedes_id"], definition=obj
                            ).first()
                            if (
                                not previous
                                or Entry.objects.filter(supersedes=previous).exists()
                            ):
                                raise ValidationError(
                                    "Select an uncorrected entry from this definition."
                                )
                            if previous.measured_on != payload["measured_on"]:
                                raise ValidationError(
                                    "Corrections must preserve the original measurement date."
                                )
                        Entry.objects.create(
                            definition=obj,
                            recorded_by=actor.user,
                            measured_on=payload["measured_on"],
                            value=payload["value"],
                            notes=payload["notes"],
                            supersedes=previous,
                        )
                svc._record_status_history(
                    hospital=actor.hospital,
                    entity_type="QualityMeasurementDefinition",
                    entity_id=obj.id,
                    from_status="",
                    to_status=operation,
                    action_code="measurement." + operation,
                    actor=actor,
                    reason_or_notes=payload.get("notes", payload.get("rationale", "")),
                    metadata={"payload": {k: str(v) for k, v in payload.items()}},
                )
                record_audit_event(
                    request=request,
                    actor_user=actor.user,
                    actor_role_code=actor.role_code,
                    action="qlt.measurement." + operation,
                    module_code="FR-QLT",
                    resource_type="QualityMeasurementDefinition",
                    resource_id=obj.id,
                    after_snapshot={
                        "version": obj.version,
                        "synthetic": obj.is_synthetic,
                        "operation": operation,
                    },
                )
                return 201, {"id": str(obj.id)}

        _, body, replayed = svc._execute_serialized_idempotent(
            scope="qlt.measurement." + operation,
            actor=actor,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
            payload=payload,
            work_fn=work,
        )
        return api_success(body, request=request, status=200 if replayed else 201)
