from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("reporting", "0002_extend_report_keys"),
    ]

    operations = [
        migrations.AlterField(
            model_name="reportexportrecord",
            name="report_key",
            field=models.CharField(
                choices=[
                    ("dashboard", "Role-Scoped Management Dashboard"),
                    ("patient_volumes", "Patient Registration & Visit Volumes"),
                    ("clinical_volumes", "OPD / IPD / Emergency Volumes"),
                    ("appointments", "Appointment Status & Queue"),
                    ("bed_occupancy", "Bed Occupancy & Transfers"),
                    ("lab_volumes", "Lab Investigation Volumes"),
                    ("pharmacy_stock", "Pharmacy & Stock Metrics"),
                    ("financial_summary", "Revenue, Collections, Refunds & Receivables"),
                    ("department_summaries", "Department Summaries & Operational Indicators"),
                    ("patient_drilldown", "Authorized Patient-Level Drilldown"),
                    ("hr_summary", "HR Headcount, Leave, Credentials & Performance"),
                    ("attendance_summary", "Attendance, Shifts & Overtime"),
                    ("payroll_summary", "Payroll Register, Statutory & Disbursement"),
                    ("finance_expenses", "Finance Expenses & Cost-Centre Summary"),
                    ("nursing_mar", "Nursing Observations & Medication Administration"),
                    ("ot_utilization", "OT Schedule & Utilization"),
                    ("asset_maintenance", "Asset Maintenance & Calibration"),
                    ("reconciliation", "Source-to-Report Reconciliation"),
                ],
                db_index=True,
                max_length=40,
            ),
        ),
    ]
