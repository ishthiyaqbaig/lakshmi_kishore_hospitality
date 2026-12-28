from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("finance", "0016_finance_expense_evidence")]

    operations = [
        migrations.AddField(
            model_name="financeexpensedraft",
            name="expense_type",
            field=models.CharField(blank=True, choices=[("vendor_expense", "Vendor expense"), ("employee_reimbursement", "Employee reimbursement"), ("petty_cash_expense", "Petty cash expense"), ("recurring_expense", "Recurring expense"), ("advance_expense", "Advance expense"), ("emergency_operational_expense", "Emergency operational expense")], max_length=40, null=True),
        ),
        migrations.AddField(model_name="financeexpensedraft", name="employee_claim_details", field=models.CharField(blank=True, default="", max_length=1000)),
        migrations.AddField(model_name="financeexpensedraft", name="emergency_justification", field=models.CharField(blank=True, default="", max_length=1000)),
        migrations.AddField(
            model_name="financeexpenseevidence",
            name="evidence_type",
            field=models.CharField(blank=True, choices=[("supplier_invoice_bill", "Supplier invoice or bill"), ("employee_receipt", "Employee original receipt"), ("employee_claim_details", "Employee claim details"), ("petty_cash_receipt", "Petty cash receipt"), ("petty_cash_exception_justification", "Petty cash exception justification"), ("recurring_period_invoice", "Recurring period invoice"), ("approved_advance_request", "Approved advance request"), ("advance_settlement", "Advance settlement evidence"), ("emergency_expense_evidence", "Emergency expense evidence")], max_length=40, null=True),
        ),
        migrations.AddConstraint(model_name="financeexpensedraft", constraint=models.CheckConstraint(condition=models.Q(expense_type__isnull=True) | models.Q(expense_type__in=["vendor_expense", "employee_reimbursement", "petty_cash_expense", "recurring_expense", "advance_expense", "emergency_operational_expense"]), name="ck_fin_exp_draft_type")),
        migrations.AddConstraint(model_name="financeexpensedraft", constraint=models.CheckConstraint(condition=models.Q(expense_type__isnull=True) | ~models.Q(expense_type="employee_reimbursement") | ~models.Q(employee_claim_details=""), name="ck_fin_exp_employee_claim_details")),
        migrations.AddConstraint(model_name="financeexpensedraft", constraint=models.CheckConstraint(condition=models.Q(expense_type__isnull=True) | ~models.Q(expense_type="emergency_operational_expense") | ~models.Q(emergency_justification=""), name="ck_fin_exp_emergency_justification")),
        migrations.AddConstraint(model_name="financeexpenseevidence", constraint=models.CheckConstraint(condition=models.Q(evidence_type__isnull=True) | models.Q(evidence_type__in=["supplier_invoice_bill", "employee_receipt", "employee_claim_details", "petty_cash_receipt", "petty_cash_exception_justification", "recurring_period_invoice", "approved_advance_request", "advance_settlement", "emergency_expense_evidence"]), name="ck_fin_exp_evidence_type")),
    ]
