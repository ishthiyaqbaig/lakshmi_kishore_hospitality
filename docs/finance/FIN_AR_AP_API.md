# FIN Phase 3 API reference

All routes below `/api/v1/finance/subledger/` require an authenticated Finance workspace grant and resolve the active hospital from the request. Responses use the standard API success envelope. No Billing or Procurement write API is called.

| Method | Resource | Behavior |
|---|---|---|
| GET/POST | `ar/accounts/` | List debtors or create a debtor (`code`, `name`, optional contact fields). |
| GET | `ar/accounts/{id}/` | Hospital-scoped debtor detail. |
| GET | `ar/invoices/` | Paginated invoice list. Filters: `party_id`, `status`, `from_date`, `to_date`. |
| POST | `ar/invoices/` | Create draft receivable with `party_id`, invoice fields, `amount`, and required `lines[]` (`description`, `quantity`, `unit_price`). Rounded line totals must equal amount. |
| GET | `ar/invoices/{id}/` | Invoice, lines, allocations, and append-only audit history. |
| POST | `ar/approve/`, `ar/post/`, `ar/cancel/` | Approve draft with `invoice_id` and required `reason`, post through explicit mapping, or cancel an unposted invoice using `invoice_id` and a reason. Creator cannot approve or post their own invoice. Posted cancellation is rejected pending an accounting reversal workflow. |
| GET | `ap/suppliers/` | List active hospital or global Procurement suppliers. |
| GET | `ap/suppliers/{id}/` | Hospital-scoped supplier profile detail. |
| GET | `ap/invoices/` | Paginated invoice list. Filters: `party_id`, `status`, `from_date`, `to_date`. |
| POST | `ap/invoices/` | Create draft payable with the same invoice fields and required line items; supplier is `party_id`. |
| GET | `ap/procurement-handoffs/` | List verified pending Procurement handoffs not yet imported into Finance. |
| POST | `ap/import-procurement/` | Import `handoff_id` as a Finance AP draft. Uses supplier payment terms, or requires an explicit `due_date` when terms are unset. Carries gross, return credits and net payable in the draft description/source audit. |
| GET | `ap/invoices/{id}/` | Invoice, lines, allocations, and append-only audit history. |
| POST | `ap/submit/`, `ap/approve/`, `ap/reject/`, `ap/post/`, `ap/cancel/` | Submit draft; approve with required reason; reject with required reason; post approved invoice; or cancel unposted invoice with reason. |
| POST | `ar/allocate/`, `ap/allocate/` | Allocate a posted receipt/payment voucher using `voucher_id`, `invoice_id`, `amount`, and required UUID `idempotency_key`. Voucher type, hospital, single-party rule, and mapped control account must match. |
| POST | `allocations/reverse/` | Reverse an active allocation with `allocation_id` and required reason. The voucher journal remains posted; unallocated control-account credit/debit is included in reconciliation. |
| GET | `ar/ageing/`, `ap/ageing/`, `reports/?side=receivable|payable` | Paginated outstanding reports; filters include `as_of_date`, `from_date`, `to_date`, `party_id`, and `status`. `age_buckets=30,60,90` configures three increasing limits; `group_by=party` returns party totals. |
| GET | `ar/statements/{party_id}/`, `ap/statements/{party_id}/` | Paginated customer/supplier statement with opening and closing balances in response metadata; supports `from_date` and `to_date`. |
| GET | `ar/allocations/`, `ap/allocations/` | Paginated allocation history, including reversal state and reason; filters include `invoice_id`, `party_id`, and dates. |
| GET | `ar/unallocated/`, `ap/unallocated/` | Paginated unallocated posted receipt/payment vouchers. |
| GET | `ar/reconciliation/`, `ap/reconciliation/` | Compares configured control account GL balance with open invoice balances net of unapplied control-account vouchers as of `as_of_date`. |

Every request requires an authenticated Finance workspace grant and a route-specific backend permission: `debtor_account:view/create`; `ar_invoice:view/create/approve/release/cancel`; `ap_invoice:view/create/submit/approve/reject/release/cancel`; `supplier_invoice:view`; `receipt_allocation:allocate`; `payment_allocation:allocate`; `subledger_allocation:reverse`; and `report:view` for statements, ageing, allocation history, unallocated vouchers and reconciliation. The local demo initializer assigns these grants to its dedicated `R-FIN-LOCAL-DEMO` role, not the shared Accountant role. The demo initializer was not rerun during this verification. Same-key allocation retries return the prior result; reusing a key with different input is rejected. Invoice line validation is Finance-side and does not perform Procurement matching or tax calculation.

Known limitations: no secure file upload/document retention implementation, no tax, no draft invoice update or line editing after creation, no posted invoice cancellation/credit-note workflow, and no durable Billing AR event consumer. Procurement supplier master remains source-owned. Imported Procurement AP posting fails closed until `procurement.approved_finance_contract` is active and approved; the Finance journal and Procurement acknowledgment share a transaction.
