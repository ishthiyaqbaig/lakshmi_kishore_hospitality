"""Import provider evidence only. This endpoint cannot initiate a transfer."""
from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone
from django.utils.module_loading import import_string
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError

from apps.administration.models import HospitalProfile

from .configuration import binding as released_values
from .governance import permission
from .models import (
    FinanceBankStatementLine,
    FinanceExpenseDraft,
    FinanceExpensePayout,
    JournalEntry,
)
from .reviews import audit
from .views import FinanceScopedView, api_success


def advance(row, state, actor):
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('nextcare.finance.expense_payout_transition', %s, true)",
                       [f"{row.pk}:{state}"])
        row.status = state
        row.updated_by_id = actor
        row.save()
        cursor.execute("SELECT set_config('nextcare.finance.expense_payout_transition', '', true)")


def provider_evidence(hospital, key, binding):
    if not isinstance(binding, dict) or "lookup" not in binding:
        return binding
    lookup = binding["lookup"]
    adapter = getattr(settings, "FINANCE_PAYOUT_READER", "")
    if not adapter or not isinstance(lookup, str) or not lookup.strip() or not binding.get("contract"):
        raise ValidationError("A configured provider reader and released lookup are required.")
    try:
        reader = import_string(adapter)()
        result = reader.fetch_verified(hospital_id=str(hospital), expense_id=str(key),
            contract=binding["contract"], lookup=lookup, timeout=5)
    except Exception as exc:
        raise ValidationError("Provider evidence unavailable. Retry the same lookup.") from exc
    if (not isinstance(result, dict) or result.get("hospital_id") != str(hospital)
            or result.get("expense_id") != str(key) or result.get("lookup") != lookup
            or result.get("contract") != binding["contract"]
            or result.get("provider_reference") != binding.get("provider_reference")
            or result.get("journal_id") != binding.get("journal_id")):
        raise ValidationError("Provider response does not match the released instruction.")
    return result


class ExpenseSettlementEvidence(FinanceScopedView):
    required_permissions = [("FR-FIN","expense_payout","view")]

    def get(self, request):
        hospital = self.hospital_id(request)
        permission(request,"expense_draft","view")
        rows = FinanceExpensePayout.objects.filter(
            hospital_id=hospital,expense__hospital_id=hospital
        ).select_related("expense", "payment_journal__reversal_entry")
        latest = {}
        for expense_id, payout_id in rows.order_by("expense_id", "-attempt_number").values_list("expense_id", "pk"):
            latest.setdefault(expense_id, payout_id)

        def offset(payout):
            entry = getattr(payout.payment_journal, "reversal_entry", None)
            if entry and entry.hospital_id == payout.hospital_id and entry.status == "posted":
                return str(entry.pk)
            return None

        return api_success([{"id":str(p.pk),"name":p.expense.reference_number,
            "journal":str(p.payment_journal_id) if p.payment_journal_id else None,
            "posted_offset":offset(p), "original_status":p.status,
            "can_refresh":latest.get(p.expense_id) == p.pk and p.status in ("paid", "failed") and not offset(p),
            "expense_id":str(p.expense_id),"status":"reversed" if offset(p) else p.status,"reason":p.failure_reason or p.provider_reference,
            "amount":str(p.amount),"attempt":p.attempt_number,"paid_at":p.paid_at,
            "reconciled_at":p.reconciled_at} for p in rows],request=request)

    @transaction.atomic
    def post(self,request):
        permission(request,"expense_draft","view")
        permission(request,"journal_entry","view")
        permission(request,"expense_payout","release")
        hospital = self.hospital_id(request)
        actor = request.user.pk
        key = serializers.UUIDField().run_validation(request.data.get("expense_id"))
        if not FinanceExpenseDraft.objects.filter(pk=key, hospital_id=hospital, status="approved").exists():
            raise NotFound()
        instruction = released_values(hospital, "settlements").get(str(key))
        binding = provider_evidence(hospital, key, instruction)
        HospitalProfile.objects.select_for_update().get(pk=hospital)
        if instruction != released_values(hospital, "settlements").get(str(key)):
            raise ValidationError("Settlement instruction changed. Reload before retrying.")
        expense = FinanceExpenseDraft.objects.select_for_update().filter(
            pk=key,hospital_id=hospital,status="approved").first()
        if not expense:
            raise NotFound()
        if not isinstance(binding,dict) or binding.get("verified") is not True:
            raise ValidationError("Verified provider evidence is unavailable.")
        reference = serializers.CharField(max_length=160).run_validation(binding.get("provider_reference"))
        contract = serializers.CharField(max_length=200).run_validation(binding.get("contract"))
        result = serializers.ChoiceField(choices=["paid","failed"]).run_validation(binding.get("result"))
        submitted = serializers.DateTimeField().run_validation(binding.get("submitted_at"))
        attempt = expense.approval_attempts.order_by("-attempt_number").first()
        approvals = dict(attempt.decisions.filter(decision="approved").values_list(
            "stage","decided_by_id")) if attempt else {}
        if (not attempt or set(approvals)!={"department","finance"} or len(set(approvals.values()))!=2
                or any(u in {expense.created_by_id,attempt.submitted_by_id} for u in approvals.values())
                or actor in {expense.created_by_id,attempt.submitted_by_id}
                or submitted>timezone.now() or attempt.decisions.filter(decided_at__gt=submitted).exists()
                or binding.get("amount")!=str(expense.amount) or not expense.settlement_method
                or binding.get("method")!=expense.settlement_method):
            raise ValidationError("Approval, actor, amount, method or timestamps do not reconcile.")
        journals = list(JournalEntry.objects.select_for_update().filter(
            hospital_id=hospital,source_system="FR-FIN-EXPENSE",source_reference=f"expense:{key}",
            status="posted",total_debit=expense.amount,total_credit=expense.amount)[:2])
        if len(journals)!=1 or JournalEntry.objects.filter(reversal_of=journals[0]).exists():
            raise ValidationError("A unique unreversed payment journal is required.")
        journal=journals[0]
        if str(journal.pk)!=binding.get("journal_id"):
            raise ValidationError("Incorrect journal binding.")
        records=FinanceExpensePayout.objects.filter(hospital_id=hospital)
        row=records.filter(provider_reference=reference).first()
        latest=records.filter(expense=expense).order_by("-attempt_number").first()
        if request.data.get("previous_attempt") is not None:
            previous_id = serializers.UUIDField().run_validation(request.data["previous_attempt"])
            if not latest or latest.pk != previous_id or latest.status not in ("paid", "failed"):
                raise ValidationError("Settlement state changed. Reload before retrying.")
            if row and row.pk != previous_id:
                raise ValidationError("Provider returned an older attempt.")
        if row:
            if (row.expense_id!=key or row.submitted_at!=submitted or row.amount!=expense.amount
                    or row.settlement_method!=expense.settlement_method
                    or (result=="paid" and (row.payment_journal_id!=journal.pk
                        or row.paid_at!=serializers.DateTimeField().run_validation(binding.get("paid_at"))))
                    or (row.status=="reconciled" and str(row.bank_statement_line_id)!=binding.get("statement_id"))
                    or ("paid" if row.status=="reconciled" else row.status)!=result):
                raise ValidationError("Conflicting provider reference.")
        else:
            if latest and (latest.status!="failed" or latest.submitted_at>=submitted):
                raise ValidationError("Only a later attempt after a confirmed failure is allowed.")
            row=FinanceExpensePayout.objects.create(hospital_id=hospital,expense=expense,
                attempt_number=latest.attempt_number+1 if latest else 1,amount=expense.amount,
                settlement_method=expense.settlement_method,requested_by_id=actor,created_by_id=actor)
            row.submitted_at=submitted
            row.provider_reference=reference
            advance(row,"submitted",actor)
            if result=="failed":
                row.failure_reason=serializers.CharField(max_length=1000).run_validation(binding.get("failure_reason"))
            else:
                row.paid_at=serializers.DateTimeField().run_validation(binding.get("paid_at"))
                if not submitted<=row.paid_at<=timezone.now():
                    raise ValidationError("Invalid provider payment timestamp.")
                row.payment_journal=journal
            advance(row,result,actor)
            audit(request,row,"payout.evidence",contract=contract,result=result,expense=str(key))
        if binding.get("statement_id") and row.status=="paid":
            permission(request,"bank_statement","view")
            statement=FinanceBankStatementLine.objects.select_for_update().filter(
                pk=serializers.UUIDField().run_validation(binding["statement_id"]),
                hospital_id=hospital,status="reconciled",matched_journal_line__entry=journal,
                matched_journal_line__credit=expense.amount).first()
            if not statement or records.filter(bank_statement_line=statement).exists():
                raise ValidationError("Reconciled payment statement required.")
            row.bank_statement_line=statement
            row.reconciled_by_id=actor
            row.reconciled_at=timezone.now()
            advance(row,"reconciled",actor)
            audit(request,row,"payout.reconciled",statement=str(statement.pk),contract=contract)
        return api_success({"id":str(row.pk),"status":row.status},request=request)
