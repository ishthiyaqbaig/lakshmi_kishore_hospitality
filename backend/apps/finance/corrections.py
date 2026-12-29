"""A fiscal year release leaves every period closed. Bank evidence is never edited."""
from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from apps.administration.models import HospitalProfile

from .close_controls import reconcile_accounts, statement_comparison, year_issues
from .governance import authority, permission
from .models import FinanceBankStatementLine, FinanceCorrectionEvent, FiscalYear
from .reviews import audit
from .views import FinanceScopedView, _get_date_filters, api_success


class AccountReconciliation(FinanceScopedView):
    required_permissions = [("FR-FIN","report","view")]

    def get(self, request):
        permission(request,"account","view")
        hospital = self.hospital_id(request)
        dates = _get_date_filters(request)
        return api_success([*statement_comparison(hospital,*dates),
                            *reconcile_accounts(hospital,*dates)], request=request)


class CorrectionQueue(FinanceScopedView):
    required_permissions = [("FR-FIN","period","view")]
    resource = "year_reopen"
    field = "year"
    model = FiscalYear
    timestamp = "closed_at"
    expected = "closed"

    def get(self, request):
        hospital = self.hospital_id(request)
        history = FinanceCorrectionEvent.objects.filter(
            hospital_id=hospital,original__isnull=True,**{self.field+"__hospital_id":hospital}
        ).select_related("outcome",self.field).order_by("-created_at")
        items = []
        for event in history:
            outcome = getattr(event,"outcome",None)
            obj = getattr(event,self.field)
            items.append({"id":str(event.pk),"name":obj.name if self.field=="year" else obj.reference,
                "target":str(obj.pk),"reason":event.reason,"maker":str(event.created_by_id),
                "recorded_at":event.recorded_at,"requested":event.created_at,
                "status":outcome.action if outcome else "Awaiting review",
                "decision_reason":outcome.reason if outcome else None,
                "reviewer":str(outcome.created_by_id) if outcome else None,
                "reviewed":outcome.created_at if outcome else None,
                "authority":outcome.authority if outcome else None})
        if self.field=="year":
            for year in FiscalYear.objects.filter(hospital_id=hospital):
                issues = year_issues(year) if year.status=="open" else []
                items.append({"id":str(year.pk),"name":year.name,"status":year.status,
                    "reason":" · ".join(issues) or ("Closed" if year.status=="closed" else "No coverage or journal exceptions"),
                    "target":str(year.pk),"recorded_at":year.closed_at})
        else:
            for line in FinanceBankStatementLine.objects.filter(
                hospital_id=hospital,bank_account__hospital_id=hospital,status="reconciled"
            ).order_by("-transaction_date","pk"):
                items.append({"id":str(line.pk),"name":line.reference or str(line.transaction_date),
                    "status":"Reconciled","target":str(line.pk),"reason":line.reconciliation_reason,
                    "recorded_at":line.reconciled_at,"transaction_date":line.transaction_date,
                    "debit":str(line.debit),"credit":str(line.credit)})
        return api_success(items,request=request)

    @transaction.atomic
    def post(self,request):
        action = serializers.ChoiceField(choices=["submit","approve","reject"]).run_validation(request.data.get("action"))
        permission(request,self.resource,action)
        hospital = self.hospital_id(request)
        HospitalProfile.objects.select_for_update().get(pk=hospital)
        actor=request.user.pk
        reason=serializers.CharField(max_length=1000).run_validation(request.data.get("reason"))
        key=serializers.UUIDField().run_validation(request.data.get("id"))
        original=None
        reference=""
        history=FinanceCorrectionEvent.objects.filter(hospital_id=hospital,original__isnull=True,
            **{self.field+"__isnull":False})
        if action!="submit":
            original=history.filter(pk=key,outcome__isnull=True).first()
            if not original:
                raise NotFound("No outstanding request.")
            if original.created_by_id==actor:
                raise PermissionDenied("Independent review required.")
            reference=authority(hospital,actor,self.resource,"approval")
            key=getattr(original,self.field+"_id")
        target=self.model.objects.select_for_update().filter(hospital_id=hospital,pk=key).first()
        if not target:
            raise NotFound()
        stamp=getattr(target,self.timestamp)
        if not stamp or target.status!=self.expected or (original and original.recorded_at!=stamp):
            raise ValidationError("The selected closure is absent or changed.")
        scope={self.field:target}
        if not original and history.filter(**scope,recorded_at=stamp,outcome__isnull=True).exists():
            raise ValidationError("Review already requested.")
        row=FinanceCorrectionEvent.objects.create(hospital_id=hospital,**scope,recorded_at=stamp,
            original=original,action=action,authority=reference,reason=reason,created_by_id=actor)
        if self.field=="year" and action=="approve":
            target.status="open"
            target.closed_at=target.closed_by_id=None
            target.updated_by_id=actor
            target.save(update_fields=["status","closed_at","closed_by_id","updated_by_id","updated_at"])
        audit(request,target,self.resource+"."+action,reason=reason,event=str(row.pk),
              recorded_at=stamp.isoformat(),authority=reference,request_id=str(original.pk) if original else None)
        return api_success({"id":str(row.pk),"action":action},request=request,status=201)


class BankCorrectionQueue(CorrectionQueue):
    required_permissions=[("FR-FIN","bank_statement","view")]
    resource="bank_correction"
    field="statement"
    model=FinanceBankStatementLine
    timestamp="reconciled_at"
    expected="reconciled"
