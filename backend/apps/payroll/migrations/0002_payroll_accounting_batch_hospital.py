from django.db import migrations, models
import django.db.models.deletion


def backfill_unambiguous_batch_hospitals(apps, schema_editor):
    Batch = apps.get_model("payroll", "PayrollAccountingBatch")
    EmployeeRecord = apps.get_model("payroll", "PayrollEmployeeRecord")
    database = schema_editor.connection.alias

    for batch in Batch.objects.using(database).all().iterator():
        hospital_ids = list(
            EmployeeRecord.objects.using(database)
            .filter(payroll_run_id=batch.payroll_run_id)
            .values_list("employee__department__hospital_id", flat=True)
            .distinct()[:2]
        )
        if len(hospital_ids) == 1 and hospital_ids[0] is not None:
            Batch.objects.using(database).filter(id=batch.id).update(
                hospital_id=hospital_ids[0]
            )


def prevent_loss_on_reverse(apps, schema_editor):
    Batch = apps.get_model("payroll", "PayrollAccountingBatch")
    database = schema_editor.connection.alias
    if Batch.objects.using(database).exists():
        raise RuntimeError(
            "Cannot reverse hospital-scoped payroll accounting batches while batches exist; "
            "the reverse schema cannot preserve hospital ownership or multiple batches per run."
        )


class Migration(migrations.Migration):
    dependencies = [
        ("administration", "0001_initial"),
        ("payroll", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="payrollaccountingbatch",
            name="hospital",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="payroll_accounting_batches",
                to="administration.hospitalprofile",
            ),
        ),
        migrations.AlterField(
            model_name="payrollaccountingbatch",
            name="payroll_run",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="accounting_batches",
                to="payroll.payrollrun",
            ),
        ),
        migrations.RunPython(
            backfill_unambiguous_batch_hospitals,
            prevent_loss_on_reverse,
        ),
        migrations.AddConstraint(
            model_name="payrollaccountingbatch",
            constraint=models.UniqueConstraint(
                fields=("payroll_run", "hospital"),
                name="uq_prl_batch_run_hospital",
            ),
        ),
    ]
