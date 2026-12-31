from datetime import datetime

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Max
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from apps.administration.models import HospitalProfile
from apps.common.audit import record_audit_event
from apps.iam.permissions import check_portal_permission
from apps.iam.services import active_grants_for_user

from .models import (
    FinanceAuthorityApplication,
    FinanceExpenseApprovalAuthority,
    FinanceExpenseAuthorityRequest,
    FinancePolicyProposal,
    FinanceReopenRequest,
    FinancialPeriod,
)
from .services import reopen_financial_period
from .views import FinanceScopedView, api_success


def audit(request, obj, action, **values):
    record_audit_event(request=request, actor_user=request.user, module_code="FR-FIN",
                       action="finance." + action, resource_type=type(obj).__name__,
                       resource_id=obj.pk, after_snapshot=values)


class ReopenSerializer(serializers.ModelSerializer):
    period_name = serializers.CharField(source="period.name")

    class Meta:
        model = FinanceReopenRequest
        fields = ("id", "period", "period_name", "closed_at", "reason", "decision",
                  "created_at", "created_by_id", "reviewer_id", "reviewed_at", "review_reason")


class ReopenHistory(FinanceScopedView):
    required_permissions = [("FR-FIN", "period", "view")]

    def get(self, request):
        rows = FinanceReopenRequest.objects.filter(
            period__hospital_id=self.hospital_id(request)
        ).select_related("period").order_by("-created_at")
        return api_success(ReopenSerializer(rows, many=True).data, request=request)


class ReopenReview(FinanceScopedView):
    required_permissions = [("FR-FIN", "period_reopen", "approve")]
    decision = "approved"

    @transaction.atomic
    def post(self, request, pk):
        hospital = self.hospital_id(request)
        row = FinanceReopenRequest.objects.select_for_update().filter(
            pk=pk, period__hospital_id=hospital
        ).first()
        if not row:
            raise NotFound()
        if row.created_by_id == request.user.pk:
            raise PermissionDenied("Independent review required.")
        if row.decision != "pending":
            raise ValidationError("Already reviewed.")
        reason = serializers.CharField(max_length=1000).run_validation(request.data.get("reason"))
        period = FinancialPeriod.objects.select_for_update().get(pk=row.period_id, hospital_id=hospital)
        if period.status != "closed" or period.closed_at != row.closed_at:
            raise ValidationError("This request refers to a different closure.")
        row.decision = self.decision
        row.review_reason = reason
        row.reviewer_id = row.updated_by_id = request.user.pk
        row.reviewed_at = timezone.now()
        row.save()
        if row.decision == "approved":
            reopen_financial_period(hospital_id=hospital, period_id=period.pk, actor=request.user,
                                    request=request, reason=reason, review=row)
        audit(request, row, "period.reopen." + row.decision, period=str(period.pk), reason=reason)
        return api_success(ReopenSerializer(row).data, request=request)


class ReopenReject(ReopenReview):
    required_permissions = [("FR-FIN", "period_reopen", "reject")]
    decision = "rejected"


class PolicySerializer(serializers.ModelSerializer):
    def to_representation(self, instance):
        from .governance import state
        return {**super().to_representation(instance), "lifecycle": state(instance),
                "maker": instance.created_by_id,
                "history": [{"action": e.action, "state": e.state, "actor": e.created_by_id,
                             "reason": e.reason, "authority": e.authority, "at": e.created_at}
                            for e in instance.events.all()]}

    class Meta:
        model = FinancePolicyProposal
        fields = ("id", "kind", "name", "terms", "effective_from", "effective_until",
                  "owner_reference", "version", "is_active", "created_at")
        read_only_fields = ("id", "version", "is_active", "created_at")

    def validate(self, attrs):
        if set(self.initial_data) - (set(self.fields) - set(self.Meta.read_only_fields)):
            raise ValidationError("Proposal metadata and activation are server controlled.")
        if attrs.get("effective_until") and attrs["effective_until"] < attrs["effective_from"]:
            raise ValidationError("Effective dates are reversed.")
        if attrs["kind"] == "register":
            from .governance import REGISTER
            if attrs["name"] not in REGISTER:
                raise ValidationError("Select a hospital policy register identifier.")
        expected = {
            "register": {"document_reference", "change_reason", "evidence_reference", "document_sha256"},
            "binding": {"category", "revision", "digest"},
            "tax": {"jurisdiction", "category", "basis", "calculation_reference"},
            "approval": {"stage", "role_reference", "limit_reference", "delegation", "escalation"},
            "cash_flow": {"source_reference", "classification"},
            "mapping": {"source_system","component","debit_code","credit_code"},
            "numbering": {"voucher_type","prefix","first","width"},
        }[attrs["kind"]]
        terms = attrs["terms"]
        if attrs["kind"] == "binding" and isinstance(terms, dict) and "values" in terms:
            from .configuration import fingerprint, operational_values

            item = operational_values(terms.get("category"), attrs["owner_reference"], terms["values"])
            terms["digest"] = fingerprint(item)
            terms = {k: v for k, v in terms.items() if k != "values"}
        if attrs["kind"] == "tax" and isinstance(terms, dict) and "rules" in terms:
            from .tax_engine import validate_rules
            validate_rules(terms["rules"])
            terms = {k: v for k, v in terms.items() if k != "rules"}
        if not isinstance(terms, dict) or set(terms) != expected or any(
            not isinstance(v, str) or not v.strip() or len(v) > 200 for v in terms.values()
        ):
            raise ValidationError({"terms": "Required fields: " + ", ".join(sorted(expected))})
        if attrs["kind"] == "register":
            serializers.RegexField(r"^[0-9a-f]{64}$").run_validation(terms["document_sha256"])
        if attrs["kind"] == "binding":
            if terms["category"] not in ("billing", "billing_journals", "limits", "tax_inputs", "settlements", "reporting", "routing", "corrections"):
                raise ValidationError("Only operational configuration can be proposed.")
            if attrs["name"] != terms["category"]:
                raise ValidationError("Use the configuration category as its versioned name.")
        return attrs


class ReleaseCatalog(FinanceScopedView):
    required_permissions = [("FR-FIN", "finance_policy", "configure")]

    def get(self, request):
        from .configuration import available

        return api_success([r for r in available(self.hospital_id(request))
                            if r["name"] in ("billing", "billing_journals", "limits", "tax_inputs", "settlements", "reporting", "routing", "corrections")],
                           request=request)


class PolicyView(FinanceScopedView):
    permission_map = {"GET": [("FR-FIN", "finance_policy", "view")],
                      "POST": [("FR-FIN", "finance_policy", "configure")]}

    def get(self, request):
        rows = FinancePolicyProposal.objects.filter(hospital_id=self.hospital_id(request)).prefetch_related("events")
        from apps.audit.models import AuditEvent

        evidence = {str(pk): snapshot for pk, snapshot in AuditEvent.objects.filter(
            module_code="FR-FIN", resource_type="FinancePolicyProposal", resource_id__in=rows.values("pk"),
            action="finance.policy.proposed").values_list("resource_id", "after_snapshot")}
        output = PolicySerializer(rows.order_by("-created_at"), many=True).data
        return api_success([{**item, "proposal_evidence": evidence.get(str(item["id"]))}
                            for item in output], request=request)

    @transaction.atomic
    def post(self, request):
        payload = dict(request.data)
        terms = payload.get("terms")
        register = payload.get("kind") == "register" and isinstance(terms, dict)
        reason = serializers.CharField(max_length=300).run_validation(
            terms.get("change_reason") if register else payload.pop("change_reason", None))
        evidence = serializers.CharField(max_length=200).run_validation(
            terms.get("evidence_reference") if register else payload.pop("evidence_reference", None))
        serializer = PolicySerializer(data=payload)
        serializer.is_valid(raise_exception=True)
        hospital = HospitalProfile.objects.select_for_update().get(pk=self.hospital_id(request))
        data = serializer.validated_data
        latest = FinancePolicyProposal.objects.filter(
            hospital=hospital, kind=data["kind"], name=data["name"]
        ).aggregate(last=Max("version"))["last"]
        row = serializer.save(hospital=hospital, version=(latest or 0)+1,
                              created_by_id=request.user.pk, updated_by_id=request.user.pk)
        audit(request, row, "policy.proposed", version=row.version, kind=row.kind,
              reference=row.owner_reference, change_reason=reason, evidence_reference=evidence)
        return api_success(serializer.data, request=request, status=201)


class ReconciliationExceptions(FinanceScopedView):
    required_permissions = [("FR-FIN", "report", "view")]

    def get(self, request):
        from django.db.models import Count, F, Q, Sum

        from .models import FinancePostingMapping, PayableInvoice, ReceivableInvoice

        # PortalPermission treats a list as alternatives. Both subledgers are disclosed here.
        for resource in ("ar_invoice", "ap_invoice"):
            check_portal_permission(
                request, required_permissions=[("FR-FIN", resource, "view")],
                allowed_workspaces=self.allowed_workspaces, audit_module_code="FR-FIN",
            )
        hospital = self.hospital_id(request)
        findings = []
        from .policy_bindings import mapping_authorized
        from .source_controls import source_issues

        full = request.query_params.get("integrations") == "1" and request.query_params.get("full") == "1"
        mapped = {m.component for m in FinancePostingMapping.objects.filter(
            hospital_id=hospital, source_system="FR-FIN", is_active=True,
            debit_account__hospital_id=hospital, credit_account__hospital_id=hospital,
            debit_account__is_active=True, credit_account__is_active=True,
            debit_account__is_postable=True, credit_account__is_postable=True,
        ).select_related("debit_account","credit_account") if mapping_authorized(m)}
        for model, side in ((PayableInvoice, "AP"), (ReceivableInvoice, "AR")):
            rows = model.objects.filter(hospital_id=hospital)
            repeated = rows.exclude(source_reference="").values(
                "source_system", "source_reference"
            ).annotate(n=Count("pk")).filter(n__gt=1)
            duplicates = {(r["source_system"], r["source_reference"]) for r in repeated}
            linked = Q(journal_entry__hospital_id=hospital, journal_entry__status="posted")
            for row in rows.filter(status__in=["approved", "posted", "paid", "partial", "overdue"]).annotate(
                posted=linked,
                journal_source=F("journal_entry__source_system"),
                journal_reference=F("journal_entry__source_reference"),
                debits=Sum("journal_entry__lines__debit", filter=linked),
                credits=Sum("journal_entry__lines__credit", filter=linked),
                reversed_journal=Q(journal_entry__reversal_entry__hospital_id=hospital,
                                   journal_entry__reversal_entry__status="posted"),
            ).order_by("invoice_number").iterator():
                issues = source_issues(row, side)
                if row.status == "approved":
                    if row.journal_entry_id:
                        issues.append("Approved invoice already linked to a journal")
                    if side.lower() + "_invoice" not in mapped:
                        issues.append("Missing or inactive posting mapping")
                elif not row.posted:
                    issues.append("Missing or unposted journal in this hospital")
                else:
                    from .reconcile_accounts import subledger_matches

                    if not subledger_matches(row, side):
                        issues.append("Check invoice account lines, tax splits and released mappings")
                    if row.debits != row.amount or row.credits != row.amount:
                        issues.append("Journal line totals differ from invoice")
                    if row.journal_source != "FR-FIN-SUBLEDGER" or row.journal_reference != str(row.pk):
                        issues.append("Journal source does not identify this invoice")
                    if row.reversed_journal:
                        issues.append("Invoice journal reversed")
                if not row.source_reference.strip():
                    issues.append("Source reference missing")
                if (row.source_system, row.source_reference) in duplicates:
                    issues.append("Repeated source reference")
                if row.status == "approved" and not row.journal_entry_id:
                    issues.append("Missing posting")
                if issues or full:
                    findings.append(dict(id=str(row.pk), name=row.invoice_number, side=side,
                                         status=side if issues else "Matched",
                                         reason=", ".join(issues), source=row.source_system,
                                         reference=row.source_reference, amount=str(row.amount),
                                         journal=str(row.journal_entry_id) if row.posted else None))
        if request.query_params.get("integrations") == "1":
            from .governance import permission
            from .sync import integration_findings

            permission(request, "journal_entry", "view")
            findings.extend(integration_findings(hospital, include_matches=full))
            from .source_register import enrich
            findings = enrich(hospital, findings, full)
        return api_success(findings, request=request)


    @transaction.atomic
    def post(self, request):
        from .governance import permission
        from .source_register import document_review

        permission(request, "journal_entry", "release")
        hospital = HospitalProfile.objects.select_for_update().get(pk=self.hospital_id(request))
        if request.query_params.get("integrations") != "1":
            raise ValidationError("Open the integration report to record a review.")
        rows = self.get(request).data["data"]
        return document_review(request, hospital, rows)


class ExpenseReconciliation(FinanceScopedView):
    required_permissions = [("FR-FIN", "report", "view")]

    def get(self, request):
        from collections import defaultdict

        from .models import FinanceExpenseDraft, JournalEntry

        for resource in ("expense_draft", "expense_approval", "journal_entry"):
            check_portal_permission(
                request, required_permissions=[("FR-FIN", resource, "view")],
                allowed_workspaces=self.allowed_workspaces, audit_module_code="FR-FIN",
            )
        hospital = self.hospital_id(request)
        by_source = defaultdict(list)
        entries = JournalEntry.objects.filter(
            hospital_id=hospital, source_system="FR-FIN-EXPENSE"
        ).select_related("reversal_entry").prefetch_related("lines")
        for entry in entries.iterator(chunk_size=200):
            by_source[entry.source_reference].append(entry)
        results = []
        expenses = FinanceExpenseDraft.objects.filter(
            hospital_id=hospital, status="approved"
        ).prefetch_related("approval_attempts__decisions").order_by("-expense_date", "id")
        for expense in expenses.iterator(chunk_size=200):
            issues = []
            latest = max(expense.approval_attempts.all(), key=lambda a: a.attempt_number, default=None)
            stages = {d.stage for d in latest.decisions.all()
                      if d.decision == "approved" and d.decided_by_id != expense.created_by_id} if latest else set()
            if stages != {"department", "finance"}:
                issues.append("Incomplete approval history")
            linked = by_source.pop(f"expense:{expense.pk}", [])
            entry = linked[0] if len(linked) == 1 else None
            if len(linked) > 1:
                issues.append("Multiple payment journals")
            if entry:
                lines = list(entry.lines.all())
                if (entry.entry_date != expense.expense_date or entry.total_debit != expense.amount
                        or entry.total_credit != expense.amount or sum(x.debit for x in lines) != expense.amount
                        or sum(x.credit for x in lines) != expense.amount):
                    issues.append("Payment date or amount differs")
                if any(x.debit and x.cost_centre_id != expense.cost_centre_id for x in lines):
                    issues.append("Cost centre differs")
                reversal = getattr(entry, "reversal_entry", None)
                if reversal and reversal.hospital_id == hospital and reversal.status == "posted":
                    issues.append("Journal reversed")
                if entry.status == "rejected":
                    issues.append("Payment journal rejected")
            posted = entry and entry.status == "posted"
            results.append({
                "id": str(expense.pk), "name": expense.reference_number,
                "status": "Review" if issues else "Matched" if posted else "Awaiting posting",
                "reason": ", ".join(issues) or ("Expense agrees with journal" if posted else "No posted journal"),
                "amount": str(expense.amount), "date": expense.expense_date,
                "journal": str(entry.pk) if entry else None, "journal_status": entry.status if entry else None,
            })
        for group in by_source.values():
            for entry in group:
                results.append({"id": str(entry.pk), "name": entry.entry_number, "status": "Review",
                                "reason": "No approved expense in this hospital", "journal": str(entry.pk)})
        return api_success(results, request=request)


class VoucherReconciliation(FinanceScopedView):
    required_permissions = [("FR-FIN", "report", "view")]

    def get(self, request):
        from django.db.models import F, Q, Sum

        from .models import FinanceVoucher

        for resource in ("voucher", "journal_entry"):
            check_portal_permission(
                request, required_permissions=[("FR-FIN", resource, "view")],
                allowed_workspaces=self.allowed_workspaces, audit_module_code="FR-FIN",
            )
        hospital = self.hospital_id(request)
        line = Q(journal_entry__hospital_id=hospital, journal_entry__lines__account__hospital_id=hospital)
        vouchers = FinanceVoucher.objects.filter(
            hospital_id=hospital, status="posted"
        ).select_related("journal_entry").annotate(
            debits=Sum("journal_entry__lines__debit", filter=line),
            credits=Sum("journal_entry__lines__credit", filter=line),
            mapped_debit=Sum("journal_entry__lines__debit", filter=line & Q(
                journal_entry__lines__account_id=F("debit_account_id"))),
            mapped_credit=Sum("journal_entry__lines__credit", filter=line & Q(
                journal_entry__lines__account_id=F("credit_account_id"))),
            has_reversal=Q(journal_entry__reversal_entry__hospital_id=hospital,
                           journal_entry__reversal_entry__status="posted"),
        ).order_by("-voucher_date", "voucher_number")
        rows = []
        for v in vouchers.iterator():
            issues = []
            entry = v.journal_entry
            if not v.approved_by_id or v.approved_by_id in {v.created_by_id, v.submitted_by_id}:
                issues.append("Missing independent approval")
            if not entry or entry.hospital_id != hospital or entry.status != "posted":
                issues.append("Missing or unposted journal in this hospital")
                entry = None
            else:
                if entry.source_system != "FR-FIN-VOUCHER" or entry.source_reference != str(v.pk):
                    issues.append("Journal source differs from voucher")
                if entry.entry_date != v.voucher_date or entry.period_id != v.period_id:
                    issues.append("Date or period differs")
                if any(value != v.amount for value in (
                    entry.total_debit, entry.total_credit, v.debits, v.credits,
                    v.mapped_debit, v.mapped_credit,
                )):
                    issues.append("Journal totals or account allocations differ")
            reversed_entry = bool(entry and v.has_reversal)
            if reversed_entry:
                issues.append("Journal reversed")
            rows.append({
                "id": str(v.pk), "name": v.voucher_number, "type": v.voucher_type,
                "status": "Review" if issues else "Matched",
                "reason": ", ".join(issues) or "Voucher agrees with posted journal",
                "reference": v.reference_number, "amount": str(v.amount),
                "journal": str(entry.pk) if entry else None,
                "debit_total": str(v.debits) if entry and v.debits is not None else None,
                "credit_total": str(v.credits) if entry and v.credits is not None else None,
            })
        return api_success(rows, request=request)


class TaxReadiness(FinanceScopedView):
    required_permissions = [("FR-FIN", "report", "view")]

    def get(self, request):
        self.hospital_id(request)
        return api_success({"complete": False, "tax_total": None, "taxable_amount": None,
                            "reason": "Tax reporting requires an approved jurisdiction, calculation and source contract."},
                           request=request)


def release_window(value):
    if isinstance(value, str):
        try:
            value = parse_datetime(value)
        except (ValueError, OverflowError):
            value = None
    if not isinstance(value, datetime) or timezone.is_naive(value):
        raise ValidationError("An explicit timezone is required for the authorization window.")
    return value


class ApplyAuthority(FinanceScopedView):
    required_permissions = [("FR-FIN", "expense_authority", "release")]

    @transaction.atomic
    def post(self, request, pk):
        hospital = self.hospital_id(request)
        row = FinanceExpenseAuthorityRequest.objects.select_for_update().filter(pk=pk, hospital_id=hospital).first()
        if not row:
            raise NotFound()
        if request.user.pk in {row.approver_id, row.requested_by_id}:
            raise PermissionDenied("Independent release required.")
        if row.status != "approved" or not hasattr(row, "review_record") or row.review_record.decision != "approved":
            raise ValidationError("Independent approval required.")
        if FinanceAuthorityApplication.objects.filter(request=row).exists():
            raise ValidationError("Already applied.")
        # Only deployment-controlled authorizations may release a specific immutable request.
        releases = getattr(settings, "FINANCE_AUTHORITY_RELEASES", {})
        config = releases.get(str(row.pk)) if isinstance(releases, dict) else None
        if not isinstance(config, dict) or config.get("hospital") != str(hospital):
            raise ValidationError("Documented Finance owner authorization required.")
        reference = serializers.CharField(max_length=200).run_validation(config.get("reference"))
        if not isinstance(config.get("reference"), str):
            raise ValidationError("Invalid authorization reference.")
        now = timezone.now()
        start = release_window(config.get("from"))
        end = release_window(config["until"]) if config.get("until") is not None else None
        if start > now or (end and end <= now):
            raise ValidationError("Outside the approved effective window.")
        if row.action != "revoke" and (
            not active_grants_for_user(row.approver).filter(user_role__department__hospital_id=hospital).exists()
            or not row.approver.is_active or row.approver.account_state != "active"
            or (row.department_id and not row.department.is_active)
        ):
            raise ValidationError("Nominee or department is no longer eligible.")
        scope = dict(hospital_id=hospital, approver_id=row.approver_id, stage=row.stage,
                     department_id=row.department_id)
        HospitalProfile.objects.select_for_update().get(pk=hospital)
        existing = FinanceExpenseApprovalAuthority.objects.select_for_update().filter(**scope)
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('nextcare.finance.expense_authority_request', %s, true)",
                           [str(row.pk)])
        if row.action == "nominate":
            if existing.exists():
                raise ValidationError("Authority already exists.")
            authority = FinanceExpenseApprovalAuthority.objects.create(
                **scope, maximum_amount=row.maximum_amount, created_by_id=request.user.pk,
                updated_by_id=request.user.pk)
        else:
            authority = existing.filter(pk=row.authority_id).first()
            if not authority or authority.updated_at > row.created_at:
                raise ValidationError("Authority changed since submission.")
            if row.action == "change_limit":
                authority.maximum_amount = row.maximum_amount
            elif row.action in {"revoke", "reactivate"}:
                authority.is_active = row.action == "reactivate"
            else:
                raise ValidationError("Unknown authority action.")
            authority.updated_by_id = request.user.pk
            authority.save()
        applied = FinanceAuthorityApplication.objects.create(
            request=row, authority=authority, approval_reference=reference,
            effective_from=start, effective_until=end, created_by_id=request.user.pk,
            updated_by_id=request.user.pk)
        audit(request, applied, "expense_authority.applied", request_id=str(pk),
              authority=str(authority.pk), reference=reference, operation=row.action)
        return api_success({"authority_id": str(authority.pk), "applied": True}, request=request)
