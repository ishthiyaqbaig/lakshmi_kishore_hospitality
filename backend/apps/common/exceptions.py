from rest_framework import status
from rest_framework.exceptions import (
    AuthenticationFailed,
    NotAuthenticated,
    NotFound,
    PermissionDenied,
    ValidationError,
)
from rest_framework.response import Response
from rest_framework.views import exception_handler


def api_error(
    *,
    code: str,
    message: str,
    status_code: int,
    request=None,
    details=None,
    field_errors=None,
    retryable: bool = False,
    headers: dict[str, str] | None = None,
):
    """Build standard NextCare JSON error response envelope (File 02 §3.3)."""
    request_id = getattr(request, "request_id", None) if request is not None else None
    response = Response(
        {
            "error": {
                "code": code,
                "message": message,
                "details": details,
                "request_id": request_id,
                "retryable": retryable,
                "field_errors": field_errors,
            }
        },
        status=status_code,
    )
    if headers:
        for header_name, header_value in headers.items():
            response[header_name] = header_value
    return response


class NextCareApiError(Exception):
    """Explicit domain or protocol API error carrying standardized NextCare fields."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        status_code: int,
        details=None,
        field_errors=None,
        retryable: bool = False,
        headers: dict[str, str] | None = None,
    ):
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details
        self.field_errors = field_errors
        self.retryable = retryable
        self.headers = headers or {}
        super().__init__(message)


def nextcare_exception_handler(exc, context):
    """Return standardized NextCare error envelope without leaking internals."""
    request = context.get("request")
    if isinstance(exc, NextCareApiError):
        return api_error(
            code=exc.code,
            message=exc.message,
            status_code=exc.status_code,
            request=request,
            details=exc.details,
            field_errors=exc.field_errors,
            retryable=exc.retryable,
            headers=exc.headers,
        )

    response = exception_handler(exc, context)

    if response is None:
        from apps.audit.operational_errors import record_operational_error
        record_operational_error(exception=exc, request=request)
        return api_error(
            code="INTERNAL_SERVER_ERROR",
            message="An unexpected server error occurred.",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            request=request,
            retryable=False,
        )

    code = "REQUEST_ERROR"
    message = "Request could not be processed."
    field_errors = None
    details = None

    if isinstance(exc, (NotAuthenticated, AuthenticationFailed)):
        code = "AUTHENTICATION_REQUIRED"
        message = "Authentication credentials were invalid or missing."
    elif isinstance(exc, PermissionDenied):
        code = "AUTH_PERMISSION_DENIED"
        message = str(exc.detail) if getattr(exc, "detail", None) else "Access denied."
    elif isinstance(exc, NotFound):
        code = "NOT_FOUND"
        message = "Requested resource was not found."
    elif isinstance(exc, ValidationError):
        code = "VALIDATION_ERROR"
        message = "Validation failed for one or more fields."
        if isinstance(response.data, dict):
            field_errors = response.data
        else:
            details = response.data
    elif isinstance(response.data, dict) and "detail" in response.data:
        message = str(response.data["detail"])

    return api_error(
        code=code,
        message=message,
        status_code=response.status_code,
        request=request,
        details=details,
        field_errors=field_errors,
        retryable=response.status_code >= 500,
    )
