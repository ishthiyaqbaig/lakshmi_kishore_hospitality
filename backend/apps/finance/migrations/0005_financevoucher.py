import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("finance", "0004_journalentry_reversal")]

    operations = [
        migrations.CreateModel(
            name="FinanceVoucher",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("voucher_number", models.CharField(max_length=80)),
                ("voucher_type", models.CharField(choices=[("receipt", "Receipt"), ("payment", "Payment"), ("contra", "Contra")], max_length=12)),
                ("voucher_date", models.DateField()),
                ("counterparty", models.CharField(blank=True, default="", max_length=200)),
                ("payment_mode", models.CharField(blank=True, default="", max_length=80)),
                ("reference_number", models.CharField(blank=True, default="", max_length=120)),
                ("purpose", models.CharField(max_length=500)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=18)),
                ("status", models.CharField(choices=[("draft", "Draft"), ("posted", "Posted"), ("cancelled", "Cancelled")], default="draft", max_length=12)),
                ("posted_at", models.DateTimeField(blank=True, null=True)),
                ("posted_by_id", models.UUIDField(blank=True, null=True)),
                ("credit_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="credit_vouchers", to="finance.financeaccount")),
                ("debit_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="debit_vouchers", to="finance.financeaccount")),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="finance_vouchers", to="administration.hospitalprofile")),
                ("journal_entry", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="voucher", to="finance.journalentry")),
                ("period", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="vouchers", to="finance.financialperiod")),
            ],
            options={"db_table": "fin_vouchers", "ordering": ["-voucher_date", "-created_at"]},
        ),
        migrations.AddConstraint(model_name="financevoucher", constraint=models.UniqueConstraint(fields=("hospital", "voucher_number"), name="uq_fin_voucher_hospital_number")),
        migrations.AddConstraint(model_name="financevoucher", constraint=models.CheckConstraint(condition=models.Q(amount__gt=0), name="ck_fin_voucher_amount_positive")),
        migrations.AddConstraint(model_name="financevoucher", constraint=models.CheckConstraint(condition=~models.Q(debit_account=models.F("credit_account")), name="ck_fin_voucher_accounts_distinct")),
    ]
