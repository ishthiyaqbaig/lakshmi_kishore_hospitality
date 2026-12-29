"""Require a controlled decision and bind calculation evidence to the same hospital."""

from django.db import migrations

SQL = """
CREATE FUNCTION fin_guard_policy_append() RETURNS trigger AS $$
DECLARE
    p finance_financepolicyproposal%ROWTYPE;
    previous_state text;
    previous_sequence integer;
BEGIN
    SELECT * INTO STRICT p FROM finance_financepolicyproposal WHERE id=NEW.proposal_id FOR UPDATE;
    SELECT state,sequence INTO previous_state,previous_sequence FROM finance_financepolicyevent
        WHERE proposal_id=p.id ORDER BY sequence DESC LIMIT 1;
    previous_state := coalesce(previous_state,'DRAFT');
    IF NEW.created_by_id IS NULL OR NOT NEW.is_active THEN
        RAISE EXCEPTION 'Finance evidence requires an actor';
    END IF;
    IF TG_TABLE_NAME='finance_financepolicyevent' THEN
        IF current_setting('nextcare.finance.policy_event',true) IS DISTINCT FROM NEW.id::text
           OR NEW.sequence<>coalesce(previous_sequence,0)+1 OR btrim(NEW.reason)=''
           OR btrim(NEW.authority)='' OR p.created_by_id IS NULL
           OR ((NEW.action IN ('submit','withdraw'))<>(p.created_by_id=NEW.created_by_id))
           OR NOT (
              (NEW.action='submit' AND previous_state='DRAFT' AND NEW.state='SUBMITTED')
              OR (NEW.action='review' AND previous_state='SUBMITTED' AND NEW.state='UNDER_REVIEW')
              OR (NEW.action IN ('legal','approve') AND previous_state='UNDER_REVIEW'
                  AND ((NEW.action='legal' AND NEW.state='UNDER_REVIEW' AND p.kind='tax')
                     OR (NEW.action='approve' AND NEW.state='APPROVED'
                       AND (p.kind<>'tax' OR EXISTS (SELECT 1 FROM finance_financepolicyevent
                           WHERE proposal_id=p.id AND action='legal'))))
                  AND NOT EXISTS (SELECT 1 FROM finance_financepolicyevent
                      WHERE proposal_id=p.id AND created_by_id=NEW.created_by_id))
              OR (NEW.action='activate' AND previous_state='APPROVED' AND NEW.state='ACTIVE'
                  AND NOT EXISTS (SELECT 1 FROM finance_financepolicyevent
                      WHERE proposal_id=p.id AND action='approve' AND created_by_id=NEW.created_by_id))
              OR (NEW.action='withdraw' AND previous_state IN ('DRAFT','SUBMITTED','UNDER_REVIEW','APPROVED')
                  AND NEW.state='WITHDRAWN')
              OR (NEW.action='reject' AND previous_state IN ('SUBMITTED','UNDER_REVIEW') AND NEW.state='REJECTED')
              OR (NEW.action='expire' AND p.effective_until IS NOT NULL AND NEW.state='EXPIRED')
              OR (NEW.action='supersede' AND previous_state='ACTIVE' AND NEW.state='SUPERSEDED')
           ) THEN
            RAISE EXCEPTION 'A controlled independent policy decision is required';
        END IF;
    ELSE
        IF current_setting('nextcare.finance.tax_snapshot',true) IS DISTINCT FROM NEW.id::text
           OR p.hospital_id<>NEW.hospital_id OR p.kind<>'tax'
           OR NOT (
              (NEW.source_type IN ('ap','ar') AND NEW.credit_of_id IS NULL AND previous_state='ACTIVE'
               AND NEW.source_date>=p.effective_from AND (p.effective_until IS NULL OR NEW.source_date<=p.effective_until))
              OR (NEW.source_type='credit' AND EXISTS (SELECT 1 FROM finance_financetaxsnapshot
                  WHERE id=NEW.credit_of_id AND hospital_id=p.hospital_id AND proposal_id=p.id
                  AND credit_of_id IS NULL AND source_date<=NEW.source_date))
           ) THEN
            RAISE EXCEPTION 'Tax evidence requires an authorized release or original snapshot';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_event_insert BEFORE INSERT ON finance_financepolicyevent
FOR EACH ROW EXECUTE FUNCTION fin_guard_policy_append();
CREATE TRIGGER fin_snapshot_insert BEFORE INSERT ON finance_financetaxsnapshot
FOR EACH ROW EXECUTE FUNCTION fin_guard_policy_append();
"""


class Migration(migrations.Migration):
    dependencies = [("finance", "0036_policy_history")]
    operations = [
        migrations.RunSQL(
            SQL,
            """
        DROP TRIGGER fin_event_insert ON finance_financepolicyevent;
        DROP TRIGGER fin_snapshot_insert ON finance_financetaxsnapshot;
        DROP FUNCTION fin_guard_policy_append();
    """,
        )
    ]
