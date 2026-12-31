from django.db import transaction
from rest_framework import serializers
from rest_framework.views import APIView

from apps.common.audit import record_audit_event
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission

from .closure_models import OperationalClosure
from .models import Department, HospitalProfile
from .services import active_hospital_for_grant


class ClosureInput(serializers.Serializer):
    department = serializers.UUIDField(required=False, allow_null=True)
    date = serializers.DateField()
    reason = serializers.CharField(max_length=250)
    active = serializers.BooleanField(default=True)


def describe_closure(row):
    return {"id": str(row.id), "department": str(row.department_id) if row.department_id else None,
            "date": row.date, "reason": row.reason, "active": row.active}


class ClosureView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {"GET": [("FR-ADM", "master_data", PermissionAction.VIEW)],
                      "POST": [("FR-ADM", "master_data", PermissionAction.CONFIGURE)],
                      "PUT": [("FR-ADM", "master_data", PermissionAction.CONFIGURE)]}
    allowed_workspaces = ("administration",)
    audit_module_code = "FR-ADM"

    def get(self, request):
        hospital = active_hospital_for_grant(request.active_grant)
        return api_success([describe_closure(r) for r in OperationalClosure.objects.filter(hospital=hospital)], request=request)

    def post(self, request):
        return self.save(request)

    def put(self, request, closure_id):
        return self.save(request, closure_id)

    def save(self, request, closure_id=None):
        from apps.appointments.models import Appointment, AppointmentStatus
        hospital = active_hospital_for_grant(request.active_grant)
        data = ClosureInput(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        with transaction.atomic():
            HospitalProfile.objects.select_for_update().get(id=hospital.id)
            department = None
            if v.get("department"):
                department = Department.objects.filter(id=v["department"], hospital=hospital, is_active=True).first()
                if not department:
                    raise serializers.ValidationError({"department": "Department is not available in this hospital."})
            row = OperationalClosure.objects.filter(id=closure_id, hospital=hospital).first() if closure_id else None
            if closure_id and not row:
                from rest_framework.exceptions import NotFound
                raise NotFound()
            duplicate = OperationalClosure.objects.filter(hospital=hospital, department=department, date=v["date"])
            if row:
                duplicate = duplicate.exclude(id=row.id)
            if duplicate.exists():
                raise serializers.ValidationError({"date": "A closure already exists for this scope and date."})
            if v["active"]:
                bookings = Appointment.objects.filter(department__hospital=hospital, appointment_date=v["date"],
                    status__in=[AppointmentStatus.REQUESTED, AppointmentStatus.CONFIRMED, AppointmentStatus.CHECKED_IN,
                                AppointmentStatus.WAITING, AppointmentStatus.IN_CONSULTATION])
                if department:
                    bookings = bookings.filter(department=department)
                if bookings.exists():
                    raise serializers.ValidationError({"date": "Resolve existing appointments before closing this date."})
            before = describe_closure(row) if row else None
            row = row or OperationalClosure(hospital=hospital)
            row.department, row.date, row.reason, row.active = department, v["date"], v["reason"], v["active"]
            row.updated_by = request.user
            row.save()
            after = describe_closure(row)
            record_audit_event(request=request, action="adm.closure.changed", module_code="FR-ADM",
                resource_type="OperationalClosure", resource_id=row.id, reason=row.reason,
                before_snapshot=before, after_snapshot={**after, "date": row.date.isoformat()})
        return api_success(after, request=request, status=200 if closure_id else 201)
