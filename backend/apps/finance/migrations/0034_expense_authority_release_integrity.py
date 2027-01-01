"""Bind new approval authorities to a reviewed nomination and immutable release."""

from django.db import migrations

SQL = """
CREATE FUNCTION fin_check_authority_release() RETURNS trigger AS $$
DECLARE
    token text := current_setting('nextcare.finance.expense_authority_request', true);
BEGIN
    IF TG_OP = 'DELETE' OR TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'Expense release history cannot be changed or deleted';
    END IF;
    IF TG_TABLE_NAME = 'fin_expense_approval_authorities' THEN
        IF NOT EXISTS (
            SELECT 1 FROM fin_expense_authority_requests r
            JOIN fin_expense_authority_reviews v ON v.request_id = r.id
            WHERE r.id::text = token AND r.action = 'nominate' AND r.authority_id IS NULL
            AND r.status = 'approved' AND v.decision = 'approved'
            AND v.reviewer_id = r.reviewed_by_id AND v.reviewer_id NOT IN (r.approver_id,r.requested_by_id)
            AND NEW.created_by_id NOT IN (r.approver_id,r.requested_by_id)
            AND NEW.hospital_id = r.hospital_id AND NEW.approver_id = r.approver_id
            AND NEW.department_id IS NOT DISTINCT FROM r.department_id
            AND NEW.stage = r.stage AND NEW.maximum_amount = r.maximum_amount AND NEW.is_active
            AND NOT EXISTS (SELECT 1 FROM finance_financeauthorityapplication a WHERE a.request_id = r.id)
        ) THEN
            RAISE EXCEPTION 'New expense authority requires a reviewed nomination';
        END IF;
    ELSE
        IF token IS DISTINCT FROM NEW.request_id::text OR btrim(NEW.approval_reference) = ''
           OR NEW.effective_from > clock_timestamp() OR NEW.effective_until <= clock_timestamp()
           OR NOT EXISTS (
            SELECT 1 FROM fin_expense_authority_requests r
            JOIN fin_expense_authority_reviews v ON v.request_id = r.id
            JOIN fin_expense_approval_authorities a ON a.id = NEW.authority_id
            WHERE r.id = NEW.request_id AND r.status = 'approved' AND v.decision = 'approved'
            AND v.reviewer_id = r.reviewed_by_id AND v.reviewer_id NOT IN (r.approver_id,r.requested_by_id)
            AND NEW.created_by_id NOT IN (r.approver_id,r.requested_by_id)
            AND a.hospital_id = r.hospital_id AND a.approver_id = r.approver_id
            AND a.department_id IS NOT DISTINCT FROM r.department_id
            AND a.stage = r.stage AND a.maximum_amount = r.maximum_amount
            AND ((r.action = 'nominate' AND r.authority_id IS NULL AND a.is_active)
                OR (r.authority_id = a.id AND (r.action = 'change_limit'
                    OR (r.action = 'reactivate' AND a.is_active)
                    OR (r.action = 'revoke' AND NOT a.is_active))))
        ) THEN
            RAISE EXCEPTION 'Expense authority release does not match its approved request';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fin_expense_nomination_guard BEFORE INSERT OR DELETE
ON fin_expense_approval_authorities FOR EACH ROW EXECUTE FUNCTION fin_check_authority_release();
CREATE TRIGGER fin_expense_application_guard BEFORE INSERT OR UPDATE OR DELETE
ON finance_financeauthorityapplication FOR EACH ROW EXECUTE FUNCTION fin_check_authority_release();

CREATE FUNCTION fin_require_nomination_record() RETURNS trigger AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM finance_financeauthorityapplication a
        JOIN fin_expense_authority_requests r ON r.id = a.request_id
        WHERE a.authority_id = NEW.id AND r.action = 'nominate'
    ) THEN
        RAISE EXCEPTION 'New expense authority lacks a release record';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE CONSTRAINT TRIGGER fin_expense_nomination_record AFTER INSERT
ON fin_expense_approval_authorities DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION fin_require_nomination_record();
"""

REVERSE = """
DROP TRIGGER fin_expense_nomination_record ON fin_expense_approval_authorities;
DROP FUNCTION fin_require_nomination_record();
DROP TRIGGER fin_expense_application_guard ON finance_financeauthorityapplication;
DROP TRIGGER fin_expense_nomination_guard ON fin_expense_approval_authorities;
DROP FUNCTION fin_check_authority_release();
"""


class Migration(migrations.Migration):
    dependencies = [("finance", "0033_payable_support_controls")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
