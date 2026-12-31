# PAY — Payments Complete Audit

**Audit Date:** 2026-12-31  
**Current Branch / HEAD:** `integration/full-stack-44-modules` / `54b9d0ec631796d08009ec47ab6b84cb6680440e` (+ uncommitted P0 fix for PAY-015)  
**Latest Finance Branch (Inspected):** `origin/feature/finance-hrms-integration` / `ac71863` (PAY-015 still unfixed on `ac71863`)  
**Total SRS Requirements:** 17 (`PAY-001` .. `PAY-017`)  
**Strict Completion %:** **0.0% (0 / 17)**  
**Source-Complete (Verification Pending):** **52.9% (9 / 17)**  

| Status | Count |
|---|---:|
| FULLY IMPLEMENTED | 0 |
| VERIFICATION PENDING | 9 |
| PARTIALLY IMPLEMENTED | 4 |
| NOT IMPLEMENTED | 3 |
| BLOCKED — POLICY / AUTHORITY APPROVAL | 0 |
| BLOCKED — EXTERNAL DEPENDENCY | 1 |

---

## Module Architecture Summary
- **Backend (`backend/apps/payments/`):** `Payment` and `Refund` (`NonDeletablePaymentManager`), 3 migrations (`0001`–`0003`), 10 endpoints under `/api/v1/payments/`, ReportLab receipt & refund acknowledgement PDFs (`pdf.py`).
- **Frontend (`frontend/src/features/payments/`):** `PaymentShared.tsx`, `paymentUtils.ts`, `api.ts` (embedded in `BillingWorkspace.tsx`; also houses FIN workspaces).
- **Tests (Declared, Not Executed at `54b9d0e`):** Backend 12 (`tests.py`: 6, `test_a4_refunds.py`: 6); Frontend 0 dedicated `Payment*.test.tsx` files (tested via `BillingWorkspace.test.tsx`). `py_compile` passed.

---

## Requirement-by-Requirement Audit (17 Requirements)

| Requirement ID | SRS Functionality | Expected Functionality | Backend Implementation | Frontend Implementation | Database Support | Integration | Authorization | Implementation Status | Test Evidence | Remaining Gaps | Priority |
|---|---|---|---|---|---|---|---|---|---|---|---|
| PAY-001 | Payment Collection | Record payments against finalized invoices with idempotency | `PaymentListCreateView` (`/api/v1/payments/`), `record_payment` | `BillingWorkspace.tsx`, `PaymentShared.tsx` | `payments` (`0001`–`0003`) | `apps.billing`, `Idempotency-Key` | `FR-PAY:payment:create` (`R-10`) | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime DB & idempotency tests | P0 |
| PAY-002 | Cash Payment Mode | Collect cash payments without external reference | `PaymentMethod.CASH` | `BillingWorkspace.tsx` | `payments.payment_method` | `apps.billing` | `FR-PAY:payment:create` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime cash collection tests | P1 |
| PAY-003 | UPI & Card Payment Modes | Collect UPI/card payments with mandatory transaction reference | `PaymentMethod.UPI/CARD`, `ck_payment_noncash_ref_required` | `BillingWorkspace.tsx`, `paymentUtils.ts` | DB check constraint (`0001`) | `apps.billing` | `FR-PAY:payment:create` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime non-cash constraint tests | P1 |
| PAY-004 | Bank Transfer & Cheque Modes | Collect bank transfer & cheque payments | `PaymentMethod.BANK_TRANSFER/CHEQUE` (migration `0003`) | **Missing** (`api.ts` & `paymentUtils.ts` only allow `cash\|card\|upi`) | Migration `0003` | `apps.billing` | `FR-PAY:payment:create` | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | Frontend `api.ts`/`paymentUtils.ts`/UI omit `bank_transfer` & `cheque` | P1 |
| PAY-005 | Insurance Settlement Payments | Account for insurer settlements against invoice balance | `record_payment` checks `settled_invoice_credit` | `BillingWorkspace.tsx` | `payments` | `apps.insurance.contracts` | `FR-PAY:payment:view` | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | Full end-to-end insurer remittance-to-payment reconciliation unverified | P1 |
| PAY-006 | Partial & Full Payments | Support partial installments & reject overpayment | `record_payment` (`PAYMENT_EXCEEDS_OUTSTANDING`) | `BillingWorkspace.tsx` | `payments` | Updates `Invoice.status` (`part_paid`/`paid`) | `FR-PAY:payment:create` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime concurrency & balance lock tests | P0 |
| PAY-007 | Multiple Split Payment Methods | Pay one invoice using multiple modes in a single checkout | **Not Implemented** (single `payment_method` per `Payment`) | **None** | Single column `payment_method` | N/A | N/A | **NOT IMPLEMENTED** | None | No multi-tender split-payment API or UI | P2 |
| PAY-008 | Advance Receipts & Deposit Wallet | Collect patient advances prior to invoice finalization | **Not Implemented** (`Payment.invoice` is non-null FK) | **None** | `invoice` FK required | `BIL-016` | N/A | **NOT IMPLEMENTED** | None | No patient deposit/advance wallet model or API | P1 |
| PAY-009 | Payment References & Receipt PDF | Allocate unique receipt numbers & render PDF receipt | `PaymentReceiptPdfView` (`/payments/<id>/receipt/pdf/`), `pdf.py` | `PaymentShared.tsx` | `payments.receipt_number` | `administration.DocumentNumberSequence` | `FR-PAY:payment:view` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime PDF rendering & sequence tests | P2 |
| PAY-010 | Invoice Allocation & Balance Updates | Atomically update `Invoice.balance_due` & snapshots | `record_payment` (`_lock_invoice_payments_and_refunds`) | `BillingWorkspace.tsx` | `invoice_balance_before/after` | `apps.billing` | `FR-PAY:payment:create` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime row-lock & balance parity tests | P0 |
| PAY-011 | Refund Request & Maker-Checker Approval | Request (`R-10`) & approve/reject (`R-11`) refunds with SoD | `RefundListCreateView`, `RefundApproveView`, `RefundRejectView` | `PaymentShared.tsx` | `refunds`, `ck_refund_approver_not_requester` | `apps.audit` | `FR-PAY:refund:create/approve/reject` | **VERIFICATION PENDING** | `test_a4_refunds.py` (6, declared) | Runtime SoD & role denial tests | P0 |
| PAY-012 | Refund Completion & Acknowledgement PDF | Complete approved refund, reopen invoice balance & render PDF | `RefundCompleteView`, `RefundAcknowledgementPdfView` | `PaymentShared.tsx` | `refunds.status = completed` | Reopens `Invoice.balance_due` | `FR-PAY:refund:update/view` | **VERIFICATION PENDING** | `test_a4_refunds.py` (declared) | Runtime refund completion & PDF tests | P1 |
| PAY-013 | Payment Reversals | Reverse erroneous payment entry without refund workflow | **Not Implemented** (only `PaymentStatus.REVERSED` enum) | **None** | `PaymentStatus.REVERSED` enum | None | N/A | **NOT IMPLEMENTED** | None | No payment reversal service, endpoint, or UI | P1 |
| PAY-014 | Cash Counter & Daily Collections Summary | Shift-based cash drawer close & daily collection summary | `CollectionsSummaryView` (`/collections/summary/`) | `PaymentCollectionsSummaryGrid` | Aggregates `payments` & `refunds` | IST date window | `FR-PAY:payment:view` | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | No cashier shift/drawer open-close or denomination count | P2 |
| PAY-015 | Multi-Hospital Isolation on Payment Lists | Enforce active `hospital_id` filter on payment/refund lists & details | `PaymentListCreateView`, `PaymentDetailView`, `PaymentReceiptPdfView`, `RefundListCreateView`, `RefundDetailView`, `RefundAcknowledgementPdfView` filter by `request_hospital_id(request)` | `PaymentShared.tsx` | `Invoice.hospital` | `apps.iam` | `FR-PAY:payment/refund:view` | **VERIFICATION PENDING** | `test_payment_and_refund_lists_are_scoped_to_active_hospital` (declared, not run) | Runtime cross-hospital DB tests (must also port to `ac71863`) | P1 |
| PAY-016 | Online Payment Gateway Integration | Automated online payment checkout & webhook callbacks | **Not Implemented** (manual counter recording only) | **None** | None | External gateway | N/A | **BLOCKED — EXTERNAL DEPENDENCY** | None | Gateway vendor contract, credentials & webhook spec unavailable | P3 |
| PAY-017 | Payment-to-Finance GL Integration | Post payment/refund accounting events to `FR-FIN` | Realtime/notifications only (`pay.payment_recorded`) | None | None | `apps.finance` has no PAY consumer | N/A | **PARTIALLY IMPLEMENTED** | None | No durable PAY→FIN outbox consumer or approved mapping | P1 |
