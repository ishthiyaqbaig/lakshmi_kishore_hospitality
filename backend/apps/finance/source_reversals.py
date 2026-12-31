"""Recheck hospital releases under the same transaction as the compensating journal."""
from django.db import IntegrityError, transaction
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from apps.iam.permissions import check_portal_permission

from .configuration import binding, fingerprint
from .governance import permission
from .models import (
    FinanceExpensePayout,
    FinancePettyCashFund,
    FinancePettyCashMovement,
    FinanceReversalEvidence,
)
from .reviews import audit
from .views import FinanceScopedView, api_success


def require(value, message):
    if not value:
        raise ValidationError(message)


def cash_permission(request, fund, resource):
    if fund.cost_centre_id:
        require(fund.cost_centre.hospital_id == fund.hospital_id and
                (not fund.cost_centre.department_id or fund.cost_centre.department.hospital_id == fund.hospital_id),
                "Invalid fund department.")
    department = fund.cost_centre.department_id if fund.cost_centre_id else None
    check_portal_permission(request, required_permissions=[("FR-FIN", resource, "approve")],
        allowed_workspaces=["finance"], department_id=department, audit_module_code="FR-FIN")


def clearance(original, request, day, reason, reversal=None):
    hospital = original.hospital_id
    cash = FinancePettyCashMovement.objects.select_for_update().filter(journal_entry=original).first()
    payout = FinanceExpensePayout.objects.select_for_update().filter(payment_journal=original).first()
    if not cash and not payout:
        if reversal:
            require(not FinanceReversalEvidence.objects.filter(reversal=reversal).exists(),
                    "The original reversal source is missing.")
        return None
    target = cash or payout
    require(not (cash and payout) and target.hospital_id == hospital and request is not None,
            "Invalid reversal source.")
    if cash:
        fund = FinancePettyCashFund.objects.select_for_update().get(pk=cash.fund_id, hospital_id=hospital)
        cash_permission(request, fund, "petty_cash_post" if reversal else "petty_cash_finance_approval")
        require(cash.status == "posted" and cash.movement_type != "opening_balance"
                and original.source_system == "FR-FIN-PETTY" and original.source_reference == str(cash.pk),
                "A posted non-opening cash movement is required.")
        peers = fund.movements.filter(status="posted").exclude(journal_entry__reversal_entry__status="posted")
        if cash.movement_type == "issue":
            require(not peers.filter(movement_type="return", advance__isnull=True,
                        custodian_assignment_id=cash.custodian_assignment_id,
                        counterpart_account_id=cash.counterpart_account_id).exists(),
                    "Link outstanding historical returns before reversing the advance.")
        require(not peers.filter(posted_at__gt=cash.posted_at).exists()
                and not peers.filter(advance=cash).exists(),
                "Resolve dependent movements in reverse posting order.")
        require(not peers.filter(transaction_date__gt=day).exists()
                and not fund.movements.filter(journal_entry__reversal_entry__status="posted",
                    journal_entry__reversal_entry__entry_date__gt=day).exists(),
                "Invalid cash correction date.")
    else:
        permission(request, "expense_payout", "release")
        if payout.bank_statement_line_id:
            statement = payout.bank_statement_line
            require(statement.hospital_id == hospital and statement.status == "reconciled"
                    and statement.matched_journal_line_id
                    and statement.matched_journal_line.entry_id == original.pk,
                    "The original bank match needs investigation.")
        require(payout.status in ("paid", "reconciled") and payout.expense.hospital_id == hospital
                and original.source_system == "FR-FIN-EXPENSE"
                and original.source_reference == "expense:" + str(payout.expense_id),
                "Invalid payout journal.")
    release = binding(hospital, "corrections").get(str(original.pk))
    require(isinstance(release, dict) and release.get("approved") is True
            and release.get("source") == str(target.pk) and release.get("reference")
            and release.get("reason") == reason and release.get("date") == day.isoformat()
            and day >= original.entry_date and release.get("amount") == str(target.amount)
            and target.amount == original.total_debit,
            "Matching approved reversal evidence is required.")
    if payout:
        require(release.get("provider_reference") == payout.provider_reference
                and release.get("return_verified") is True and release.get("return_reference")
                and release.get("statement") == (str(payout.bank_statement_line_id)
                                                  if payout.bank_statement_line_id else None),
                "Confirmed provider return and original reconciliation evidence are required.")
    reference = serializers.CharField(max_length=200).run_validation(release["reference"])
    returned = serializers.CharField(max_length=200).run_validation(
        release["return_reference"]) if payout else None
    evidence = {"hospital_id": hospital, "reference": reference, "provider_return": returned,
                "digest": fingerprint(release)}
    if reversal:
        require(FinanceReversalEvidence.objects.filter(reversal=reversal, **evidence).exists(),
                "The correction instruction changed after journal preparation.")
        require(request.user.pk not in (reversal.created_by_id, reversal.approved_by_id),
                "Independent correction posting is required.")
    audit(request, target, "correction.post" if reversal else "correction.request",
          original=str(original.pk), reference=release["reference"],
          reversal=str(reversal.pk) if reversal else None, reason=reason, digest=evidence["digest"])
    return evidence


def reserve(reversal, evidence):
    if evidence is None:
        return
    try:
        with transaction.atomic():
            FinanceReversalEvidence.objects.create(reversal=reversal, **evidence)
    except IntegrityError as exc:
        raise ValidationError("This provider return or journal is already reserved.") from exc


class HistoricalReturn(FinanceScopedView):
    required_permissions = [("FR-FIN", "petty_cash_movement", "view")]

    @transaction.atomic
    def post(self, request):
        from .services import _advance_for_clearance

        hospital = self.hospital_id(request)
        key = serializers.UUIDField().run_validation(request.data.get("movement"))
        advance = serializers.UUIDField().run_validation(request.data.get("advance"))
        row = FinancePettyCashMovement.objects.select_for_update(of=("self",)).filter(
            pk=key, hospital_id=hospital, movement_type="return", status="posted",
            journal_entry__hospital_id=hospital, journal_entry__status="posted",
            journal_entry__reversal_entry__isnull=True).first()
        require(row, "Select an unreversed historical cash return.")
        fund = FinancePettyCashFund.objects.select_for_update().get(pk=row.fund_id, hospital_id=hospital)
        cash_permission(request, fund, "petty_cash_finance_approval")
        if row.advance_id:
            require(row.advance_id == advance, "The existing link cannot be changed.")
            return api_success({"advance": str(advance)}, request=request)
        release = binding(hospital, "corrections").get(str(row.pk))
        require(isinstance(release, dict) and release.get("approved") is True
                and release.get("reference") and release.get("advance") == str(advance)
                and release.get("amount") == str(row.amount)
                and row.journal_entry.source_reference == str(row.pk)
                and row.journal_entry.source_system == "FR-FIN-PETTY"
                and request.user.pk != row.created_by_id, "Independent approved linkage required.")
        _advance_for_clearance(fund, row.custodian_assignment_id, advance, "return",
                               row.transaction_date, row.amount, row.counterpart_account_id, historical=True)
        row.advance_id = advance
        row.updated_by_id = request.user.pk
        row.save(update_fields=["advance", "updated_at", "updated_by_id"])
        audit(request, row, "advance.linked", advance=str(advance), reference=release["reference"])
        return api_success({"advance": str(advance)}, request=request)
