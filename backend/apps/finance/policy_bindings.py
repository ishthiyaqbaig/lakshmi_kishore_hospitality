"""Resolve approved instructions only, without deriving account codes from labels."""
from datetime import date
from decimal import Decimal, InvalidOperation
from uuid import UUID

from .configuration import binding as released_values
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.iam.models import User

from .models import FinanceAccount, FinancePolicyProposal, FinanceVoucher


def release(hospital, kind, day, **criteria):
    from .governance import state

    matches = [
        row for row in FinancePolicyProposal.objects.filter(
            hospital_id=hospital, kind=kind, effective_from__lte=day
        ).prefetch_related("events")
        if all(row.terms.get(k)==v for k,v in criteria.items())
        and (not row.effective_until or day<=row.effective_until) and state(row)=="ACTIVE"
    ]
    return matches[0] if len(matches)==1 else None


def valid_accounts(hospital, terms):
    accounts = FinanceAccount.objects.filter(
        hospital_id=hospital, is_active=True, is_postable=True,
        code__in=[terms["debit_code"],terms["credit_code"]])
    return (len(terms["source_system"])<=40 and len(terms["component"])<=80
            and accounts.count()==2)


def adjustment_route(hospital, submitted, decision_at):
    """Optional routing narrows, never extends, separately approved IAM and limits."""
    routes = released_values(hospital, "routing")
    if not routes:
        return None
    try:
        route = routes["financial_adjustment"]
        steps = route["steps"]
        if (not submitted or not decision_at or decision_at < submitted or not steps
                or not isinstance(steps, list) or not isinstance(route["reference"], str)
                or not route["reference"].strip()):
            raise ValueError
        previous = -1
        selected = None
        for step in steps:
            delay = step["after_seconds"]
            if (type(delay) is not int or delay <= previous or (previous == -1 and delay != 0)
                    or not isinstance(step["principals"], list) or not step["principals"]):
                raise ValueError
            for principal in step["principals"]:
                if str(UUID(principal)) != principal:
                    raise ValueError
            if (decision_at - submitted).total_seconds() >= delay:
                selected = step
            previous = delay
        return {**selected, "reference": route["reference"]}
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise PermissionDenied("Missing or invalid adjustment escalation route.") from exc


def approval_limit(hospital, actor, stage, amount, day, *, submitted=None, decision_at=None, maker=None):
    """IAM permissions are checked by the view. Require an independently released mandate too."""
    from .governance import state

    today = timezone.localdate()
    route = adjustment_route(hospital, submitted, decision_at or timezone.now()) if stage == "financial_adjustment" else None
    grants = released_values(hospital, "limits")
    candidates = FinancePolicyProposal.objects.filter(
        hospital_id=hospital,kind="approval",terms__stage=stage,effective_from__lte=day,
    ).prefetch_related("events")
    matches = []
    for policy in candidates:
        if state(policy)!="ACTIVE" or (policy.effective_until and day>policy.effective_until):
            continue
        try:
            hospital_grants = grants
            policy_key = str(policy.pk)
            grant = hospital_grants[str(actor)][policy_key]
            maximum = _current_limit(grant, policy, today)
            delegated_by = None
            if "delegated_by" in grant:
                principal = grant["delegated_by"]
                if (
                    not isinstance(principal, str)
                    or principal == str(actor)
                    or policy.terms.get("delegation") != str(actor)
                    or not User.objects.filter(
                        pk=UUID(principal), is_active=True, account_state="active"
                    ).exists()
                ):
                    continue
                parent = hospital_grants[principal][policy_key]
                if "delegated_by" in parent:
                    continue
                maximum = min(maximum, _current_limit(parent, policy, today))
                delegated_by = principal
            principal_id = delegated_by or str(actor)
            if principal_id == str(maker):
                continue
            if route and (principal_id not in route["principals"] or
                          route["reference"] != policy.terms["escalation"]):
                continue
            matches.append((maximum, policy, delegated_by))
        except (InvalidOperation,KeyError,ValueError,TypeError):
            continue
    if len(matches)!=1 or amount>matches[0][0]:
        raise PermissionDenied("An unambiguous released authority covering the amount is required.")
    _, policy, delegated_by = matches[0]
    policy._finance_approval_binding = {
        "route": {"reference": route["reference"], "after_seconds": route["after_seconds"]} if route else None,
        "approver_id": str(actor),
        "delegated_by_id": delegated_by,
    }
    return policy


def approval_evidence(policy):
    """Return audit-safe identity evidence for an approved policy binding."""
    if policy is None:
        return {}
    evidence = {
        "approval_policy_id": str(policy.pk),
        "approval_policy_version": policy.version,
    }
    binding = getattr(policy, "_finance_approval_binding", {})
    if binding.get("route"):
        evidence["approval_route"] = binding["route"]
    if binding.get("approver_id"):
        evidence["approval_authority_user_id"] = binding["approver_id"]
    if binding.get("delegated_by_id"):
        evidence["approval_delegated_by_user_id"] = binding["delegated_by_id"]
    return evidence


def _current_limit(grant, policy, today):
    if (
        grant["approved"] is not True
        or grant["terms"] != policy.terms
        or not date.fromisoformat(grant["from"]) <= today <= date.fromisoformat(grant["until"])
        or not isinstance(grant["maximum"], str)
    ):
        raise ValueError("Invalid approval binding.")
    maximum = Decimal(grant["maximum"])
    if not maximum.is_finite() or maximum < 0:
        raise ValueError("Invalid approval limit.")
    return maximum


def enforce_released_stage(hospital, actor, stage, amount, day):
    """Once an operation is governed, expiry or revocation cannot restore legacy access."""
    enrolled = FinancePolicyProposal.objects.filter(
        hospital_id=hospital, kind="approval", terms__stage=stage,
        events__action="activate",
    ).exists()
    if not enrolled:
        return {}
    policy = approval_limit(hospital, actor, stage, amount, day)
    return approval_evidence(policy)


def matching_mapping_release(mapping, day=None):
    if not mapping or not mapping.is_active:
        return None
    if any(a.hospital_id!=mapping.hospital_id or not a.is_active or not a.is_postable
           for a in (mapping.debit_account,mapping.credit_account)):
        return None
    policy = release(mapping.hospital_id,"mapping",day or timezone.localdate(),
                     source_system=mapping.source_system,component=mapping.component)
    if (policy and policy.terms["debit_code"]==mapping.debit_account.code
            and policy.terms["credit_code"]==mapping.credit_account.code):
        return policy
    return None


def mapping_authorized(mapping, day=None):
    return matching_mapping_release(mapping, day) is not None


def voucher_number(hospital, kind, day, fallback):
    """The caller holds the hospital lock. Preserve legacy draft IDs outside a series."""
    from .governance import state

    proposals=FinancePolicyProposal.objects.filter(
        hospital_id=hospital,kind="numbering",terms__voucher_type=kind
    ).prefetch_related("events")
    active=[p for p in proposals if state(p)=="ACTIVE" and p.effective_from<=day
            and (not p.effective_until or day<=p.effective_until)]
    if not active and not any(e.action=="activate" for p in proposals for e in p.events.all()):
        return fallback
    if len(active)!=1:
        raise ValidationError("No unique effective voucher numbering release.")
    spec=active[0].terms
    prefix=spec["prefix"]
    width=int(spec["width"])
    highest=int(spec["first"])-1
    numbers=FinanceVoucher.objects.filter(hospital_id=hospital,voucher_number__startswith=prefix)
    for number in numbers.values_list("voucher_number",flat=True).iterator():
        suffix=number[len(prefix):]
        if suffix.isascii() and suffix.isdecimal() and len(suffix)==width:
            highest=max(highest,int(suffix))
    if highest+1>=10**width:
        raise ValidationError("Released voucher sequence exhausted.")
    return prefix+str(highest+1).zfill(width)
