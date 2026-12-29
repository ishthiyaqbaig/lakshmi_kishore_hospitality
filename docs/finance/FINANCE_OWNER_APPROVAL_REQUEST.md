# Finance owner approval request

**Status:** Awaiting explicit written approval from the authorized hospital Finance owner.\
**No policy decision is approved by this document.**

## FIN-022

| Field | Request |
|---|---|
| Requirement | FIN-022 |
| SRS description | “Finance rules and approval policy” (BLOCKED), per the current 24-item checklist supplied for this work. |
| Current implementation | Finance has configurable permission checks, maker-checker workflows, period controls, journal balancing, account mappings, and reports in source. Source code does not supply the hospital’s approved accounting rules, limits, account mappings, or role grants. |
| Missing decision | Approve or reject the hospital Finance policy package: account taxonomy and classifications, debit/credit treatment, posting mappings, tax treatment, cash-flow classification, period-close/reopen rules, and the Finance/IAM approval matrix with limits and separation of duties. Identify effective dates and controlled policy references. |
| Business impact | Official mapped posting, tax reports, cash-flow classification, and write/approval workflows cannot be accepted as hospital-authorized. Reports may be incomplete without approved configuration and posted data. |
| Required approver | Authorized hospital Finance owner/controller; the approver's name and delegation evidence are not identified in the repository. IAM and relevant source-module owners must approve their respective role and integration portions. |
| Supporting evidence | `docs/finance/FIN_POLICY_APPROVAL_REGISTER.md`, `docs/finance/FIN_POLICY_DEPENDENCIES.md`, `docs/finance/FIN_INTEGRATION_CONTRACT_REGISTER.md`, Finance models/services/views, and the local validation report. |
| Status | **Blocked — awaiting explicit owner approval.** |

## Approval questions to return

1. Which controlled chart of accounts, account codes, account classes, and normal-balance rules apply?
2. Which source events may post, and what exact debit/credit accounts, effective dates, reversals, and reconciliation references apply to each?
3. What tax jurisdiction, categories, rates, applicability, calculation basis, effective dates, and accounting treatment are approved?
4. Which accounts and movements map to operating, investing, and financing cash flows, and how are transfers/opening and closing cash treated?
5. Which roles may create, edit, submit, approve, post, reverse, reconcile, close, and reopen? What monetary limits and maker-checker constraints apply?
6. What period-close checklist and reopen criteria are authorized?
7. Is the 24-item checklist's FIN-022 label authoritative? Existing repository matrices use a different 30-item numbering scheme, where “FIN-22” refers to Billing integration. Confirm the canonical SRS revision and requirement mapping.

Approval should name the approver, role/delegation, policy/document reference, decision, conditions, and effective date. Until recorded, policy-dependent behavior remains inactive or fail-closed.
