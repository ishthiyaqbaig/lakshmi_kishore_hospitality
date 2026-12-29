"""Resolve approved instructions only, without deriving account codes from labels."""
from datetime import date
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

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


def approval_limit(hospital, actor, stage, amount, day):
    """IAM permissions are checked by the view. Require an independently released mandate too."""
    from .governance import state

    today = timezone.localdate()
    grants = getattr(settings, "FINANCE_LIMIT_AUTHORITIES", {})
    candidates = FinancePolicyProposal.objects.filter(
        hospital_id=hospital,kind="approval",terms__stage=stage,effective_from__lte=day,
    ).prefetch_related("events")
    matches = []
    for policy in candidates:
        if state(policy)!="ACTIVE" or (policy.effective_until and day>policy.effective_until):
            continue
        try:
            grant = grants[str(hospital)][str(actor)][str(policy.pk)]
            if (grant["approved"] is True and grant["terms"]==policy.terms
                    and date.fromisoformat(grant["from"])<=today<=date.fromisoformat(grant["until"])
                    and isinstance(grant["maximum"],str)):
                maximum=Decimal(grant["maximum"])
                if maximum.is_finite() and maximum>=0:
                    matches.append((maximum,policy))
        except (InvalidOperation,KeyError,ValueError,TypeError):
            continue
    if len(matches)!=1 or amount>matches[0][0]:
        raise PermissionDenied("An unambiguous released authority covering the amount is required.")
    return matches[0][1]


def mapping_authorized(mapping, day=None):
    if not mapping or not mapping.is_active:
        return False
    if any(a.hospital_id!=mapping.hospital_id or not a.is_active or not a.is_postable
           for a in (mapping.debit_account,mapping.credit_account)):
        return False
    policy = release(mapping.hospital_id,"mapping",day or timezone.localdate(),
                     source_system=mapping.source_system,component=mapping.component)
    return bool(policy and policy.terms["debit_code"]==mapping.debit_account.code
                and policy.terms["credit_code"]==mapping.credit_account.code)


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
