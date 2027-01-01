"""Provider commands use one durable identifier across retries and callback delivery."""
import uuid
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.billing.entries import authority, enforce_limit
from apps.billing.models import BillingReview
from apps.integration.models import IntegrationOutbox

from .models import AdvanceCashMovement

EVENT = "payments.advance.refund.requested.v1"


def identity(review):
    return uuid.uuid5(uuid.NAMESPACE_URL, f"{EVENT}:{review.pk}")


def command(review):
    return {"hospital_id": str(review.hospital_id), "invoice_id": str(review.invoice_id),
            "reference": review.reference, "receipt": review.details["receipt"],
            "amount": str(review.amount), "currency": review.invoice.currency,
            "idempotency_key": str(identity(review))}


def enqueue(review):
    if not review.details["receipt"].startswith("TENDER-"):
        return
    now = timezone.now()
    IntegrationOutbox.objects.get_or_create(event_id=identity(review), defaults={
        "aggregate_id": review.pk, "aggregate_type": "advance_refund", "event_type": EVENT,
        "payload": command(review), "occurred_at": now, "available_at": now,
        "correlation_id": identity(review),
    })


def adapter(hospital):
    config = settings.PAYMENT_REFUND_PROVIDERS.get(str(hospital), {})
    if (config.get("approved") is not True or not config.get("approval")
            or not config.get("adapter") or config.get("idempotent") is not True
            or not config.get("from", "") <= timezone.localdate().isoformat() <= config.get("until", "")):
        return None
    if config.get("execution_enabled") is not True:
        return None
    return import_string(config["adapter"])()


def validated(event):
    review = BillingReview.objects.select_for_update().get(pk=event.aggregate_id, decision="approved",
        kind="advance_refund", hospital_id=event.payload["hospital_id"], invoice__hospital_id=event.payload["hospital_id"])
    if (command(review) != event.payload or review.maker_id == review.reviewer_id
            or review.invoice.currency != event.payload["currency"]):
        raise ValidationError("Refund evidence changed.")
    for user, action in ((review.maker, "submit_advance_refund"), (review.reviewer, "review_advance_refund")):
        if action not in authority(review.invoice, user):
            raise ValidationError("Expired refund authority.")
        enforce_limit(review.invoice, user, action, review.amount)
    from django.conf import settings as config

    limit = config.BILLING_POLICY.get(str(review.hospital_id), {}).get("refund_limits", {}).get(review.invoice.currency)
    from decimal import Decimal
    if limit is None or (review.amount > Decimal(str(limit)) and "senior_refund" not in authority(review.invoice, review.reviewer)):
        raise ValidationError("Senior authority required.")
    original = AdvanceCashMovement.objects.get(pk=review.details["receipt"][7:],
        invoice__patient_id=review.invoice.patient_id, session__hospital_id=review.hospital_id,
        session__currency=review.invoice.currency, refund=None)
    if original.method == "cash" or not original.confirmation:
        raise ValidationError("Non-cash provider confirmation required.")
    return review, original


@transaction.atomic
def record_result(key, result, attempt=None):
    row = IntegrationOutbox.objects.select_for_update().get(event_id=key, event_type=EVENT)
    if not isinstance(result, dict) or any(result.get(k) != v for k,v in row.payload.items()):
        raise ValidationError("Provider response does not match the refund command.")
    if row.status == "published" or (attempt is not None and row.attempt_count != attempt):
        return
    if attempt is None and not row.attempt_count:
        raise ValidationError("Unsent refund cannot receive a callback.")
    state = result.get("status")
    if state == "completed" and result.get("confirmation"):
        row.status = "published"
        row.published_at = timezone.now()
        row.last_error_code = ""
    elif state in ("failed", "pending"):
        row.status = "dead" if state == "failed" or row.attempt_count >= 5 else "pending"
        row.last_error_code = "PROVIDER_" + state.upper()
        row.available_at = timezone.now() + timedelta(minutes=2 ** min(row.attempt_count, 6))
    else:
        raise ValidationError("Invalid refund confirmation.")
    row.save()


@shared_task(name="apps.payments.refund_dispatch.deliver", ignore_result=True)
def deliver():
    ids = IntegrationOutbox.objects.filter(event_type=EVENT, status__in=["pending","processing"],
        available_at__lte=timezone.now()).order_by("available_at").values_list("event_id", flat=True)
    for key in list(ids[:30]):
        with transaction.atomic():
            row = IntegrationOutbox.objects.select_for_update(skip_locked=True).filter(event_id=key,
                status__in=["pending","processing"], available_at__lte=timezone.now()).first()
            if not row:
                continue
            try:
                with transaction.atomic():
                    review, original = validated(row)
                    if hasattr(review, "advancecashmovement"):
                        row.status = "published"
                        row.published_at = timezone.now()
                        row.save()
                        continue
                    provider = adapter(review.hospital_id)
                    if not provider:
                        raise ValidationError("Provider disabled.")
            except Exception:
                row.status = "dead"
                row.last_error_code = "AUTHORITY_OR_PROVIDER_REVIEW"
                row.save()
                continue
            row.status = "processing"
            row.attempt_count += 1
            row.available_at = timezone.now() + timedelta(minutes=10)
            row.save()
        try:
            from apps.billing.provider import external_source

            source = external_source(review.invoice).get(original.reference, {})
            if (source.get("evidence") != original.confirmation or source.get("confirmed") is not True
                    or source.get("amount") != str(original.amount) or source.get("method") != original.method
                    or source.get("patient_id") != str(review.invoice.patient_id)):
                raise ValidationError("Original confirmation unavailable.")
            if source.get("currency") != review.invoice.currency:
                raise ValidationError("Original currency differs.")
            refunds = source.get("refunds", {})
            if not isinstance(refunds, dict):
                raise ValidationError("Invalid provider refund history.")
            if review.reference in refunds:
                previous = refunds[review.reference]
                if (not isinstance(previous, dict) or previous.get("amount") != str(review.amount)
                        or previous.get("currency") != review.invoice.currency
                        or previous.get("patient_id") != str(review.invoice.patient_id)
                        or previous.get("method") != original.method
                        or any(str(previous.get(k) or "") != str(getattr(review.invoice, k) or "")
                               for k in ("encounter_id", "admission_id"))):
                    raise ValidationError("Refund discrepancy.")
                if previous.get("completed") is True:
                    response = {**row.payload, "status": "completed", "confirmation": previous.get("evidence")}
                else:
                    response = {**row.payload, "status": "pending"}
            else:
                response = provider.refund(**row.payload, original_confirmation=original.confirmation,
                                           method=original.method)
            record_result(key, response, row.attempt_count)
        except Exception:
            record_result(key, {**row.payload, "status": "pending"}, row.attempt_count)


class Callback(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request, hospital_id):
        # Only the deployment adapter may authenticate and decode provider evidence.
        try:
            provider = adapter(hospital_id)
            if not provider:
                return Response(status=403)
            payload = provider.verify_callback(request.body, request.headers)
            if payload.get("hospital_id") != str(hospital_id):
                return Response(status=403)
            record_result(uuid.UUID(payload["idempotency_key"]), payload)
        except Exception:
            return Response(status=400)
        return Response(status=204)
