from django.db import migrations, models
from django.utils import timezone


def backfill_billing_date(apps, schema_editor):
    Invoice = apps.get_model("billing", "Invoice")
    database = schema_editor.connection.alias
    invoices = Invoice.objects.using(database).only("id", "created_at").iterator(
        chunk_size=1000
    )
    batch = []
    for invoice in invoices:
        created_at = invoice.created_at
        if timezone.is_aware(created_at):
            created_at = timezone.localtime(created_at)
        invoice.billing_date = created_at.date()
        batch.append(invoice)
        if len(batch) == 1000:
            Invoice.objects.using(database).bulk_update(batch, ["billing_date"])
            batch.clear()
    if batch:
        Invoice.objects.using(database).bulk_update(batch, ["billing_date"])


class Migration(migrations.Migration):
    dependencies = [("billing", "0004_outpatientpayerselection")]

    operations = [
        migrations.AddField(
            model_name="invoice",
            name="billing_date",
            field=models.DateField(db_index=True, null=True),
        ),
        migrations.RunPython(backfill_billing_date, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="invoice",
            name="billing_date",
            field=models.DateField(db_index=True, default=timezone.localdate),
        ),
    ]
