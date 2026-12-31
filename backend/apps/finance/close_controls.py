"""Reconcile stored journal headers against their lines and period boundaries."""
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, F, Q, Sum
from rest_framework.exceptions import ValidationError

from .models import (
    FinancePettyCashMovement,
    FinancePolicyProposal,
    FinanceReopenRequest,
    FinanceVoucher,
    FinancialPeriod,
    JournalEntry,
    JournalLine,
)


def invalid_headers(entries):
    return entries.filter(status="posted").annotate(
        line_count=Count("lines"), actual_debit=Sum("lines__debit"),
        actual_credit=Sum("lines__credit"),
        foreign_accounts=Count("lines", filter=~Q(lines__account__hospital_id=F("hospital_id"))),
    ).filter(
        Q(line_count__lt=2) | Q(foreign_accounts__gt=0) | Q(total_debit__lte=0)
        | ~Q(total_debit=F("total_credit")) | ~Q(total_debit=F("actual_debit"))
        | ~Q(total_credit=F("actual_credit")) | ~Q(period__hospital_id=F("hospital_id"))
        | Q(entry_date__lt=F("period__starts_on")) | Q(entry_date__gt=F("period__ends_on"))
    )


def assert_period_ready(period):
    if invalid_headers(period.entries.all()).exists():
        raise ValidationError("Posted journals do not reconcile with this period.")
    for model in (FinanceVoucher, FinancePettyCashMovement):
        if model.objects.filter(period=period).exclude(status__in=["posted","rejected","cancelled"]).exists():
            raise ValidationError("Resolve pending voucher and petty cash activity before closure.")


def year_issues(year):
    periods = FinancialPeriod.objects.filter(
        hospital_id=year.hospital_id,starts_on__lte=year.ends_on,ends_on__gte=year.starts_on
    ).order_by("starts_on","pk")
    issues = []
    cursor = year.starts_on.toordinal()
    for period in periods:
        if (period.starts_on.toordinal() != cursor or period.ends_on > year.ends_on
                or period.fiscal_year_id != year.pk):
            issues.append("Period coverage or year assignment differs at "+period.name)
        if period.status!="closed":
            issues.append("Open period "+period.name)
        cursor = period.ends_on.toordinal()+1
    if cursor-1!=year.ends_on.toordinal():
        issues.append("Periods do not cover the full year")
    if FinanceReopenRequest.objects.filter(period__in=periods,decision="pending").exists():
        issues.append("Period reopening awaits review")
    entries = JournalEntry.objects.filter(hospital_id=year.hospital_id,
        entry_date__range=(year.starts_on,year.ends_on))
    if entries.filter(status__in=["draft","submitted","approved"]).exists():
        issues.append("Unresolved journal entries")
    if invalid_headers(entries).exists():
        issues.append("Posted header or scope mismatch")
    return issues


def reconcile_accounts(hospital,start,end):
    lines = JournalLine.objects.filter(entry__hospital_id=hospital,account__hospital_id=hospital,
                                      entry__status="posted")
    if end:
        lines = lines.filter(entry__entry_date__lte=end)
    before = Q(entry__entry_date__lt=start) if start else Q(pk__isnull=True)
    initial = Q(entry__source_system="FR-FIN-OPENING")
    net = F("debit")-F("credit")
    rows = lines.values("account_id","account__code","account__name","account__account_type").annotate(
        brought=Sum(net,filter=before,default=Decimal(0)),
        introduced=Sum(net,filter=initial & ~before,default=Decimal(0)),
        debits=Sum("debit",filter=~before & ~initial,default=Decimal(0)),
        credits=Sum("credit",filter=~before & ~initial,default=Decimal(0)),
        closing=Sum(net), openings=Count("entry_id",filter=initial,distinct=True),
    ).order_by("account__code")
    for row in rows:
        diff=row["closing"]-row["brought"]-row["introduced"]-row["debits"]+row["credits"]
        yield {"id":str(row["account_id"]),"name":row["account__code"]+" · "+row["account__name"],
               "status":"Difference" if diff else "Reconciled",
               "reason":f'Prior {row["brought"]:.2f} · Opening journals {row["introduced"]:.2f} · Debit {row["debits"]:.2f} · Credit {row["credits"]:.2f} · Closing {row["closing"]:.2f}',
               "account_type":row["account__account_type"],"opening_journal_count":row["openings"],
               "difference":str(diff)}


def statement_comparison(hospital,start,end):
    lines = JournalLine.objects.filter(entry__hospital_id=hospital,entry__status="posted",
                                       account__hospital_id=hospital)
    entries = JournalEntry.objects.filter(hospital_id=hospital,status="posted")
    if end:
        lines=lines.filter(entry__entry_date__lte=end)
        entries=entries.filter(entry_date__lte=end)
    window=lines.filter(entry__entry_date__gte=start) if start else lines
    movement=entries.filter(entry_date__gte=start) if start else entries
    change=F("debit")-F("credit")
    zero=Decimal("0.00")

    def net(rows):
        return rows.aggregate(value=Sum(change,default=zero))["value"]

    balances={r["account__account_type"]:r["balance"] for r in
              lines.values("account__account_type").annotate(balance=Sum(change))}
    cumulative=-balances.get("revenue",zero)-balances.get("expense",zero)
    current=window.filter(account__account_type__in=["revenue","expense"])
    prior=lines.filter(entry__entry_date__lt=start,account__account_type__in=["revenue","expense"]) if start else lines.none()
    assigned=current.filter(cost_centre__hospital_id=hospital,
                            cost_centre__department__hospital_id=hospital)
    missing=current.filter(Q(cost_centre__isnull=True)|Q(cost_centre__department__isnull=True))
    totals=movement.aggregate(dr=Sum("total_debit",default=zero),cr=Sum("total_credit",default=zero))
    details=window.aggregate(dr=Sum("debit",default=zero),cr=Sum("credit",default=zero))
    income=-net(current)
    checks=[
        ("Trial balance",details["dr"]-details["cr"]),
        ("Journal debit totals",totals["dr"]-details["dr"]),
        ("Journal credit totals",totals["cr"]-details["cr"]),
        ("Balance sheet including cumulative result",sum(balances.get(k,zero) for k in
            ("asset","liability","equity"))-cumulative),
        ("Profit and loss movement",income-net(prior)-cumulative),
        ("Department revenue and expenses",income+net(assigned)+net(missing)),
    ]
    for label,amount in checks:
        yield {"id":label,"name":label,"status":"Difference" if amount else "Balanced",
               "reason":f"Difference {amount:.2f}"}
    for label,rows in [("Unattributed income and expense lines",missing),
                       ("Journal integrity exceptions",invalid_headers(entries))]:
        count=rows.count()
        yield {"id":label,"name":label,"status":"Review" if count else "Clear","reason":str(count)}


def cash_categories(hospital,lines):
    from .governance import state

    policies=defaultdict(list)
    for row in FinancePolicyProposal.objects.filter(hospital_id=hospital,kind="cash_flow").prefetch_related("events"):
        if state(row)=="ACTIVE":
            policies[row.terms["source_reference"]].append(row)
    totals={k:Decimal("0.00") for k in ("operating","investing","financing","unclassified")}
    unresolved=0
    for line in lines.values("entry__source_system","entry__source_reference","entry__entry_date",
                             "debit","credit").iterator():
        day=line["entry__entry_date"]
        ref=line["entry__source_reference"]
        key=line["entry__source_system"]+"/"+ref
        matches=[p for p in policies.get(key,()) if ref and p.effective_from<=day
                 and (not p.effective_until or day<=p.effective_until)]
        group=matches[0].terms["classification"] if len(matches)==1 else "unclassified"
        if group not in totals or group=="unclassified":
            group="unclassified"
            unresolved+=1
        totals[group]+=line["debit"]-line["credit"]
    return {k:str(v) for k,v in totals.items()},unresolved


def statement_controls(hospital, report, scope, accounts, lines, problems, opening=False):
    """Match a reviewed statement to its exact filters, line set and account totals."""
    import hashlib

    from .configuration import binding, fingerprint

    digest = hashlib.sha256()
    entries = JournalEntry.objects.filter(hospital_id=hospital, pk__in=lines.values("entry_id"))
    if invalid_headers(entries).exists():
        problems.append("Posted entry totals do not reconcile to journal lines.")
    for values in lines.order_by("pk").values_list(
        "pk", "entry_id", "entry__entry_date", "account_id", "account__account_type",
        "cost_centre_id", "debit", "credit"
    ).iterator():
        digest.update(fingerprint(list(map(str, values))).encode())
    key = fingerprint({
        "hospital": str(hospital), "report": report, "scope": scope,
        "lines": digest.hexdigest(),
        "totals": sorted(fingerprint({k: str(v) for k,v in row.items()}) for row in accounts),
    })
    config = binding(hospital, "reporting")
    controls = config.get("statements", {})
    expected = controls.get(key) if isinstance(controls, dict) else None
    if not isinstance(expected, dict):
        expected = {}
    if expected.get("reconciled") is not True or not expected.get("reference"):
        problems.append("No reviewed source reconciliation matches this statement.")
    if expected.get("classification_verified") is not True:
        problems.append("Account classifications await confirmation.")
    if opening and expected.get("opening_verified") is not True:
        problems.append("Opening balances await reconciliation.")
    return {"complete": not problems, "completeness_reasons": problems,
            "control_digest": key, "control_reference": expected.get("reference"),
            "opening_balances_complete": opening and expected.get("opening_verified") is True}
