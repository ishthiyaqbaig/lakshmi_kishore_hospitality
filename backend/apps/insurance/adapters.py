from __future__ import annotations

from typing import Protocol

from apps.common.exceptions import NextCareApiError

from .models import InsurerMaster, PatientInsurancePolicy


class ExternalPayerAdapter(Protocol):
    """Documented payer/TPA API boundary; never fabricates insurer approvals or settlements."""

    adapter_key: str

    def exchange(self, **scope) -> dict: ...

    def verify_eligibility(
        self, *, insurer: InsurerMaster, policy: PatientInsurancePolicy
    ) -> dict: ...


class FailClosedExternalPayerAdapter:
    """Default adapter failing closed when no verified external payer/TPA gateway exists."""

    adapter_key = "fail_closed"

    def exchange(self, **scope):
        raise NextCareApiError(code="INSURANCE_PAYER_ADAPTER_UNAVAILABLE", status_code=424,
                               message="Payer adapter unavailable.")

    def verify_eligibility(
        self, *, insurer: InsurerMaster, policy: PatientInsurancePolicy
    ) -> dict:
        raise NextCareApiError(
            code="INSURANCE_PAYER_ADAPTER_UNAVAILABLE",
            message=(
                f"External insurer/TPA verification adapter '{insurer.external_adapter_key}' "
                "is not configured; never represent unverified eligibility as approved coverage."
            ),
            status_code=424,
        )


def get_external_payer_adapter(insurer: InsurerMaster) -> ExternalPayerAdapter:
    from django.conf import settings
    from django.utils import timezone

    # Never import a class or contact a URL supplied through the insurer master.
    registry = getattr(settings, "INSURANCE_PAYER_ADAPTERS", {})
    key = (str(insurer.hospital_id), str(insurer.pk), insurer.external_adapter_key)
    binding = registry.get(key) if isinstance(registry, dict) else None
    from datetime import date

    try:
        active = date.fromisoformat(binding["from"]) <= timezone.localdate() <= date.fromisoformat(binding["until"])
    except (KeyError, ValueError, TypeError):
        active = False
    if (active and insurer.is_active and insurer.external_adapter_key != "fail_closed"
            and isinstance(binding, dict) and binding.get("approved") is True
            and isinstance(binding.get("reference"), str) and binding["reference"].strip()
            and binding.get("adapter")):
        return binding["adapter"]
    return FailClosedExternalPayerAdapter()


def payer_response(insurer, policy, operation, identity, resource_id=None):
    """Require a deployment-bound adapter to authenticate the payer and echo the request scope."""
    from django.utils import timezone

    adapter = get_external_payer_adapter(insurer)
    if isinstance(adapter, FailClosedExternalPayerAdapter):
        adapter.exchange()
    scope = {"hospital_id": str(insurer.hospital_id), "insurer_id": str(insurer.pk),
             "policy_id": str(policy.pk), "operation": operation, "request_id": str(identity),
             "resource_id": str(resource_id or identity), "date": timezone.localdate().isoformat()}
    try:
        if policy.insurer_id != insurer.pk or policy.hospital_id != insurer.hospital_id:
            raise ValueError
        result = adapter.exchange(**scope, timeout=5)
        if (not isinstance(result, dict) or result.get("authenticated") is not True
                or any(result.get(k) != v for k, v in scope.items())
                or not isinstance(result.get("reference"), str)
                or not 0 < len(result["reference"].strip()) <= 120
                or result.get("outcome") not in (("eligible", "ineligible") if operation == "eligibility"
                                                  else ("received",))):
            raise ValueError
    except Exception as exc:
        raise NextCareApiError(code="INSURANCE_PAYER_EVIDENCE_INVALID", status_code=424,
                               message="Payer response unavailable or not matched to this request.") from exc
    return {"reference": result["reference"].strip(), "outcome": result["outcome"]}


def assert_document_file_available_for_external_attachment() -> None:
    """App registration alone cannot authenticate a file or verify its scan and ownership."""
    raise NextCareApiError(
        code="DOCUMENT_SERVICE_UNAVAILABLE",
        message="A verified, patient-scoped external document attachment contract is required.",
        status_code=424,
    )


def assert_finance_posting_available() -> None:
    """Fail closed while settlement-to-ledger posting and account mapping remain unwired."""
    raise NextCareApiError(
        code="FR_FIN_LEDGER_UNAVAILABLE",
        message=(
            "Automated settlement posting requires an integrated FR-FIN claim settlement "
            "consumer and approved account mapping; the general ledger module does not define it."
        ),
        status_code=424,
    )
