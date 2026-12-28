import uuid

import django.db.models.deletion
from django.db import migrations, models

import apps.finance.models

FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION fin_protect_expense_evidence() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'quarantined' OR NEW.scanned_at IS NOT NULL THEN
            RAISE EXCEPTION 'Finance expense evidence must be created in quarantine';
        END IF;
        RETURN NEW;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Finance expense evidence is append-only';
    END IF;
    IF NEW.expense_id IS DISTINCT FROM OLD.expense_id
       OR NEW.file IS DISTINCT FROM OLD.file
       OR NEW.original_filename IS DISTINCT FROM OLD.original_filename
       OR NEW.document_reference IS DISTINCT FROM OLD.document_reference
       OR NEW.evidence_type IS DISTINCT FROM OLD.evidence_type
       OR NEW.mime_type IS DISTINCT FROM OLD.mime_type
       OR NEW.file_size_bytes IS DISTINCT FROM OLD.file_size_bytes
       OR NEW.sha256_checksum IS DISTINCT FROM OLD.sha256_checksum
       OR NEW.uploaded_by_id IS DISTINCT FROM OLD.uploaded_by_id
       OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR NEW.updated_by_id IS DISTINCT FROM OLD.updated_by_id
       OR NEW.is_active IS DISTINCT FROM OLD.is_active THEN
        RAISE EXCEPTION 'Finance expense evidence metadata is immutable';
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status THEN
        IF OLD.status <> 'quarantined'
           OR NEW.status NOT IN ('safe', 'rejected')
           OR NEW.scanned_at IS NULL
           OR current_setting('nextcare.finance.expense_evidence_scan', true) IS DISTINCT FROM NEW.id::text THEN
            RAISE EXCEPTION 'Finance expense evidence scan transition is invalid';
        END IF;
    ELSIF NEW.scanned_at IS DISTINCT FROM OLD.scanned_at THEN
        RAISE EXCEPTION 'Finance expense evidence scan timestamp can only change with scan status';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fin_expense_evidence_protection
BEFORE INSERT OR UPDATE OR DELETE ON fin_expense_evidence
FOR EACH ROW EXECUTE FUNCTION fin_protect_expense_evidence();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS fin_expense_evidence_protection ON fin_expense_evidence;
DROP FUNCTION IF EXISTS fin_protect_expense_evidence();
"""


def prevent_evidence_history_loss(apps, schema_editor):
    Evidence = apps.get_model("finance", "FinanceExpenseEvidence")
    if Evidence.objects.exists():
        raise RuntimeError(
            "Cannot reverse expense evidence migration while evidence history exists."
        )


class Migration(migrations.Migration):
    dependencies = [("finance", "0015_expense_draft_categories")]

    operations = [
        migrations.CreateModel(
            name="FinanceExpenseEvidence",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "created_by_id",
                    models.UUIDField(blank=True, db_index=True, null=True),
                ),
                (
                    "updated_by_id",
                    models.UUIDField(blank=True, db_index=True, null=True),
                ),
                ("is_active", models.BooleanField(default=True)),
                (
                    "file",
                    models.FileField(
                        max_length=500,
                        upload_to=apps.finance.models.private_finance_expense_evidence_path,
                    ),
                ),
                ("original_filename", models.CharField(max_length=255)),
                ("document_reference", models.CharField(max_length=120)),
                ("mime_type", models.CharField(max_length=120)),
                ("file_size_bytes", models.PositiveBigIntegerField()),
                ("sha256_checksum", models.CharField(max_length=64)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("quarantined", "Quarantined"),
                            ("safe", "Safe"),
                            ("rejected", "Rejected"),
                        ],
                        default="quarantined",
                        max_length=16,
                    ),
                ),
                ("uploaded_by_id", models.UUIDField(db_index=True)),
                ("scanned_at", models.DateTimeField(blank=True, null=True)),
                (
                    "expense",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="evidence_files",
                        to="finance.financeexpensedraft",
                    ),
                ),
            ],
            options={
                "db_table": "fin_expense_evidence",
                "ordering": ["created_at", "id"],
            },
        ),
        migrations.AddConstraint(
            model_name="financeexpenseevidence",
            constraint=models.CheckConstraint(
                condition=models.Q(file_size_bytes__gt=0),
                name="ck_fin_exp_evidence_size",
            ),
        ),
        migrations.AddConstraint(
            model_name="financeexpenseevidence",
            constraint=models.CheckConstraint(
                condition=models.Q(status__in=["quarantined", "safe", "rejected"]),
                name="ck_fin_exp_evidence_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="financeexpenseevidence",
            constraint=models.CheckConstraint(
                condition=~models.Q(document_reference=""),
                name="ck_fin_exp_evidence_reference",
            ),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
        migrations.RunPython(migrations.RunPython.noop, prevent_evidence_history_loss),
    ]
