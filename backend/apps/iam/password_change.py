from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.common.audit import record_audit_event
from apps.common.responses import api_success

from .models import User, UserSession


@method_decorator(csrf_protect, name="dispatch")
class PasswordChangeView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        class Input(serializers.Serializer):
            current_password = serializers.CharField(trim_whitespace=False, write_only=True)
            new_password = serializers.CharField(trim_whitespace=False, write_only=True)
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        with transaction.atomic():
            user = User.objects.select_for_update().get(id=request.user.id)
            if not user.check_password(data.validated_data["current_password"]):
                raise PermissionDenied("Current password is incorrect.")
            if user.mfa_enabled and getattr(request.auth, "auth_strength", "") != "mfa":
                raise PermissionDenied("A multifactor-authenticated session is required.")
            new = data.validated_data["new_password"]
            if user.check_password(new):
                raise ValidationError({"new_password": "Choose a different password."})
            try:
                validate_password(new, user)
            except DjangoValidationError as exc:
                raise ValidationError({"new_password": exc.messages}) from None
            user.set_password(new)
            user.password_changed_at = timezone.now()
            user.save(update_fields=["password", "password_changed_at", "updated_at"])
            UserSession.objects.filter(user=user, revoked_at__isnull=True).update(
                revoked_at=timezone.now(), revoked_reason="password_changed")
            record_audit_event(request=request, actor_user=user, action="auth.password_changed", module_code="FR-IAM",
                resource_type="User", resource_id=user.id)
        return api_success({"sign_in_required": True}, request=request)
