import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0023_finance_voucher_approval"),
        ("iam", "0011_finance_petty_cash_and_adjustment_permissions"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="financereceiptvoucher", name="workflow_voucher",
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="receipt_draft_source", to="finance.financevoucher"),
        ),
        migrations.AddField(
            model_name="financepaymentvoucher", name="workflow_voucher",
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="payment_draft_source", to="finance.financevoucher"),
        ),
        migrations.AddField(
            model_name="financecontravoucher", name="workflow_voucher",
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="contra_draft_source", to="finance.financevoucher"),
        ),
        migrations.AddField(
            model_name="financevoucher", name="cost_centre",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="accounting_vouchers", to="finance.financecostcentre"),
        ),
        migrations.CreateModel(
            name="FinancePettyCashMovement",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("movement_type", models.CharField(choices=[("opening_balance", "Opening balance"), ("issue", "Cash issue or advance"), ("settlement", "Expense claim settlement"), ("return", "Cash return"), ("replenishment", "Replenishment"), ("cash_count", "Physical cash count"), ("variance", "Count variance adjustment")], max_length=20)),
                ("transaction_date", models.DateField()),
                ("amount", models.DecimalField(decimal_places=2, max_digits=18)),
                ("physical_cash", models.DecimalField(blank=True, decimal_places=2, max_digits=18, null=True)),
                ("variance_is_excess", models.BooleanField(blank=True, null=True)),
                ("description", models.CharField(max_length=500)),
                ("source_reference", models.CharField(blank=True, default="", max_length=160)),
                ("status", models.CharField(choices=[("draft", "Draft"), ("submitted", "Submitted"), ("department_approved", "Department approved"), ("approved", "Finance approved"), ("rejected", "Rejected"), ("posted", "Posted")], default="draft", max_length=20)),
                ("department_approved_by_id", models.UUIDField(blank=True, null=True)),
                ("department_approved_at", models.DateTimeField(blank=True, null=True)),
                ("finance_approved_by_id", models.UUIDField(blank=True, null=True)),
                ("finance_approved_at", models.DateTimeField(blank=True, null=True)),
                ("rejected_by_id", models.UUIDField(blank=True, null=True)),
                ("rejected_at", models.DateTimeField(blank=True, null=True)),
                ("rejection_reason", models.CharField(blank=True, default="", max_length=500)),
                ("posted_by_id", models.UUIDField(blank=True, null=True)),
                ("posted_at", models.DateTimeField(blank=True, null=True)),
                ("counterpart_account", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="petty_cash_movements", to="finance.financeaccount")),
                ("custodian_assignment", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="movements", to="finance.financepettycashcustodianassignment")),
                ("fund", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="movements", to="finance.financepettycashfund")),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="finance_petty_cash_movements", to="administration.hospitalprofile")),
                ("journal_entry", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="petty_cash_movement", to="finance.journalentry")),
                ("period", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="petty_cash_movements", to="finance.financialperiod")),
            ],
            options={"db_table": "fin_petty_cash_movements", "ordering": ["-transaction_date", "-created_at"]},
        ),
        migrations.AddConstraint("financepettycashmovement", models.CheckConstraint(condition=models.Q(models.Q(("amount__gt", 0)), models.Q(("movement_type", "cash_count"), ("amount", 0)), _connector="OR"), name="ck_fin_petty_move_amount_positive")),
        migrations.AddConstraint("financepettycashmovement", models.CheckConstraint(condition=models.Q(("physical_cash__isnull", True), models.Q(("physical_cash__gte", 0)), _connector="OR"), name="ck_fin_petty_physical_cash_nonnegative")),
        migrations.AddConstraint("financepettycashmovement", models.UniqueConstraint(condition=models.Q(("movement_type", "opening_balance"), ("status", "posted")), fields=("fund",), name="uq_fin_petty_posted_opening")),
        migrations.AddIndex("financepettycashmovement", models.Index(fields=["hospital", "fund", "status", "transaction_date"], name="idx_fin_petty_move_queue")),
        migrations.CreateModel(
            name="FinanceFinancialAdjustment",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("reason", models.CharField(max_length=500)),
                ("posted_by_id", models.UUIDField(blank=True, null=True)),
                ("posted_at", models.DateTimeField(blank=True, null=True)),
                ("adjustment_journal", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="financial_adjustment", to="finance.journalentry")),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="finance_adjustments", to="administration.hospitalprofile")),
                ("original_journal", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="financial_adjustments", to="finance.journalentry")),
            ],
            options={"db_table": "fin_financial_adjustments", "ordering": ["-created_at"]},
        ),
    ]
