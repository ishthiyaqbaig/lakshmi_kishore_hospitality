import uuid

import apps.finance.models
import django.db.models.deletion
from django.db import migrations, models

FORWARD_SQL = """
CREATE OR REPLACE FUNCTION fin_protect_journal_attachment() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'quarantined' OR NEW.scanned_at IS NOT NULL THEN
            RAISE EXCEPTION 'Finance journal attachments must be created in quarantine';
        END IF;
        RETURN NEW;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Finance journal attachments are append-only';
    END IF;
    IF NEW.entry_id IS DISTINCT FROM OLD.entry_id
       OR NEW.file IS DISTINCT FROM OLD.file
       OR NEW.original_filename IS DISTINCT FROM OLD.original_filename
       OR NEW.mime_type IS DISTINCT FROM OLD.mime_type
       OR NEW.file_size_bytes IS DISTINCT FROM OLD.file_size_bytes
       OR NEW.sha256_checksum IS DISTINCT FROM OLD.sha256_checksum
       OR NEW.uploaded_by_id IS DISTINCT FROM OLD.uploaded_by_id THEN
        RAISE EXCEPTION 'Finance journal attachment metadata is immutable';
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status THEN
        IF OLD.status <> 'quarantined'
           OR NEW.status NOT IN ('safe', 'rejected')
           OR NEW.scanned_at IS NULL
           OR current_setting('nextcare.finance.attachment_scan', true) IS DISTINCT FROM NEW.id::text THEN
            RAISE EXCEPTION 'Finance journal attachment scan state transition is invalid';
        END IF;
    ELSIF NEW.scanned_at IS DISTINCT FROM OLD.scanned_at THEN
        RAISE EXCEPTION 'Finance journal scan timestamp can only change with scan status';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fin_journal_attachment_protection
BEFORE INSERT OR UPDATE OR DELETE ON fin_journal_attachments
FOR EACH ROW EXECUTE FUNCTION fin_protect_journal_attachment();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS fin_journal_attachment_protection ON fin_journal_attachments;
DROP FUNCTION IF EXISTS fin_protect_journal_attachment();
"""


def prevent_attachment_history_loss(apps, schema_editor):
    Attachment = apps.get_model("finance", "FinanceJournalAttachment")
    if Attachment.objects.exists():
        raise RuntimeError("Cannot reverse Finance attachment migration while attachment history exists.")


class Migration(migrations.Migration):
    dependencies = [("finance", "0009_bank_statement_direction")]

    operations = [
        migrations.CreateModel(
            name="FinanceJournalAttachment",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("updated_by_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("file", models.FileField(max_length=500, upload_to=apps.finance.models.private_finance_journal_attachment_path)),
                ("original_filename", models.CharField(max_length=255)),
                ("mime_type", models.CharField(max_length=120)),
                ("file_size_bytes", models.PositiveBigIntegerField()),
                ("sha256_checksum", models.CharField(max_length=64)),
                ("status", models.CharField(choices=[("quarantined", "Quarantined"), ("safe", "Safe"), ("rejected", "Rejected")], default="quarantined", max_length=16)),
                ("uploaded_by_id", models.UUIDField(db_index=True)),
                ("scanned_at", models.DateTimeField(blank=True, null=True)),
                ("entry", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="attachments", to="finance.journalentry")),
            ],
            options={"db_table": "fin_journal_attachments", "ordering": ["created_at", "id"]},
        ),
        migrations.AddConstraint(
            model_name="financejournalattachment",
            constraint=models.CheckConstraint(condition=models.Q(file_size_bytes__gt=0), name="ck_fin_attachment_size_positive"),
        ),
        migrations.AddConstraint(
            model_name="financejournalattachment",
            constraint=models.CheckConstraint(condition=models.Q(status__in=["quarantined", "safe", "rejected"]), name="ck_fin_attachment_status"),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
        migrations.RunPython(migrations.RunPython.noop, prevent_attachment_history_loss),
    ]
