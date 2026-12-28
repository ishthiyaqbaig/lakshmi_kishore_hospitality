from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("government_schemes", "0001_initial")]

    operations = [
        migrations.RemoveConstraint(
            model_name="govschemeauthorization",
            name="ck_gov_auth_approved_ref",
        ),
        migrations.AddConstraint(
            model_name="govschemeauthorization",
            constraint=models.CheckConstraint(
                condition=~models.Q(
                    status__in=("approved", "partially_approved")
                )
                | models.Q(approved_amount__gt=Decimal("0.00")),
                name="ck_gov_auth_approved_amount",
            ),
        ),
    ]
