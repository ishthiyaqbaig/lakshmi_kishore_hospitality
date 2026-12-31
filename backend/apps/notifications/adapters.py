"""Configured delivery adapters. No transport is enabled by default."""
from __future__ import annotations

import json
import re
import uuid
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.validators import validate_email

from apps.common.exceptions import NextCareApiError


def unavailable(channel):
    return NextCareApiError(code="FR_COM_PROVIDER_UNAVAILABLE",
        message=f"Configure the approved {channel} provider before delivery.", status_code=424)


class FailClosedExternalChannelAdapter:
    adapter_key = "fail_closed"

    def send(self, *, channel, **kwargs):
        raise unavailable(channel)


class EmailAdapter:
    adapter_key = "django_smtp"

    def send(self, *, channel, destination, subject, body, correlation_id, **kwargs):
        try:
            validate_email(destination)
        except ValidationError as exc:
            raise NextCareApiError(code="INVALID_DESTINATION", message="Invalid email address.", status_code=400) from exc
        message = EmailMessage(subject=subject, body=body, to=[destination], from_email=settings.DEFAULT_FROM_EMAIL,
                               headers={"X-NextCare-Correlation": str(correlation_id)})
        if message.send(fail_silently=False) != 1:
            raise RuntimeError("Email submission was not accepted")
        return {"provider_message_id": str(correlation_id), "delivery_confirmed": False}


class ApprovedGatewayAdapter:
    """HTTPS gateway contract documented in docs/fr-com-operations.md."""
    def __init__(self, channel, config):
        self.channel, self.config = channel, config
        self.adapter_key = config["provider"]

    def send(self, *, channel, destination, subject, body, language, correlation_id, template_code="", **kwargs):
        if not re.fullmatch(r"\+[1-9]\d{7,14}", destination):
            raise NextCareApiError(code="INVALID_DESTINATION", message="Use an E.164 phone number.", status_code=400)
        approved = self.config.get("templates", {}).get(template_code)
        if not approved:
            raise unavailable(channel)
        payload = {"channel": channel, "destination": destination, "sender": self.config["sender"],
                   "template_id": approved, "subject": subject, "body": body, "language": language,
                   "correlation_id": str(correlation_id)}
        req = Request(self.config["url"], data=json.dumps(payload).encode(), method="POST",
                      headers={"Content-Type": "application/json", "Authorization": "Bearer " + self.config["token"],
                               "Idempotency-Key": str(correlation_id)})
        # Redirects are forbidden to avoid forwarding credentials to another host.
        from urllib.request import HTTPRedirectHandler, build_opener
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        from urllib.error import HTTPError
        try:
            with build_opener(NoRedirect).open(req, timeout=15) as response:
                result = json.loads(response.read(65536))
        except HTTPError as exc:
            if exc.code == 429:
                raise NextCareApiError(code="RATE_LIMITED", message="Provider rejected submission due to rate limits.", status_code=429) from exc
            raise
        reference = result.get("provider_message_id")
        if not isinstance(reference, str) or not reference.strip():
            raise RuntimeError("Gateway did not return a submission reference")
        return {"provider_message_id": reference[:120], "delivery_confirmed": result.get("delivery_confirmed") is True}


def channel_config(channel):
    return getattr(settings, "NEXTCARE_COM_GATEWAYS", {}).get(channel, {})


def get_external_channel_adapter(channel):
    cfg = channel_config(channel)
    if channel == "email" and cfg.get("enabled") and settings.EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend" and settings.DEFAULT_FROM_EMAIL and settings.EMAIL_HOST and (settings.EMAIL_USE_TLS or settings.EMAIL_USE_SSL) and not (settings.EMAIL_USE_TLS and settings.EMAIL_USE_SSL):
        return EmailAdapter()
    if channel in ("sms", "whatsapp") and cfg.get("enabled"):
        url = urlparse(cfg.get("url", ""))
        if (url.scheme == "https" and url.hostname and not url.username and not url.password
            and all(cfg.get(k) for k in ("provider", "token", "sender", "templates"))
            and cfg.get("approved") is True):
            return ApprovedGatewayAdapter(channel, cfg)
    return FailClosedExternalChannelAdapter()


def assert_external_channel_gateway_available(channel):
    if isinstance(get_external_channel_adapter(channel), FailClosedExternalChannelAdapter):
        raise unavailable(channel)


def hospital_channel_enabled(hospital_id, channel):
    from apps.administration.models import SystemConfiguration
    from django.utils import timezone
    from django.db.models import Q
    cfg = SystemConfiguration.objects.filter(config_key="FR_COM_CHANNELS_" + str(hospital_id),
        effective_from__lte=timezone.now()).filter(Q(effective_to__isnull=True) | Q(effective_to__gt=timezone.now())).first()
    return bool((cfg.config_value if cfg else {}).get(channel, True))
