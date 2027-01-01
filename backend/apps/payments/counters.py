import uuid
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.views import APIView

from apps.administration.models import HospitalProfile
from apps.billing.access import request_hospital_id
from apps.billing.entries import authority, enforce_limit
from apps.common.audit import record_audit_event
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission
from apps.integration.models import IntegrationOutbox

from .models import (
    CounterSession,
    Payment,
    PaymentMethod,
    PaymentStatus,
    Refund,
    RefundStatus,
)

PAY = "payments.receipt.completed.v1"
REFUND = "payments.refund.completed.v1"


def active_counter(invoice, user):
    session = CounterSession.objects.select_for_update().filter(
        hospital_id=invoice.hospital_id, cashier=user, closed=None, currency=invoice.currency
    ).first()
    config = settings.BILLING_FINANCIAL_AUTHORITIES.get(str(invoice.hospital_id), {}).get(str(user.pk), {})
    if (not session or "counter" not in authority(invoice, user)
            or not isinstance(config.get("counters"), list) or session.counter not in config["counters"]
            or config.get("currency") != invoice.currency):
        raise PermissionDenied("Open an authorized counter for this hospital and currency first.")
    return session


def refund_authority(invoice, refund, user):
    actions = authority(invoice, user)
    if "review_refund" not in actions:
        raise PermissionDenied("An authorized refund reviewer is required.")
    limits = settings.BILLING_POLICY.get(str(invoice.hospital_id), {}).get("refund_limits", {})
    limit = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal(0)).run_validation(
        limits.get(invoice.currency))
    if refund.amount > limit and "senior_refund" not in actions:
        raise PermissionDenied("Senior refund approval required.")
    enforce_limit(invoice, user, "review_refund", refund.amount)


def payload(invoice, row):
    refund = isinstance(row, Refund)
    payment = row.payment if refund else row
    name = REFUND if refund else PAY
    key = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{name}:{row.pk}"))
    return {
        "event_type": name, "event_id": key, "idempotency_key": key, "schema_version": 1,
        "source_system": "FR-PAY", "hospital_id": str(invoice.hospital_id),
        "invoice_id": str(invoice.pk), "payment_id": str(payment.pk),
        "counter_id": str(row.counter_session_id), "receipt": payment.receipt_number,
        "kind": "refund" if refund else "payment", "currency": invoice.currency,
        "amount": str(row.amount), "method": payment.payment_method,
        "reference": row.refund_number if refund else payment.receipt_number,
        "original_event": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{PAY}:{payment.pk}")) if refund else None,
    }


REVERSAL = "payments.receipt.reversed.v1"


def reversal_payload(invoice, payment, actor_id):
    original = payload(invoice, payment)
    key = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{REVERSAL}:{payment.pk}"))
    return {
        **original, "event_type": REVERSAL, "event_id": key, "idempotency_key": key,
        "kind": "payment_reversal", "original_event": original["event_id"], "reversed_by": str(actor_id),
    }


def emit(invoice, row, *, reversed_by=None):
    data = reversal_payload(invoice, row, reversed_by) if reversed_by else payload(invoice, row)
    now = timezone.now()
    IntegrationOutbox.objects.create(
        event_id=data["event_id"], correlation_id=data["event_id"], schema_version=1,
        event_type=data["event_type"], aggregate_type=data["kind"], aggregate_id=row.pk,
        occurred_at=now, available_at=now, payload=data,
    )


def summary(row):
    totals = {method: Decimal("0.00") for method in PaymentMethod.values}
    totals["cash"] += row.opening
    for amount, refund, method in row.advancecashmovement_set.values_list("amount", "refund_id", "method"):
        totals[method] += -amount if refund else amount
    for method, amount in Payment.objects.filter(
        counter_session=row, status__in=(PaymentStatus.COMPLETED, PaymentStatus.REFUNDED)
    ).values_list("payment_method", "amount"):
        totals[method] += amount
    for method, amount in Refund.objects.filter(counter_session=row, status=RefundStatus.COMPLETED).values_list("refund_method", "amount"):
        totals[method] -= amount
    return {"id": str(row.pk), "counter": row.counter, "currency": row.currency,
            "opening": str(row.opening), "expected": {k: str(v) for k, v in totals.items()},
            "variance": {k: str(Decimal(row.actual[k]) - v) for k, v in totals.items() if k in row.actual},
            "actual": row.actual, "reason": row.reason, "opened": row.opened}


class Counters(APIView):
    permission_classes = [PortalPermission]
    permission_map = {"GET": [("FR-PAY", "payment", PermissionAction.VIEW)],
                      "POST": [("FR-PAY", "payment", PermissionAction.CREATE)]}
    allowed_workspaces = ("billing",)
    allowed_role_codes = ("R-10",)
    audit_module_code = "FR-PAY"
    audit_resource_type = "CounterSession"

    def get(self, request):
        hospital = request_hospital_id(request)
        rows = CounterSession.objects.filter(hospital_id=hospital)
        own = rows.filter(cashier=request.user, closed=None).first()
        pending = rows.filter(closed__isnull=False, reviewer=None).exclude(reason="").exclude(cashier=request.user)
        return api_success({"current": summary(own) if own else None,
                            "pending": [summary(r) for r in pending.order_by("closed")
                                        if "review_counter" in authority(r, request.user)]}, request=request)

    @transaction.atomic
    def post(self, request):
        hospital = request_hospital_id(request)
        HospitalProfile.objects.select_for_update().get(pk=hospital)
        data = request.data
        action = serializers.ChoiceField(choices=["open", "close", "review"]).run_validation(data.get("action"))
        money = serializers.DecimalField(max_digits=16, decimal_places=2, min_value=Decimal(0))
        note = serializers.CharField(max_length=300)
        rows = CounterSession.objects.select_for_update().filter(hospital_id=hospital, closed=None)
        if action == "open":
            counter = serializers.CharField(max_length=64).run_validation(data.get("counter")).upper()
            config = settings.BILLING_FINANCIAL_AUTHORITIES.get(str(hospital), {}).get(str(request.user.pk), {})
            row = CounterSession(hospital_id=hospital, cashier=request.user, counter=counter,
                                 opening=money.run_validation(data.get("opening")), currency=config.get("currency"))
            if ("counter" not in authority(row, request.user) or not isinstance(config.get("counters"), list)
                    or counter not in config["counters"]
                    or not row.currency or len(row.currency) != 3):
                raise PermissionDenied("Counter assignment required.")
            if rows.filter(cashier=request.user).exists() or rows.filter(counter=counter).exists():
                raise ValidationError("Counter or cashier already active.")
        else:
            key = serializers.UUIDField().run_validation(data.get("id"))
            if action == "close":
                row = get_object_or_404(rows, pk=key, cashier=request.user)
                signed = serializers.DecimalField(max_digits=16, decimal_places=2)
                row.actual = {k: str((money if k == "cash" else signed).run_validation(data.get(k)))
                              for k in PaymentMethod.values}
                if any(Decimal(v) for v in summary(row)["variance"].values()):
                    row.reason = note.run_validation(data.get("reason"))
                row.closed = timezone.now()
            else:
                row = get_object_or_404(CounterSession.objects.select_for_update().exclude(reason=""),
                                        hospital_id=hospital, pk=key, closed__isnull=False, reviewer=None)
                if row.cashier_id == request.user.pk or "review_counter" not in authority(row, request.user):
                    raise PermissionDenied("Independent counter review required.")
                expected = summary(row)["expected"]
                if any(k not in row.actual and Decimal(v) for k, v in expected.items()):
                    raise ValidationError("Resolve missing tender counts before reviewing this counter.")
                row.reviewer = request.user
                row.reviewed = timezone.now()
                row.review_note = note.run_validation(data.get("reason"))
        row.save()
        record_audit_event(request=request, actor_user=request.user, module_code="FR-PAY",
                           action="payments.counter." + action, resource_type="CounterSession",
                           resource_id=row.pk, after_snapshot={"counter": row.counter, "actual": row.actual,
                                                              "reason": row.review_note or row.reason})
        return api_success(summary(row), request=request)
