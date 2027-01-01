# FIN-022 policy governance guide

In Finance Policies, submit a proposal for independent review. A reviewer can request clarification with a reason. Submit corrections as a new version under the same category and name. Use an independently authorized Finance owner for approval, plus legal review for tax. A user with documented activation authority can activate or revoke a release. Revocation retains the complete approval trail.

**Hospital status:** BLOCKED — PENDING FINANCE OWNER APPROVAL.

After submitting a proposal, the maker can use **Assign reviewer** with the user ID of an active reviewer who has documented hospital authority for that category. Each assignment remains in the audit trail. Reassignment is possible until review starts. The assigned reviewer still needs Finance workspace permission when taking the decision.

To configure a delegated operational approval, the released approval policy's delegation field must name the delegate user UUID. The hospital's documented limit bindings must identify the principal in the delegate's `delegated_by` field. Both bindings must match the same released policy and be current. The effective limit is the lower of the two limits. Chained delegation is denied.

AR and AP posting audit entries include the mapping policy ID and version used for posting.

Use **Prepare replacement version** on an existing policy to copy its terms into the proposal form. Enter a fresh approval reference and review the dates before saving. The API creates a new draft and retains the previous version and its decisions.

For supplier invoice posting, release a hospital-scoped account mapping policy for `FR-FIN / ap_invoice` through independent review, owner approval and activation. The operational posting mapping must match the released debit and credit account codes and the release must cover the invoice date. The sandbox regression demonstrates both rejection before release and successful posting with a Procurement acknowledgement after release.
