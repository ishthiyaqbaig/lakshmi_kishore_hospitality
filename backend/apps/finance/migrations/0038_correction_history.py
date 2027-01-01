import uuid

from django.db import migrations, models


def permissions(apps, schema_editor):
    catalog = apps.get_model("iam", "Permission").objects.using(schema_editor.connection.alias)
    for action in ("view","release"):
        catalog.get_or_create(module_code="FR-FIN",resource_code="expense_payout",action=action,
                              defaults={"description":f"Finance provider settlement evidence {action}"})
    for resource in ("year_reopen", "bank_correction"):
        for action in ("submit", "approve", "reject"):
            catalog.get_or_create(module_code="FR-FIN", resource_code=resource, action=action,
                                  defaults={"description": f"Finance {resource} {action}"})


class Migration(migrations.Migration):
    dependencies = [("finance", "0037_guard_policy_release")]
    operations = [
        migrations.AlterField(model_name="financetaxsnapshot",name="credit_of",
            field=models.ForeignKey(null=True,on_delete=models.PROTECT,related_name="credits",
                                    to="finance.financetaxsnapshot")),
        migrations.AlterField(model_name="financepolicyproposal",name="kind",
            field=models.CharField(max_length=20,choices=[("tax","Tax"),("approval","Approval"),
                ("cash_flow","Cash flow"),("mapping","Account mapping"),("numbering","Voucher numbering")])),
        migrations.CreateModel(
            name="FinanceCorrectionEvent",
            fields=[
                ("id",models.UUIDField(default=uuid.uuid4,editable=False,primary_key=True,serialize=False)),
                ("created_at",models.DateTimeField(auto_now_add=True)),
                ("updated_at",models.DateTimeField(auto_now=True)),
                ("created_by_id",models.UUIDField(blank=True,db_index=True,null=True)),
                ("updated_by_id",models.UUIDField(blank=True,db_index=True,null=True)),
                ("is_active",models.BooleanField(default=True)),
                ("hospital",models.ForeignKey(on_delete=models.PROTECT,to="administration.hospitalprofile")),
                ("year",models.ForeignKey(null=True,on_delete=models.PROTECT,to="finance.fiscalyear")),
                ("statement",models.ForeignKey(null=True,on_delete=models.PROTECT,to="finance.financebankstatementline")),
                ("original",models.OneToOneField(null=True,on_delete=models.PROTECT,related_name="outcome",to="finance.financecorrectionevent")),
                ("recorded_at",models.DateTimeField()),
                ("action",models.CharField(max_length=16)),
                ("reason",models.CharField(max_length=1000)),
                ("authority",models.CharField(max_length=200,blank=True)),
            ],
            options={"constraints":[models.CheckConstraint(
                condition=(models.Q(year__isnull=False,statement__isnull=True)
                           | models.Q(year__isnull=True,statement__isnull=False)),
                name="fin_correction_one_target")]},
        ),
        migrations.RunPython(permissions, migrations.RunPython.noop),
        migrations.RunSQL("""
            CREATE TRIGGER fin_correction_immutable BEFORE UPDATE OR DELETE
            ON finance_financecorrectionevent FOR EACH ROW EXECUTE FUNCTION fin_protect_policy_history();
        ""","DROP TRIGGER fin_correction_immutable ON finance_financecorrectionevent;"),
    ]
