"""Validated drill-down filters applied only to already authorized querysets."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core.exceptions import FieldDoesNotExist
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError


def apply_list_filters(qs, request, actor, *, department_fields, dates, priorities):
    params = request.query_params
    if raw := params.get("record_id"):
        from .services import parse_uuid_or_404
        qs = qs.filter(id=parse_uuid_or_404(raw, qs.model.__name__))
    if state := params.get("state"):
        if state not in ("open", "closed") or qs.model.__name__ == "QualityAuditRun":
            raise ValidationError({"state": "Use open or closed on operational records."})
        terminal = ["verified", "cancelled"] if qs.model.__name__ == "QualityCapaAction" else ["closed"]
        qs = qs.filter(status__in=terminal) if state == "closed" else qs.exclude(status__in=terminal)
    if (params.get("priority") or params.get("ageing")) and any(params.get(f"{prefix}_{suffix}") for prefix in dates for suffix in ("from", "to")):
        raise ValidationError({"date": "Current-state filters cannot be combined with reporting dates."})
    supported_dates = {f"{prefix}_{suffix}" for prefix in dates for suffix in ("from", "to")}
    for key in params:
        if key.endswith(("_from", "_to")) and key not in supported_dates:
            raise ValidationError({key: "Unsupported date filter."})
    if raw := params.get("department_id"):
        from .services import _resolve_active_department, parse_uuid_or_404
        if raw == "unassigned":
            if not actor.is_hospital_scoped:
                raise PermissionDenied("Hospital scope is required for unassigned records.")
            for field in department_fields:
                qs = qs.filter(**{f"{field}__isnull": True})
            raw = None
    if raw:
        department = _resolve_active_department(actor.hospital, parse_uuid_or_404(raw, "Department"))
        if not actor.is_hospital_scoped and department.id != actor.department_id:
            raise PermissionDenied("Cannot filter another department.")
        predicate = Q()
        for field in department_fields:
            predicate |= Q(**{field: department.id})
        qs = qs.filter(predicate)
    for name in ("status", "severity", "infection_type", "incident_domain"):
        if raw := params.get(name):
            try:
                field = qs.model._meta.get_field(name)
            except FieldDoesNotExist:
                raise ValidationError({name: "Unsupported filter for this resource."}) from None
            if raw not in dict(field.flatchoices):
                raise ValidationError({name: "Unsupported value."})
            qs = qs.filter(**{name: raw})
    if raw := params.get("category_id"):
        from .services import parse_uuid_or_404
        try:
            field = qs.model._meta.get_field("category_config")
        except FieldDoesNotExist:
            raise ValidationError({"category_id": "Unsupported filter for this resource."}) from None
        category_id = parse_uuid_or_404(raw, "QualityCategoryConfig")
        if not field.related_model.objects.filter(id=category_id, hospital=actor.hospital).exists():
            raise ValidationError({"category_id": "Unknown category."})
        qs = qs.filter(category_config_id=category_id)
    for prefix, field in dates.items():
        bounds = []
        for suffix in ("from", "to"):
            name = f"{prefix}_{suffix}"
            raw = params.get(name)
            try:
                value = datetime.strptime(raw, "%Y-%m-%d").date() if raw else None
            except ValueError:
                raise ValidationError({name: "Use YYYY-MM-DD."}) from None
            bounds.append(value)
        start, end = bounds
        if start and end and start > end:
            raise ValidationError({prefix: "Start date must not follow end date."})
        for value, lookup, boundary in ((start, "gte", time.min), (end, "lte", time.max)):
            if value:
                qs = qs.filter(**{f"{field}__{lookup}": datetime.combine(value, boundary, ZoneInfo("Asia/Kolkata"))})
    if priority := params.get("priority"):
        if priority not in priorities:
            raise ValidationError({"priority": "Unsupported priority filter."})
        qs = qs.filter(priorities[priority])
    if bucket := params.get("ageing"):
        from .models import CapaStatus
        today = timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date()
        buckets = {
            "not_overdue": Q(due_date__gte=today),
            "1_7_days": Q(due_date__lt=today, due_date__gte=today-timedelta(days=7)),
            "8_14_days": Q(due_date__lt=today-timedelta(days=7), due_date__gte=today-timedelta(days=14)),
            "15_30_days": Q(due_date__lt=today-timedelta(days=14), due_date__gte=today-timedelta(days=30)),
            "over_30_days": Q(due_date__lt=today-timedelta(days=30)),
        }
        if qs.model.__name__ != "QualityCapaAction" or bucket not in buckets:
            raise ValidationError({"ageing": "Unsupported ageing bucket."})
        qs = qs.filter(status__in=[CapaStatus.OPEN, CapaStatus.IN_PROGRESS, CapaStatus.IMPLEMENTED]).filter(buckets[bucket])
    return qs


def order_quality_queryset(qs, request, *defaults):
    """Stable allowlisted ordering and search on an authorized queryset."""
    fields = {f.name for f in qs.model._meta.fields}
    if term := request.query_params.get("search", "").strip():
        if len(term) > 200:
            raise ValidationError({"search": "Use at most 200 characters."})
        predicate = Q()
        for name in ("incident_number", "grievance_number", "surveillance_number", "capa_number", "audit_run_number", "title", "subject", "description", "action_plan", "organism_or_exposure"):
            if name in fields:
                predicate |= Q(**{name + "__icontains": term})
        qs = qs.filter(predicate)
    ordering = request.query_params.get("ordering")
    if ordering:
        if ordering.lstrip("-") not in fields.intersection({"created_at", "occurred_at", "detected_at", "audited_at", "due_date", "status", "severity", "title", "subject"}):
            raise ValidationError({"ordering": "Unsupported sort field."})
        return qs.order_by(ordering, "id")
    return qs.order_by(*defaults)
