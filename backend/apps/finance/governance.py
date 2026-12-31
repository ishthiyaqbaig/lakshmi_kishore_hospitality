"""Lifecycle is an append-only overlay. A draft alone is never a release."""

from datetime import date

from django.db import connection, transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied

from apps.administration.models import HospitalProfile
from apps.iam.models import User
from apps.iam.permissions import check_portal_permission

from .configuration import binding as released_values
from .models import FinancePolicyEvent, FinancePolicyProposal
from .tax_engine import require, validate_rules
from .views import FinanceScopedView, api_success


def state(row):
    events = list(row.events.all())
    value = events[-1].state if events else "DRAFT"
    if value in ("ACTIVE", "APPROVED", "UNDER_REVIEW", "SUBMITTED", "DRAFT") and (
        row.effective_until and row.effective_until < timezone.localdate()
    ):
        return "EXPIRED"
    return value


def permission(request, resource, action):
    check_portal_permission(
        request,
        required_permissions=[("FR-FIN", resource, action)],
        allowed_workspaces=["finance"],
        audit_module_code="FR-FIN",
    )


def authority(hospital, actor, role, kind):
    grants = released_values(hospital, "appointments")
    today = timezone.localdate()
    try:
        entry = grants[str(actor)][kind][role]
        reference = entry["reference"]
        if (
            isinstance(reference, str)
            and 0 < len(reference.strip()) <= 200
            and date.fromisoformat(entry["from"])
            <= today
            <= date.fromisoformat(entry["until"])
            and User.objects.filter(
                pk=actor, is_active=True, account_state="active"
            ).exists()
        ):
            return reference
    except (KeyError, TypeError, ValueError):
        pass
    raise PermissionDenied("Current documented hospital authority required.")


def append_evidence(instance):
    if not connection.in_atomic_block:
        raise RuntimeError("Finance evidence requires an atomic workflow.")
    key = (
        "nextcare.finance.policy_event"
        if isinstance(instance, FinancePolicyEvent)
        else "nextcare.finance.tax_snapshot"
    )
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config(%s,%s,true)", [key, str(instance.pk)])
        instance.save(force_insert=True)
        cursor.execute("SELECT set_config(%s,'',true)", [key])


def record(request, row, action, status, reason, reference):
    from .reviews import audit

    event = FinancePolicyEvent(
        proposal=row,
        sequence=row.events.count() + 1,
        action=action,
        state=status,
        reason=reason,
        authority=reference,
        created_by_id=request.user.pk,
    )
    append_evidence(event)
    audit(
        request,
        row,
        "policy." + action,
        version=row.version,
        event=str(event.pk),
        authority=reference,
        state=status,
        reason=reason,
    )


REGISTER = {
    "POL-001": ("Accounts receivable and mixed allocation", "Finance Head"),
    "POL-002": ("Refunds and reversals", "Finance Head"),
    "POL-003": ("Source reconciliation and exceptions", "Finance Head"),
    "POL-004": ("Chart of accounts, journal authorization and posting mappings", "Finance Head"),
    "POL-005": ("Approval hierarchy, AP settlement and limits", "Hospital Management / Finance Head"),
    "POL-006": ("Billing consolidation and finalization", "Finance Head / Billing Head"),
    "POL-007": ("Tariffs and service pricing", "Hospital Management"),
    "POL-008": ("Discounts and concessions", "Hospital Management / Finance Head"),
    "POL-009": ("Tax configuration and statutory treatment", "Finance / Tax-Legal Owner"),
    "POL-010": ("Period closing and reopening", "Finance Head"),
}


class PolicyRegister(FinanceScopedView):
    required_permissions = [("FR-FIN", "finance_policy", "view")]

    def get(self, request):
        rows = FinancePolicyProposal.objects.filter(hospital_id=self.hospital_id(request),
            kind="register").prefetch_related("events").order_by("-version")
        result = []
        for code, (label, owner) in REGISTER.items():
            versions = [r for r in rows if r.name == code]
            active = [r for r in versions if state(r) == "ACTIVE"]
            result.append({"code": code, "label": label, "authority": owner,
                "latest": state(versions[0]) if versions else "PENDING",
                "version": versions[0].version if versions else None,
                "active": active[0].version if len(active) == 1 else None})
        return api_success(result, request=request)


ROLES = {
    "suspend": "policy_activation",
    "retire": "policy_activation",
    "review": "policy_review",
    "reject": "policy_review",
    "clarify": "policy_review",
    "revoke": "policy_activation",
    "legal": "policy_legal",
    "approve": "policy_owner",
    "activate": "policy_activation",
    "expire": "policy_activation",
}
STEPS = {
    "suspend": (("ACTIVE",), "SUSPENDED"),
    "retire": (("ACTIVE", "SUSPENDED"), "RETIRED"),
    "submit": (("DRAFT",), "SUBMITTED"),
    "assign_review": (("SUBMITTED",), "SUBMITTED"),
    "review": (("SUBMITTED",), "UNDER_REVIEW"),
    "withdraw": (("DRAFT", "SUBMITTED", "UNDER_REVIEW", "APPROVED"), "WITHDRAWN"),
    "reject": (("SUBMITTED", "UNDER_REVIEW"), "REJECTED"),
    "legal": (("UNDER_REVIEW",), "UNDER_REVIEW"),
    "approve": (("UNDER_REVIEW",), "APPROVED"),
    "activate": (("APPROVED",), "ACTIVE"),
    "expire": (("EXPIRED",), "EXPIRED"),
    "clarify": (("UNDER_REVIEW",), "CLARIFICATION_REQUESTED"),
    "revoke": (("ACTIVE",), "REVOKED"),
}


class PolicyDecision(FinanceScopedView):
    required_permissions = [("FR-FIN", "finance_policy", "view")]

    @transaction.atomic
    def post(self, request, pk):
        hospital = self.hospital_id(request)
        HospitalProfile.objects.select_for_update().get(pk=hospital)
        row = FinancePolicyProposal.objects.filter(hospital_id=hospital, pk=pk).first()
        if not row:
            raise NotFound()
        actor = request.user.pk
        action = serializers.ChoiceField(choices=list(STEPS)).run_validation(
            request.data.get("action")
        )
        reason = serializers.CharField(max_length=1000).run_validation(
            request.data.get("reason")
        )
        mandate = row.name if row.kind == "register" else row.kind
        role = ROLES.get(action)
        if role:
            permission(
                request, role, "release" if role == "policy_activation" else "approve"
            )
            if actor == row.created_by_id:
                raise PermissionDenied("Maker cannot check or activate.")
            reference = authority(hospital, actor, role, mandate)
        else:
            permission(request, "finance_policy", "configure")
            if actor != row.created_by_id:
                raise PermissionDenied("Maker only.")
            reference = row.owner_reference
        prior = {e.action: e for e in row.events.all()}
        before, after = STEPS[action]
        require(
            state(row) in before and (action == "assign_review" or action not in prior),
            "Invalid or repeated transition.",
        )
        if action == "assign_review":
            reviewer = serializers.UUIDField().run_validation(request.data.get("reviewer_id"))
            require(reviewer != actor, "The maker cannot be assigned to review.")
            authority(hospital, reviewer, "policy_review", mandate)
            reference = str(reviewer)
        if action in ("review", "reject") and state(row) == "SUBMITTED":
            assignment = prior.get("assign_review")
            if assignment and assignment.authority != str(actor):
                raise PermissionDenied("This proposal is assigned to another reviewer.")
        if action in ("approve", "activate"):
            newer = FinancePolicyProposal.objects.filter(
                hospital_id=hospital, kind=row.kind, name=row.name, version__gt=row.version
            ).prefetch_related("events")
            require(
                not any(state(candidate) in {"SUBMITTED", "UNDER_REVIEW", "APPROVED", "ACTIVE"} for candidate in newer),
                "A newer version is already in review or released.",
            )
        legal_required = row.kind == "tax" or (row.kind == "register" and row.name == "POL-009") or (
            row.kind == "binding" and row.terms.get("category") == "tax_inputs"
        )
        if row.kind == "binding" and action in ("submit", "review", "legal", "approve", "activate"):
            from .configuration import validate_binding

            validate_binding(hospital, row)
        if action == "submit" and row.kind == "tax":
            validate_rules(row.terms.get("rules"))
            require(
                row.terms["basis"] in ("inclusive", "exclusive")
                and (
                    row.terms["rules"]["treatment"] != "reverse-charge"
                    or row.terms["basis"] == "exclusive"
                ),
                "Invalid tax basis.",
            )
        if action == "submit" and row.kind == "cash_flow":
            require(row.terms["classification"] in ("operating","investing","financing"),
                    "Choose a supported cash-flow classification.")
        if action in ("submit","activate") and row.kind=="mapping":
            from .policy_bindings import valid_accounts

            require(valid_accounts(hospital,row.terms),"Use two distinct active postable hospital account codes.")
        if action=="submit" and row.kind=="numbering":
            spec=row.terms
            require(spec["voucher_type"] in ("receipt","payment","contra")
                    and all(spec[k].isascii() and spec[k].isdecimal() and len(spec[k])<=18
                            for k in ("first","width"))
                    and 1<=int(spec["width"])<=18
                    and len(spec["prefix"])+int(spec["width"])<=80
                    and int(spec["first"])<10**int(spec["width"]),
                    "Specify a voucher type, prefix, first sequence number and valid digit width.")
        if action == "legal":
            require(legal_required, "Tax proposals only.")
        if action in ("approve", "legal") and actor in [
            e.created_by_id for e in prior.values()
        ]:
            raise PermissionDenied(
                "Use an independent reviewer, legal signatory and owner."
            )
        if action == "approve" and legal_required:
            require("legal" in prior, "Independent tax/legal approval required.")
        if action == "activate":
            today = timezone.localdate()
            require(row.effective_from <= today, "Not effective yet.")
            if actor == prior["approve"].created_by_id:
                raise PermissionDenied("Owner may not release their approval.")
            for step in ["review", "approve"] + (
                ["legal"] if legal_required else []
            ):
                e = prior[step]
                require(
                    authority(hospital, e.created_by_id, ROLES[step], mandate)
                    == e.authority,
                    "Authority changed since review.",
                )
            others = (
                FinancePolicyProposal.objects.filter(
                    hospital_id=hospital, kind=row.kind
                )
                .exclude(pk=pk)
                .prefetch_related("events")
            )
            for old in others:
                if old.name == row.name and any(
                    e.action == "activate" for e in old.events.all()
                ):
                    require(
                        old.version < row.version,
                        "A newer version has already been released.",
                    )
                    if state(old) == "ACTIVE":
                        record(
                            request,
                            old,
                            "supersede",
                            "SUPERSEDED",
                            str(row.pk),
                            reference,
                        )
                elif row.kind == "tax" and state(old) == "ACTIVE":
                    require(tax_key(old) != tax_key(row), "Ambiguous tax coverage.")
                elif row.kind == "cash_flow" and state(old) == "ACTIVE":
                    require(old.terms["source_reference"] != row.terms["source_reference"],
                            "An active policy already covers this cash-flow source.")
                elif row.kind=="mapping" and state(old)=="ACTIVE":
                    require(any(old.terms[k]!=row.terms[k] for k in ("source_system","component")),
                            "An active mapping already covers this component.")
                elif row.kind=="numbering" and state(old)=="ACTIVE":
                    require(old.terms["voucher_type"]!=row.terms["voucher_type"]
                            and old.terms["prefix"]!=row.terms["prefix"],
                            "The voucher type or prefix already has a release.")
        record(request, row, action, after, reason, reference)
        return api_success({"state": after}, request=request)


def tax_key(row):
    t = row.terms
    r = t["rules"]
    return (t["jurisdiction"], t["category"], r["source"], r["currency"], r["contract"])
