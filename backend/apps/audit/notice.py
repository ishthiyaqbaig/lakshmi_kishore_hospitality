from django.db.models import Q
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.administration.models import SystemConfiguration
from apps.common.responses import api_success


class OperationalNoticeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        now = timezone.now()
        row = SystemConfiguration.objects.filter(config_key="system.operational_notice",
            is_active=True, effective_from__lte=now).filter(Q(effective_to__isnull=True) | Q(effective_to__gt=now)).first()
        value = row.config_value if row and isinstance(row.config_value, str) else ""
        return api_success({"notice": value[:500]}, request=request)
