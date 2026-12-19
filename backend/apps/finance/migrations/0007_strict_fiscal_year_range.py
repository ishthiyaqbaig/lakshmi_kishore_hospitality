from django.db import migrations, models


def reject_zero_length_fiscal_years(apps, schema_editor):
    FiscalYear = apps.get_model("finance", "FiscalYear")
    if FiscalYear.objects.filter(starts_on=models.F("ends_on")).exists():
        raise RuntimeError(
            "Cannot enforce strict fiscal-year boundaries while zero-length fiscal years exist; correct them explicitly first."
        )


class Migration(migrations.Migration):
    dependencies = [("finance", "0006_finance_cost_centres")]

    operations = [
        migrations.RunPython(reject_zero_length_fiscal_years, migrations.RunPython.noop),
        migrations.RemoveConstraint(model_name="fiscalyear", name="ck_fin_fiscal_year_dates"),
        migrations.AddConstraint(
            model_name="fiscalyear",
            constraint=models.CheckConstraint(
                condition=models.Q(ends_on__gt=models.F("starts_on")),
                name="ck_fin_fiscal_year_dates",
            ),
        ),
    ]
