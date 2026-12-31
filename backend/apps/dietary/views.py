import uuid

from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.utils.dateparse import parse_date
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.views import APIView

from apps.administration.services import allocate_sequence_number
from apps.common.queries import paginate_queryset, parse_bool_param
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission

from .models import (
    DietCategory,
    DietOrder,
    FoodQualityInspection,
    FoodWastageRecord,
    KitchenBatch,
    MealAllocation,
    MealSchedule,
    MenuItem,
    PatientDietaryProfile,
)
from .serializers import (
    DietCategorySerializer,
    DietOrderDiscontinueSerializer,
    DietOrderSerializer,
    FoodQualityInspectionSerializer,
    FoodWastageRecordSerializer,
    KitchenBatchSerializer,
    KitchenBatchTransitionSerializer,
    MealAllocationCreateSerializer,
    MealAllocationSerializer,
    MealDeliveryConfirmSerializer,
    MealScheduleSerializer,
    MenuItemSerializer,
    PatientDietaryProfileSerializer,
)
from .services import (
    allocate_meal_for_patient,
    build_dietary_dashboard_summary,
    confirm_meal_delivery,
    create_diet_order,
    discontinue_diet_order,
    dispatch_meal_allocation,
    export_dietary_report_csv,
    full_clean_drf,
    record_quality_inspection,
    transition_kitchen_batch,
)

DIE_WORKSPACES = ["facilities", "nursing", "doctor", "administration"]


def _get_or_404(model_or_qs, pk, label: str = "Record"):
    qs = model_or_qs if hasattr(model_or_qs, "filter") else model_or_qs.objects
    obj = qs.filter(pk=pk).first()
    if obj is None:
        raise NotFound(f"{label} not found.")
    return obj


class DietaryOverviewView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = DIE_WORKSPACES
    audit_module_code = "FR-DIE"
    audit_resource_type = "DietaryDashboard"
    permission_map = {"GET": [("FR-DIE", "diet_order", PermissionAction.VIEW)]}

    @extend_schema(
        parameters=[OpenApiParameter("service_date", OpenApiTypes.DATE)],
        responses={200: OpenApiTypes.OBJECT},
        tags=["Dietary (FR-DIE)"],
    )
    def get(self, request):
        date_str = request.query_params.get("service_date")
        target = parse_date(date_str) if date_str else None
        return api_success(build_dietary_dashboard_summary(target), request=request)


class DietCategoryListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = DIE_WORKSPACES
    audit_module_code = "FR-DIE"
    audit_resource_type = "DietCategory"
    permission_map = {
        "GET": [("FR-DIE", "master_data", PermissionAction.VIEW)],
        "POST": [("FR-DIE", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: DietCategorySerializer(many=True)}, tags=["Dietary (FR-DIE)"])
    def get(self, request):
        qs = DietCategory.objects.all()
        active = parse_bool_param(request, "is_active")
        if active is not None:
            qs = qs.filter(is_active=active)
        return paginate_queryset(qs, request=request, serializer_class=DietCategorySerializer)

    @extend_schema(
        request=DietCategorySerializer,
        responses={201: DietCategorySerializer},
        tags=["Dietary (FR-DIE)"],
    )
    def post(self, request):
        ser = DietCategorySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        instance = DietCategory(
            **ser.validated_data,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        full_clean_drf(instance)
        instance.save()
        return api_success(
            DietCategorySerializer(instance).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class PatientDietaryProfileListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = DIE_WORKSPACES
    audit_module_code = "FR-DIE"
    audit_resource_type = "PatientDietaryProfile"
    permission_map = {
        "GET": [("FR-DIE", "dietary_profile", PermissionAction.VIEW)],
        "POST": [("FR-DIE", "dietary_profile", PermissionAction.CREATE)],
    }

    @extend_schema(
        parameters=[OpenApiParameter("patient_id", OpenApiTypes.UUID)],
        responses={200: PatientDietaryProfileSerializer(many=True)},
        tags=["Dietary (FR-DIE)"],
    )
    def get(self, request):
        qs = PatientDietaryProfile.objects.select_related(
            "patient", "preferred_diet_category", "attending_doctor"
        ).all()
        pid = request.query_params.get("patient_id")
        if pid:
            qs = qs.filter(patient_id=pid)
        return paginate_queryset(
            qs, request=request, serializer_class=PatientDietaryProfileSerializer
        )

    @extend_schema(
        request=PatientDietaryProfileSerializer,
        responses={201: PatientDietaryProfileSerializer},
        tags=["Dietary (FR-DIE)"],
    )
    def post(self, request):
        ser = PatientDietaryProfileSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        patient = ser.validated_data["patient"]
        defaults = {k: v for k, v in ser.validated_data.items() if k != "patient"}
        defaults["updated_by_id"] = request.user.id
        profile, created = PatientDietaryProfile.objects.update_or_create(
            patient=patient,
            defaults=defaults,
        )
        if created:
            profile.created_by_id = request.user.id
            profile.save(update_fields=["created_by_id"])
        return api_success(
            PatientDietaryProfileSerializer(profile).data,
            request=request,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class DietOrderListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = DIE_WORKSPACES
    audit_module_code = "FR-DIE"
    audit_resource_type = "DietOrder"
    permission_map = {
        "GET": [("FR-DIE", "diet_order", PermissionAction.VIEW)],
        "POST": [("FR-DIE", "diet_order", PermissionAction.CREATE)],
    }

    @extend_schema(
        parameters=[
            OpenApiParameter("status", OpenApiTypes.STR),
            OpenApiParameter("ward", OpenApiTypes.STR),
            OpenApiParameter("search", OpenApiTypes.STR),
        ],
        responses={200: DietOrderSerializer(many=True)},
        tags=["Dietary (FR-DIE)"],
    )
    def get(self, request):
        qs = (
            DietOrder.objects.select_related("patient", "diet_category", "ordering_doctor")
            .prefetch_related("history")
            .all()
        )
        st = request.query_params.get("status")
        if st:
            qs = qs.filter(status=st)
        ward = request.query_params.get("ward")
        if ward:
            qs = qs.filter(ward_label__icontains=ward)
        q = request.query_params.get("search")
        if q:
            qs = qs.filter(
                Q(order_number__icontains=q)
                | Q(patient__uhid__icontains=q)
                | Q(patient__first_name__icontains=q)
                | Q(patient__last_name__icontains=q)
            )
        return paginate_queryset(qs, request=request, serializer_class=DietOrderSerializer)

    @extend_schema(
        request=DietOrderSerializer,
        responses={201: DietOrderSerializer},
        tags=["Dietary (FR-DIE)"],
    )
    def post(self, request):
        ser = DietOrderSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        order = create_diet_order(
            validated_data=ser.validated_data,
            actor_user=request.user,
            request=request,
        )
        return api_success(
            DietOrderSerializer(order).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class DietOrderDiscontinueView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = DIE_WORKSPACES
    audit_module_code = "FR-DIE"
    audit_resource_type = "DietOrder"
    permission_map = {"POST": [("FR-DIE", "diet_order", PermissionAction.UPDATE)]}

    @extend_schema(
        request=DietOrderDiscontinueSerializer,
        responses={200: DietOrderSerializer},
        tags=["Dietary (FR-DIE)"],
    )
    def post(self, request, order_id):
        order = _get_or_404(DietOrder, order_id, "DietOrder")
        ser = DietOrderDiscontinueSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        updated = discontinue_diet_order(
            order=order,
            **ser.validated_data,
            actor_user=request.user,
            request=request,
        )
        return api_success(DietOrderSerializer(updated).data, request=request)


class MealScheduleListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = DIE_WORKSPACES
    audit_module_code = "FR-DIE"
    audit_resource_type = "MealSchedule"
    permission_map = {
        "GET": [("FR-DIE", "meal_schedule", PermissionAction.VIEW)],
        "POST": [("FR-DIE", "meal_schedule", PermissionAction.CREATE)],
    }

    @extend_schema(responses={200: MealScheduleSerializer(many=True)}, tags=["Dietary (FR-DIE)"])
    def get(self, request):
        qs = MealSchedule.objects.all()
        return paginate_queryset(qs, request=request, serializer_class=MealScheduleSerializer)

    @extend_schema(
        request=MealScheduleSerializer,
        responses={201: MealScheduleSerializer},
        tags=["Dietary (FR-DIE)"],
    )
    def post(self, request):
        ser = MealScheduleSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        code, _, _ = allocate_sequence_number("DIE_SCH", default_prefix="DIES", default_padding=6)
        sched = MealSchedule(
            **ser.validated_data,
            schedule_code=code,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        full_clean_drf(sched)
        sched.save()
        return api_success(
            MealScheduleSerializer(sched).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class MenuItemListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = DIE_WORKSPACES
    audit_module_code = "FR-DIE"
    audit_resource_type = "MenuItem"
    permission_map = {
        "GET": [("FR-DIE", "menu", PermissionAction.VIEW)],
        "POST": [("FR-DIE", "menu", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: MenuItemSerializer(many=True)}, tags=["Dietary (FR-DIE)"])
    def get(self, request):
        qs = MenuItem.objects.prefetch_related("diet_categories").all()
        return paginate_queryset(qs, request=request, serializer_class=MenuItemSerializer)

    @extend_schema(
        request=MenuItemSerializer,
        responses={201: MenuItemSerializer},
        tags=["Dietary (FR-DIE)"],
    )
    def post(self, request):
        ser = MenuItemSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        categories = ser.validated_data.pop("diet_categories", [])
        item = MenuItem(
            **ser.validated_data,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        full_clean_drf(item)
        item.save()
        if categories:
            item.diet_categories.set(categories)
        return api_success(
            MenuItemSerializer(item).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class KitchenBatchListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = DIE_WORKSPACES
    audit_module_code = "FR-DIE"
    audit_resource_type = "KitchenBatch"
    permission_map = {
        "GET": [("FR-DIE", "kitchen", PermissionAction.VIEW)],
        "POST": [("FR-DIE", "kitchen", PermissionAction.CREATE)],
    }

    @extend_schema(responses={200: KitchenBatchSerializer(many=True)}, tags=["Dietary (FR-DIE)"])
    def get(self, request):
        qs = KitchenBatch.objects.select_related(
            "meal_schedule", "menu_item", "diet_category", "assigned_staff"
        ).all()
        return paginate_queryset(qs, request=request, serializer_class=KitchenBatchSerializer)

    @extend_schema(
        request=KitchenBatchSerializer,
        responses={201: KitchenBatchSerializer},
        tags=["Dietary (FR-DIE)"],
    )
    def post(self, request):
        ser = KitchenBatchSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        batch_num, _, _ = allocate_sequence_number(
            "DIE_BAT", default_prefix="DIEB", default_padding=6
        )
        batch = KitchenBatch(
            **ser.validated_data,
            batch_number=batch_num,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        full_clean_drf(batch)
        batch.save()
        return api_success(
            KitchenBatchSerializer(batch).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class KitchenBatchTransitionView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = DIE_WORKSPACES
    audit_module_code = "FR-DIE"
    audit_resource_type = "KitchenBatch"
    permission_map = {"POST": [("FR-DIE", "kitchen", PermissionAction.UPDATE)]}

    @extend_schema(
        request=KitchenBatchTransitionSerializer,
        responses={200: KitchenBatchSerializer},
        tags=["Dietary (FR-DIE)"],
    )
    def post(self, request, batch_id):
        batch = _get_or_404(KitchenBatch, batch_id, "KitchenBatch")
        ser = KitchenBatchTransitionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        updated = transition_kitchen_batch(
            batch=batch,
            **ser.validated_data,
            actor_user=request.user,
            request=request,
        )
        return api_success(KitchenBatchSerializer(updated).data, request=request)


class FoodQualityInspectionListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = DIE_WORKSPACES
    audit_module_code = "FR-DIE"
    audit_resource_type = "FoodQualityInspection"
    permission_map = {
        "GET": [("FR-DIE", "quality", PermissionAction.VIEW)],
        "POST": [("FR-DIE", "quality", PermissionAction.CREATE)],
    }

    @extend_schema(
        responses={200: FoodQualityInspectionSerializer(many=True)},
        tags=["Dietary (FR-DIE)"],
    )
    def get(self, request):
        qs = FoodQualityInspection.objects.select_related("batch").all()
        return paginate_queryset(
            qs, request=request, serializer_class=FoodQualityInspectionSerializer
        )

    @extend_schema(
        request=FoodQualityInspectionSerializer,
        responses={201: FoodQualityInspectionSerializer},
        tags=["Dietary (FR-DIE)"],
    )
    def post(self, request):
        ser = FoodQualityInspectionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        insp = record_quality_inspection(
            validated_data=ser.validated_data,
            actor_user=request.user,
            request=request,
        )
        return api_success(
            FoodQualityInspectionSerializer(insp).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class MealAllocationListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = DIE_WORKSPACES
    audit_module_code = "FR-DIE"
    audit_resource_type = "MealAllocation"
    permission_map = {
        "GET": [("FR-DIE", "delivery", PermissionAction.VIEW)],
        "POST": [("FR-DIE", "delivery", PermissionAction.CREATE)],
    }

    @extend_schema(
        parameters=[
            OpenApiParameter("service_date", OpenApiTypes.DATE),
            OpenApiParameter("ward", OpenApiTypes.STR),
            OpenApiParameter("status", OpenApiTypes.STR),
        ],
        responses={200: MealAllocationSerializer(many=True)},
        tags=["Dietary (FR-DIE)"],
    )
    def get(self, request):
        qs = MealAllocation.objects.select_related(
            "patient", "diet_order__diet_category", "menu_item", "batch"
        ).all()
        sd = request.query_params.get("service_date")
        if sd:
            qs = qs.filter(service_date=sd)
        ward = request.query_params.get("ward")
        if ward:
            qs = qs.filter(ward_label__icontains=ward)
        st = request.query_params.get("status")
        if st:
            qs = qs.filter(status=st)
        return paginate_queryset(qs, request=request, serializer_class=MealAllocationSerializer)

    @extend_schema(
        request=MealAllocationCreateSerializer,
        responses={201: MealAllocationSerializer},
        tags=["Dietary (FR-DIE)"],
    )
    def post(self, request):
        ser = MealAllocationCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        alloc = allocate_meal_for_patient(
            **ser.validated_data,
            actor_user=request.user,
            request=request,
        )
        return api_success(
            MealAllocationSerializer(alloc).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class MealDispatchView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = DIE_WORKSPACES
    audit_module_code = "FR-DIE"
    audit_resource_type = "MealAllocation"
    permission_map = {"POST": [("FR-DIE", "delivery", PermissionAction.UPDATE)]}

    @extend_schema(
        operation_id="die_meal_dispatch",
        request=None,
        responses={200: MealAllocationSerializer},
        tags=["Dietary (FR-DIE)"],
    )
    def post(self, request, allocation_id):
        alloc = _get_or_404(MealAllocation, allocation_id, "MealAllocation")
        updated = dispatch_meal_allocation(
            allocation=alloc, actor_user=request.user, request=request
        )
        return api_success(MealAllocationSerializer(updated).data, request=request)


class MealDeliveryConfirmView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = DIE_WORKSPACES
    audit_module_code = "FR-DIE"
    audit_resource_type = "MealAllocation"
    permission_map = {"POST": [("FR-DIE", "delivery", PermissionAction.UPDATE)]}

    @extend_schema(
        request=MealDeliveryConfirmSerializer,
        responses={200: MealAllocationSerializer},
        tags=["Dietary (FR-DIE)"],
    )
    def post(self, request, allocation_id):
        alloc = _get_or_404(MealAllocation, allocation_id, "MealAllocation")
        ser = MealDeliveryConfirmSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        updated = confirm_meal_delivery(
            allocation=alloc,
            **ser.validated_data,
            actor_user=request.user,
            request=request,
        )
        return api_success(MealAllocationSerializer(updated).data, request=request)


class FoodWastageListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = DIE_WORKSPACES
    audit_module_code = "FR-DIE"
    audit_resource_type = "FoodWastageRecord"
    permission_map = {
        "GET": [("FR-DIE", "wastage", PermissionAction.VIEW)],
        "POST": [("FR-DIE", "wastage", PermissionAction.CREATE)],
    }

    @extend_schema(
        responses={200: FoodWastageRecordSerializer(many=True)},
        tags=["Dietary (FR-DIE)"],
    )
    def get(self, request):
        qs = FoodWastageRecord.objects.select_related("menu_item", "batch").all()
        return paginate_queryset(
            qs, request=request, serializer_class=FoodWastageRecordSerializer
        )

    @extend_schema(
        request=FoodWastageRecordSerializer,
        responses={201: FoodWastageRecordSerializer},
        tags=["Dietary (FR-DIE)"],
    )
    def post(self, request):
        ser = FoodWastageRecordSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        w_num, _, _ = allocate_sequence_number("DIE_WST", default_prefix="DIEW", default_padding=6)
        with transaction.atomic():
            rec = FoodWastageRecord(
                **ser.validated_data,
                wastage_number=w_num,
                recorded_by_id=request.user.id,
                created_by_id=request.user.id,
                updated_by_id=request.user.id,
            )
            full_clean_drf(rec)
            rec.save()
            inv_store_id = request.data.get("inventory_store_id")
            inv_item_code = (request.data.get("inventory_item_code") or "").strip()
            if inv_store_id and inv_item_code and not rec.inventory_adjustment_reference:
                from apps.administration.models import HospitalProfile
                from apps.inventory.contracts import consume_stock_for_department
                from apps.inventory.models import Store

                store = Store.objects.filter(id=inv_store_id, is_active=True).first()
                hospital_id = store.hospital_id if store and store.hospital_id else HospitalProfile.objects.filter(is_active=True).values_list("id", flat=True).first()
                if hospital_id:
                    inv_res = consume_stock_for_department(
                        hospital_id=hospital_id,
                        store_id=store.id if store else inv_store_id,
                        item_code=inv_item_code,
                        quantity=rec.quantity_wasted,
                        source_module="FR-DIE",
                        reference_type="FoodWastageRecord",
                        reference_id=rec.id,
                        reference_number=rec.wastage_number,
                        reason=f"Dietary wastage ({rec.reason})",
                        actor_user_id=request.user.id,
                        correlation_id=getattr(request, "request_id", None) or uuid.uuid4(),
                    )
                    rec.inventory_adjustment_reference = inv_res["movement_numbers"][0]
                    rec.save(update_fields=["inventory_adjustment_reference", "updated_at"])
        return api_success(
            FoodWastageRecordSerializer(rec).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class DietaryReportExportView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = DIE_WORKSPACES
    audit_module_code = "FR-DIE"
    audit_resource_type = "MealAllocation"
    permission_map = {"GET": [("FR-DIE", "report", PermissionAction.VIEW)]}

    @extend_schema(
        parameters=[OpenApiParameter("service_date", OpenApiTypes.DATE)],
        responses={200: OpenApiTypes.STR},
        tags=["Dietary (FR-DIE)"],
    )
    def get(self, request):
        ds = request.query_params.get("service_date")
        target = parse_date(ds) if ds else None
        resp = HttpResponse(export_dietary_report_csv(target), content_type="text/csv")
        resp["Content-Disposition"] = 'attachment; filename="lksh-dietary-meals.csv"'
        return resp
