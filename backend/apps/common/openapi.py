from drf_spectacular.utils import inline_serializer
from rest_framework import serializers


def api_success_schema(name: str, data: serializers.Field | serializers.BaseSerializer):
    """Schema for the standard NextCare success envelope."""
    return inline_serializer(
        name=name,
        fields={
            "data": data,
            "meta": inline_serializer(
                name=f"{name}Meta",
                fields={
                    "request_id": serializers.UUIDField(allow_null=True),
                    "timestamp": serializers.DateTimeField(),
                    "pagination": serializers.JSONField(allow_null=True),
                },
            ),
            "links": serializers.JSONField(allow_null=True),
        },
    )


def api_error_schema():
    """Schema for the standard NextCare API error envelope."""
    return inline_serializer(
        name="NextCareApiErrorEnvelope",
        fields={
            "error": inline_serializer(
                name="NextCareApiError",
                fields={
                    "code": serializers.CharField(),
                    "message": serializers.CharField(),
                    "details": serializers.JSONField(allow_null=True),
                    "request_id": serializers.UUIDField(allow_null=True),
                    "retryable": serializers.BooleanField(),
                    "field_errors": serializers.JSONField(allow_null=True),
                },
            )
        },
    )
