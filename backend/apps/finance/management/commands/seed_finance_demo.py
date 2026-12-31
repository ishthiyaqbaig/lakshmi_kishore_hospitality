import os
import secrets
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.administration.models import HospitalProfile
from apps.common.audit import record_audit_event
from apps.iam.models import (
    AccountState,
    IdentityType,
    Permission,
    PermissionAction,
    Role,
    RolePermission,
    ScopeType,
    User,
    UserRole,
    Workspace,
    WorkspaceGrant,
)

from ...models import (
    AccountType,
    DebtorAccount,
    FinanceAccount,
    FinancePostingMapping,
    FinanceVoucher,
    FinancialPeriod,
    JournalEntry,
    PayableInvoice,
    ReceivableInvoice,
    SubledgerAllocation,
    SubledgerStatus,
)
from ...services import (
    approve_journal_entry,
    create_finance_voucher,
    create_journal_entry,
    decide_finance_voucher,
    post_finance_voucher,
    post_journal_entry,
    submit_finance_voucher,
    submit_journal_entry,
)

HOSPITAL_CODE = "LKSH-FIN-DEMO"
USERNAME = "demo.finance.local"
CHECKER_USERNAME = "demo.finance.checker.local"
POSTER_USERNAME = "demo.finance.poster.local"
ROLE_CODE = "R-FIN-LOCAL-DEMO"
WORKSPACE_SLUG = "finance"
DB_NAME = "nextcare_fin_demo"


class Command(BaseCommand):
    help = "Add missing synthetic FIN records in the isolated local FIN demo database."

    def add_arguments(self, parser):
        parser.add_argument(
            "--rotate-password",
            action="store_true",
            help="Generate and print a new local demo password for this user.",
        )

    def _assert_safe_environment(self):
        database = settings.DATABASES["default"]
        if not settings.DEBUG:
            raise CommandError("FIN demo initialization requires DEBUG=True.")
        if os.environ.get("NEXTCARE_ENABLE_FIN_DEMO", "").lower() != "true":
            raise CommandError(
                "Set NEXTCARE_ENABLE_FIN_DEMO=true to opt in to FIN demo initialization."
            )
        if os.environ.get("NEXTCARE_ENVIRONMENT", "").lower() == "production":
            raise CommandError("FIN demo initialization is disabled in production.")
        if (
            database.get("NAME") != DB_NAME
            or database.get("HOST") not in {"127.0.0.1", "localhost"}
            or str(database.get("PORT")) != "55434"
        ):
            raise CommandError(
                "FIN demo initialization is restricted to nextcare_fin_demo on loopback port 55434."
            )

    def _ensure_demo_allocation(self, *, hospital, invoice, voucher, side, amount, user):
        invoice_field = (
            "receivable_invoice" if side == "receivable" else "payable_invoice"
        )
        party_field = (
            "receivable_invoice__debtor_id"
            if side == "receivable"
            else "payable_invoice__supplier_id"
        )
        party_id = invoice.debtor_id if side == "receivable" else invoice.supplier_id
        existing = SubledgerAllocation.objects.filter(
            hospital=hospital,
            side=side,
            voucher=voucher,
            **{invoice_field: invoice},
        ).first()
        if existing:
            if existing.amount != amount:
                raise CommandError(
                    "An existing FIN demo allocation differs from the fixture; refusing to overwrite it."
                )
            # A reversed historical allocation must not be recreated on a rerun.
            return existing

        active_voucher_allocations = SubledgerAllocation.objects.filter(
            hospital=hospital, voucher=voucher, reversed_at__isnull=True
        )
        active_invoice_allocations = SubledgerAllocation.objects.filter(
            hospital=hospital,
            side=side,
            **{invoice_field: invoice, "reversed_at__isnull": True},
        )
        if active_voucher_allocations.exclude(**{party_field: party_id}).exists():
            raise CommandError(
                "A FIN demo voucher is already allocated to another party; refusing cross-party allocation."
            )
        voucher_used = active_voucher_allocations.aggregate(total=Sum("amount"))[
            "total"
        ] or Decimal("0.00")
        invoice_used = active_invoice_allocations.aggregate(total=Sum("amount"))[
            "total"
        ] or Decimal("0.00")
        if amount > voucher.amount - voucher_used or amount > invoice.amount - invoice_used:
            raise CommandError(
                "A FIN demo allocation would exceed the voucher or invoice balance; refusing to seed it."
            )

        allocation = SubledgerAllocation.objects.create(
            hospital=hospital,
            side=side,
            voucher=voucher,
            **{invoice_field: invoice},
            amount=amount,
            idempotency_key=uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"nextcare:fin-demo:{side}:{voucher.id}:{invoice.id}",
            ),
            created_by_id=user.id,
            updated_by_id=user.id,
        )
        record_audit_event(
            actor_user=user,
            actor_role_code=ROLE_CODE,
            action=f"finance.{side}.allocation_created",
            module_code="FR-FIN",
            resource_type="SubledgerAllocation",
            resource_id=allocation.id,
            after_snapshot={
                "voucher_id": str(voucher.id),
                "invoice_id": str(invoice.id),
                "amount": str(amount),
                "source": "FIN demo initializer",
            },
        )
        return allocation

    @transaction.atomic
    def handle(self, *args, **options):
        self._assert_safe_environment()
        hospital, _ = HospitalProfile.objects.get_or_create(
            hospital_code=HOSPITAL_CODE,
            defaults={
                "hospital_name": "Lakshmi Kishore Super Speciality Hospital â€“ DEMO",
                "registration_number": "DEMO / SYNTHETIC DATA â€“ NOT REAL HOSPITAL RECORDS",
                "currency_code": "INR",
                "timezone_name": "Asia/Kolkata",
                "is_active": True,
            },
        )
        if (
            hospital.hospital_name != "Lakshmi Kishore Super Speciality Hospital â€“ DEMO"
            or hospital.registration_number
            != "DEMO / SYNTHETIC DATA â€“ NOT REAL HOSPITAL RECORDS"
        ):
            raise CommandError(
                "The FIN demo hospital code exists with different identity data; refusing to seed or reset it."
            )

        user, user_created = User.objects.get_or_create(
            username=USERNAME,
            defaults={
                "first_name": "Local Finance",
                "last_name": "Demo",
                "identity_type": IdentityType.STAFF,
                "account_state": AccountState.ACTIVE,
                "is_active": True,
                "is_staff": False,
                "is_superuser": False,
            },
        )
        if (
            user.is_superuser
            or user.is_staff
            or user.identity_type != IdentityType.STAFF
        ):
            raise CommandError(
                "The local Finance demo username conflicts with a privileged or non-staff account."
            )
        reviewer, reviewer_created = User.objects.get_or_create(
            username=f"{USERNAME}.reviewer",
            defaults={
                "first_name": "Local Finance",
                "last_name": "Reviewer",
                "identity_type": IdentityType.STAFF,
                "account_state": AccountState.ACTIVE,
                "is_active": True,
                "is_staff": False,
                "is_superuser": False,
            },
        )
        if reviewer_created:
            reviewer.set_password(secrets.token_urlsafe(24))
            reviewer.save(update_fields=["password"])
        if reviewer.id == user.id or reviewer.is_superuser or reviewer.is_staff:
            raise CommandError("Local Finance demo reviewer must be a separate non-privileged staff account.")
        generated_password = None
        if user_created or options["rotate_password"]:
            generated_password = secrets.token_urlsafe(24)
            user.set_password(generated_password)
            user.save(update_fields=["password"])
        elif not user.has_usable_password():
            raise CommandError(
                "The local Finance demo user has no usable password. Rerun with --rotate-password."
            )

        checker, checker_created = User.objects.get_or_create(
            username=CHECKER_USERNAME,
            defaults={
                "first_name": "Local Finance",
                "last_name": "Checker",
                "identity_type": IdentityType.STAFF,
                "account_state": AccountState.ACTIVE,
                "is_active": True,
                "is_staff": False,
                "is_superuser": False,
            },
        )
        if (
            checker.is_superuser
            or checker.is_staff
            or checker.identity_type != IdentityType.STAFF
        ):
            raise CommandError(
                "The local Finance checker username conflicts with a privileged or non-staff account."
            )
        generated_checker_password = None
        if checker_created or options["rotate_password"]:
            generated_checker_password = secrets.token_urlsafe(24)
            checker.set_password(generated_checker_password)
            checker.save(update_fields=["password"])
        elif not checker.has_usable_password():
            raise CommandError(
                "The local Finance checker has no usable password. Rerun with --rotate-password."
            )

        poster, poster_created = User.objects.get_or_create(
            username=POSTER_USERNAME,
            defaults={
                "first_name": "Local Finance",
                "last_name": "Poster",
                "identity_type": IdentityType.STAFF,
                "account_state": AccountState.ACTIVE,
                "is_active": True,
                "is_staff": False,
                "is_superuser": False,
            },
        )
        if poster.is_superuser or poster.is_staff or poster.identity_type != IdentityType.STAFF:
            raise CommandError(
                "The local Finance poster username conflicts with a privileged or non-staff account."
            )
        generated_poster_password = None
        if poster_created or options["rotate_password"]:
            generated_poster_password = secrets.token_urlsafe(24)
            poster.set_password(generated_poster_password)
            poster.save(update_fields=["password"])
        elif not poster.has_usable_password():
            raise CommandError(
                "The local Finance poster has no usable password. Rerun with --rotate-password."
            )

        role, _ = Role.objects.get_or_create(
            code=ROLE_CODE,
            defaults={
                "name": "Finance Local Demo",
                "description": "Finance permissions restricted to the local synthetic FIN demo account.",
                "is_system_role": True,
                "is_active": True,
            },
        )
        finance_resources = (
            "account",
            "period",
            "journal_entry",
            "voucher",
            "debtor_account",
            "ar_invoice",
            "ap_invoice",
            "supplier_invoice",
            "receipt_allocation",
            "payment_allocation",
            "subledger_allocation",
            "bank_account",
            "bank_statement",
            "cost_centre",
            "expense_category",
            "expense_evidence_policy",
            "expense_approval_authority",
            "expense_approval",
            "expense_evidence_exception",
            "expense_evidence",
            "journal_attachment",
            "petty_cash_fund",
            "petty_cash_custodian",
            "petty_cash_transaction",
            "petty_cash_reconciliation",
            "report",
        )
        permission_specs = tuple(
            ("FR-FIN", resource, action)
            for resource in finance_resources
            for action in PermissionAction
        ) + (
            # Existing Accountant (R-11) grants this same narrow payments/refund
            # access for the payment activity already shown in FinanceWorkspace.
            ("FR-PAY", "payment", PermissionAction.VIEW),
            ("FR-PAY", "refund", PermissionAction.VIEW),
            ("FR-PAY", "refund", PermissionAction.APPROVE),
            ("FR-PAY", "refund", PermissionAction.REJECT),
        )
        for module_code, resource, action in permission_specs:
            permission, _ = Permission.objects.get_or_create(
                module_code=module_code,
                resource_code=resource,
                action=action,
            )
            RolePermission.objects.get_or_create(
                role=role,
                permission=permission,
                scope_type=ScopeType.HOSPITAL,
            )

        now = timezone.now()
        assignment, _ = UserRole.objects.get_or_create(
            user=user,
            role=role,
            defaults={"valid_from": now, "assigned_by": user, "is_active": True},
        )
        checker_assignment, _ = UserRole.objects.get_or_create(
            user=checker,
            role=role,
            defaults={"valid_from": now, "assigned_by": user, "is_active": True},
        )
        poster_assignment, _ = UserRole.objects.get_or_create(
            user=poster,
            role=role,
            defaults={"valid_from": now, "assigned_by": user, "is_active": True},
        )
        workspace, _ = Workspace.objects.get_or_create(
            slug=WORKSPACE_SLUG,
            defaults={"portal_index": 16, "name": "Finance", "is_enabled": True},
        )
        if not workspace.is_enabled:
            raise CommandError(
                "The Finance workspace is disabled; refusing to change IAM configuration."
            )
        WorkspaceGrant.objects.get_or_create(
            user_role=assignment,
            workspace=workspace,
            revoked_at__isnull=True,
            defaults={"valid_from": now, "approved_by": user},
        )
        WorkspaceGrant.objects.get_or_create(
            user_role=poster_assignment,
            workspace=workspace,
            revoked_at__isnull=True,
            defaults={"valid_from": now, "approved_by": user},
        )
        WorkspaceGrant.objects.get_or_create(
            user_role=checker_assignment,
            workspace=workspace,
            revoked_at__isnull=True,
            defaults={"valid_from": now, "approved_by": user},
        )
        # Keep existing role assignments unchanged. Finance-specific grants live
        # only on the dedicated local demo role above.

        account_specs = (
            ("DEMO-CASH", "DEMO Â· Cash", AccountType.ASSET),
            ("DEMO-BANK", "DEMO Â· Bank", AccountType.ASSET),
            ("DEMO-AR", "DEMO Â· Patient receivables", AccountType.ASSET),
            ("DEMO-SUP-ADV", "DEMO Â· Supplier advances", AccountType.ASSET),
            ("DEMO-AP", "DEMO Â· Supplier payables", AccountType.LIABILITY),
            ("DEMO-CUST-ADV", "DEMO Â· Customer advances", AccountType.LIABILITY),
            ("DEMO-EQUITY", "DEMO Â· Illustrative opening equity", AccountType.EQUITY),
            ("DEMO-REV", "DEMO Â· Illustrative service revenue", AccountType.REVENUE),
            ("DEMO-SALARY", "DEMO Â· Illustrative salary expense", AccountType.EXPENSE),
            (
                "DEMO-SALARY-AP",
                "DEMO Â· Illustrative salary payable",
                AccountType.LIABILITY,
            ),
            (
                "DEMO-ADMIN",
                "DEMO Â· Illustrative administrative expense",
                AccountType.EXPENSE,
            ),
        )
        accounts = {}
        for code, name, account_type in account_specs:
            accounts[code], _ = FinanceAccount.objects.get_or_create(
                hospital=hospital,
                code=code,
                defaults={
                    "name": name,
                    "account_type": account_type,
                    "is_postable": True,
                },
            )

        current_year = timezone.localdate().year
        period, _ = FinancialPeriod.objects.get_or_create(
            hospital=hospital,
            name=f"DEMO {current_year} illustrative open period",
            defaults={
                "starts_on": date(current_year, 1, 1),
                "ends_on": date(current_year, 12, 31),
                "status": "open",
            },
        )
        FinancialPeriod.objects.get_or_create(
            hospital=hospital,
            name=f"DEMO {current_year - 1} illustrative closed period",
            defaults={
                "starts_on": date(current_year - 1, 1, 1),
                "ends_on": date(current_year - 1, 12, 31),
                "status": "closed",
                "closed_at": timezone.make_aware(
                    datetime.combine(date(current_year - 1, 12, 31), time.max)
                ),
                "closed_by_id": user.id,
            },
        )
        transactions = (
            (
                "DEMO-OPENING",
                "Illustrative capital funding â€“ synthetic demo only",
                "DEMO-CASH",
                "DEMO-EQUITY",
                Decimal("500000.00"),
            ),
            (
                "DEMO-SERVICE-001",
                "Illustrative service revenue â€“ synthetic demo only",
                "DEMO-AR",
                "DEMO-REV",
                Decimal("125000.00"),
            ),
            (
                "DEMO-RECEIPT-001",
                "Illustrative partial receipt â€“ synthetic demo only",
                "DEMO-BANK",
                "DEMO-AR",
                Decimal("50000.00"),
            ),
            (
                "DEMO-EXPENSE-001",
                "Illustrative administrative expense â€“ synthetic demo only",
                "DEMO-ADMIN",
                "DEMO-BANK",
                Decimal("12000.00"),
            ),
            (
                "DEMO-PAYABLE-001",
                "Illustrative supplier payable â€“ synthetic demo only",
                "DEMO-ADMIN",
                "DEMO-AP",
                Decimal("20000.00"),
            ),
            (
                "DEMO-PAYROLL-001",
                "Illustrative salary accrual â€“ synthetic demo only",
                "DEMO-SALARY",
                "DEMO-SALARY-AP",
                Decimal("20000.00"),
            ),
        )
        entry_date = max(period.starts_on, min(timezone.localdate(), period.ends_on))
        for index, (
            reference,
            description,
            debit_code,
            credit_code,
            amount,
        ) in enumerate(transactions, start=1):
            existing = JournalEntry.objects.filter(
                hospital=hospital,
                source_system="FIN-DEMO",
                source_reference=reference,
            ).first()
            if existing is None:
                entry = create_journal_entry(
                    hospital_id=hospital.id,
                    actor=user,
                    request=None,
                    data={
                        "entry_number": f"DEMO-JE-P-{index:04d}",
                        "period_id": period.id,
                        "entry_date": entry_date,
                        "description": description,
                        "source_system": "FIN-DEMO",
                        "source_reference": reference,
                        "lines": [
                            {
                                "account_id": accounts[debit_code].id,
                                "debit": amount,
                                "credit": Decimal("0.00"),
                            },
                            {
                                "account_id": accounts[credit_code].id,
                                "debit": Decimal("0.00"),
                                "credit": amount,
                            },
                        ],
                    },
                )
                entry = submit_journal_entry(
                    hospital_id=hospital.id,
                    entry_id=entry.id,
                    actor=user,
                    request=None,
                )
                entry = approve_journal_entry(
                    hospital_id=hospital.id,
                    entry_id=entry.id,
                    actor=checker,
                    request=None,
                )
                post_journal_entry(
                    hospital_id=hospital.id,
                    entry_id=entry.id,
                    actor=user,
                    request=None,
                )

        draft_ref = "DEMO-DRAFT-001"
        if not JournalEntry.objects.filter(
            hospital=hospital,
            source_system="FIN-DEMO",
            source_reference=draft_ref,
        ).exists():
            create_journal_entry(
                hospital_id=hospital.id,
                actor=user,
                request=None,
                data={
                    "entry_number": "DEMO-JE-D-0001",
                    "period_id": period.id,
                    "entry_date": entry_date,
                    "description": "Illustrative draft journal â€“ synthetic demo only",
                    "source_system": "FIN-DEMO",
                    "source_reference": draft_ref,
                    "lines": [
                        {
                            "account_id": accounts["DEMO-CASH"].id,
                            "debit": Decimal("3000.00"),
                            "credit": Decimal("0.00"),
                        },
                        {
                            "account_id": accounts["DEMO-REV"].id,
                            "debit": Decimal("0.00"),
                            "credit": Decimal("3000.00"),
                        },
                    ],
                },
            )

        voucher_specs = (
            (
                "DEMO-REC-0001",
                "receipt",
                "Synthetic payer",
                "manual demo receipt",
                "DEMO-REC-REF",
                "Illustrative receipt voucher - synthetic demo only",
                Decimal("2500.00"),
                "DEMO-CASH",
                "DEMO-REV",
            ),
            (
                "DEMO-PAY-0001",
                "payment",
                "Synthetic supplier",
                "manual demo payment",
                "DEMO-PAY-REF",
                "Illustrative payment voucher - synthetic demo only",
                Decimal("800.00"),
                "DEMO-ADMIN",
                "DEMO-BANK",
            ),
            (
                "DEMO-CONTRA-0001",
                "contra",
                "",
                "",
                "DEMO-CONTRA-REF",
                "Illustrative contra voucher - synthetic demo only",
                Decimal("1000.00"),
                "DEMO-BANK",
                "DEMO-CASH",
            ),
        )
        for (
            voucher_number,
            voucher_type,
            counterparty,
            payment_mode,
            reference,
            purpose,
            amount,
            debit_code,
            credit_code,
        ) in voucher_specs:
            if FinanceVoucher.objects.filter(
                hospital=hospital, voucher_number=voucher_number
            ).exists():
                continue
            voucher = create_finance_voucher(
                hospital_id=hospital.id,
                actor=user,
                request=None,
                data={
                    "voucher_number": voucher_number,
                    "voucher_type": voucher_type,
                    "voucher_date": entry_date,
                    "period_id": period.id,
                    "counterparty": counterparty,
                    "payment_mode": payment_mode,
                    "reference_number": reference,
                    "purpose": purpose,
                    "amount": amount,
                    "debit_account_id": accounts[debit_code].id,
                    "credit_account_id": accounts[credit_code].id,
                },
            )
            voucher = submit_finance_voucher(
                hospital_id=hospital.id, voucher_id=voucher.id, actor=user, request=None
            )
            decide_finance_voucher(
                hospital_id=hospital.id, voucher_id=voucher.id,
                actor=reviewer, request=None, approved=True,
            )
            post_finance_voucher(
                hospital_id=hospital.id, voucher_id=voucher.id, actor=user, request=None
            )

        # Phase 3 synthetic AR/AP examples; every operation is deterministic and
        # confined by _assert_safe_environment() to the disposable demo database.
        from apps.procurement.models import Supplier

        ar_mapping, _ = FinancePostingMapping.objects.get_or_create(
            hospital=hospital,
            source_system="FR-FIN",
            component="ar_invoice",
            defaults={
                "debit_account": accounts["DEMO-AR"],
                "credit_account": accounts["DEMO-REV"],
                "is_active": True,
            },
        )
        ap_mapping, _ = FinancePostingMapping.objects.get_or_create(
            hospital=hospital,
            source_system="FR-FIN",
            component="ap_invoice",
            defaults={
                "debit_account": accounts["DEMO-ADMIN"],
                "credit_account": accounts["DEMO-AP"],
                "is_active": True,
            },
        )
        if (
            ar_mapping.debit_account_id != accounts["DEMO-AR"].id
            or ar_mapping.credit_account_id != accounts["DEMO-REV"].id
            or not ar_mapping.is_active
            or ap_mapping.debit_account_id != accounts["DEMO-ADMIN"].id
            or ap_mapping.credit_account_id != accounts["DEMO-AP"].id
            or not ap_mapping.is_active
        ):
            raise CommandError(
                "An existing FIN demo posting mapping differs from the illustrative mapping; refusing to overwrite it."
            )
        debtors = []
        for index in range(1, 6):
            debtor, _ = DebtorAccount.objects.get_or_create(
                hospital=hospital,
                code=f"SYN-DEBTOR-{index:02d}",
                defaults={
                    "name": f"Synthetic Demo Customer {index:02d}",
                    "is_active": True,
                },
            )
            debtors.append(debtor)
        suppliers = []
        for index in range(1, 6):
            supplier, _ = Supplier.objects.get_or_create(
                supplier_code=f"SYN-FIN-{index:02d}",
                defaults={
                    "hospital": hospital,
                    "name": f"Synthetic Demo Supplier {index:02d}",
                    "email": f"supplier{index:02d}@demo.invalid",
                    "payment_terms_days": 30,
                    "is_active": True,
                },
            )
            if supplier.hospital_id not in (None, hospital.id):
                raise CommandError(
                    "Synthetic Finance supplier code belongs to another hospital; refusing cross-hospital reuse."
                )
            suppliers.append(supplier)

        ar_states = [
            SubledgerStatus.DRAFT,
            SubledgerStatus.APPROVED,
            SubledgerStatus.POSTED,
            SubledgerStatus.POSTED,
            SubledgerStatus.POSTED,
            SubledgerStatus.POSTED,
            SubledgerStatus.POSTED,
            SubledgerStatus.POSTED,
            SubledgerStatus.APPROVED,
            SubledgerStatus.DRAFT,
        ]
        ap_states = [
            SubledgerStatus.DRAFT,
            SubledgerStatus.SUBMITTED,
            SubledgerStatus.APPROVED,
            SubledgerStatus.POSTED,
            SubledgerStatus.POSTED,
            SubledgerStatus.POSTED,
            SubledgerStatus.REJECTED,
            SubledgerStatus.SUBMITTED,
            SubledgerStatus.APPROVED,
            SubledgerStatus.DRAFT,
        ]
        aging_offsets = (30, 10, -10, -25, -45, -75, -95, -125, -60, 5)
        for index in range(1, 11):
            due_date = max(
                period.starts_on, entry_date + timedelta(days=aging_offsets[index - 1])
            )
            invoice_date = max(period.starts_on, due_date - timedelta(days=30))
            amount = Decimal(f"{index * 250}.00")
            ar, _ = ReceivableInvoice.objects.get_or_create(
                hospital=hospital,
                invoice_number=f"SYN-AR-{index:03d}",
                defaults={
                    "debtor": debtors[(index - 1) % 5],
                    "invoice_date": invoice_date,
                    "due_date": due_date,
                    "description": f"Synthetic demo receivable {index:02d}",
                    "amount": amount,
                    "source_system": "manual_demo",
                    "source_reference": f"SYN-AR-{index:03d}",
                    "status": ar_states[index - 1],
                    "created_by_id": user.id,
                    "updated_by_id": user.id,
                },
            )
            if ar.status == SubledgerStatus.POSTED and ar.journal_entry_id is None:
                ref = str(ar.id)
                entry = JournalEntry.objects.filter(
                    hospital=hospital,
                    source_system="FR-FIN-SUBLEDGER",
                    source_reference=ref,
                ).first()
                if entry is None:
                    entry = create_journal_entry(
                        hospital_id=hospital.id,
                        actor=user,
                        request=None,
                        data={
                            "entry_number": f"DEMO-AR-{index:03d}",
                            "period_id": period.id,
                            "entry_date": invoice_date,
                            "description": f"Synthetic AR invoice {ar.invoice_number}",
                            "source_system": "FR-FIN-SUBLEDGER",
                            "source_reference": ref,
                            "lines": [
                                {
                                    "account_id": accounts["DEMO-AR"].id,
                                    "debit": amount,
                                    "credit": Decimal("0.00"),
                                },
                                {
                                    "account_id": accounts["DEMO-REV"].id,
                                    "debit": Decimal("0.00"),
                                    "credit": amount,
                                },
                            ],
                        },
                    )
                    entry = submit_journal_entry(
                        hospital_id=hospital.id,
                        entry_id=entry.id,
                        actor=user,
                        request=None,
                    )
                    entry = approve_journal_entry(
                        hospital_id=hospital.id,
                        entry_id=entry.id,
                        actor=checker,
                        request=None,
                    )
                    entry = post_journal_entry(
                        hospital_id=hospital.id,
                        entry_id=entry.id,
                        actor=user,
                        request=None,
                    )
                ar.journal_entry = entry
                ar.save(update_fields=["journal_entry", "updated_at"])

            ap, _ = PayableInvoice.objects.get_or_create(
                hospital=hospital,
                supplier=suppliers[(index - 1) % 5],
                invoice_number=f"SYN-AP-{index:03d}",
                defaults={
                    "invoice_date": invoice_date,
                    "due_date": due_date,
                    "description": f"Synthetic demo supplier invoice {index:02d}",
                    "amount": amount,
                    "source_system": "manual_demo",
                    "source_reference": f"SYN-AP-{index:03d}",
                    "status": ap_states[index - 1],
                    "created_by_id": user.id,
                    "updated_by_id": user.id,
                },
            )
            if ap.status == SubledgerStatus.POSTED and ap.journal_entry_id is None:
                ref = str(ap.id)
                entry = JournalEntry.objects.filter(
                    hospital=hospital,
                    source_system="FR-FIN-SUBLEDGER",
                    source_reference=ref,
                ).first()
                if entry is None:
                    entry = create_journal_entry(
                        hospital_id=hospital.id,
                        actor=user,
                        request=None,
                        data={
                            "entry_number": f"DEMO-AP-{index:03d}",
                            "period_id": period.id,
                            "entry_date": invoice_date,
                            "description": f"Synthetic AP invoice {ap.invoice_number}",
                            "source_system": "FR-FIN-SUBLEDGER",
                            "source_reference": ref,
                            "lines": [
                                {
                                    "account_id": accounts["DEMO-ADMIN"].id,
                                    "debit": amount,
                                    "credit": Decimal("0.00"),
                                },
                                {
                                    "account_id": accounts["DEMO-AP"].id,
                                    "debit": Decimal("0.00"),
                                    "credit": amount,
                                },
                            ],
                        },
                    )
                    entry = submit_journal_entry(
                        hospital_id=hospital.id,
                        entry_id=entry.id,
                        actor=user,
                        request=None,
                    )
                    entry = approve_journal_entry(
                        hospital_id=hospital.id,
                        entry_id=entry.id,
                        actor=checker,
                        request=None,
                    )
                    entry = post_journal_entry(
                        hospital_id=hospital.id,
                        entry_id=entry.id,
                        actor=user,
                        request=None,
                    )
                ap.journal_entry = entry
                ap.save(update_fields=["journal_entry", "updated_at"])

        # Create dedicated subledger vouchers whose journals hit the matching
        # control accounts; existing illustrative cash/revenue vouchers are not reused.
        # Historical demo receipt and allocation records are preserved. New
        # dedicated AR/AP vouchers below provide the correct control-account path.
        for number, kind, amount, debit, credit, party in (
            (
                "DEMO-AR-ALLOC-RECEIPT",
                "receipt",
                Decimal("1000.00"),
                "DEMO-BANK",
                "DEMO-AR",
                debtors[2].name,
            ),
            (
                "DEMO-AR-ADVANCE",
                "receipt",
                Decimal("250.00"),
                "DEMO-BANK",
                "DEMO-CUST-ADV",
                debtors[2].name,
            ),
            (
                "DEMO-AP-PAYMENT",
                "payment",
                Decimal("1250.00"),
                "DEMO-AP",
                "DEMO-BANK",
                suppliers[3].name,
            ),
            (
                "DEMO-AP-ADVANCE",
                "payment",
                Decimal("400.00"),
                "DEMO-SUP-ADV",
                "DEMO-BANK",
                suppliers[4].name,
            ),
        ):
            voucher = FinanceVoucher.objects.filter(
                hospital=hospital, voucher_number=number
            ).first()
            if voucher is None:
                voucher = create_finance_voucher(
                    hospital_id=hospital.id,
                    actor=user,
                    request=None,
                    data={
                        "voucher_number": number,
                        "voucher_type": kind,
                        "voucher_date": entry_date,
                        "period_id": period.id,
                        "counterparty": party,
                        "payment_mode": "synthetic demo",
                        "reference_number": number,
                        "purpose": f"Synthetic subledger {kind}",
                        "amount": amount,
                        "debit_account_id": accounts[debit].id,
                        "credit_account_id": accounts[credit].id,
                    },
                )
                voucher = submit_finance_voucher(
                    hospital_id=hospital.id, voucher_id=voucher.id,
                    actor=user, request=None,
                )
                decide_finance_voucher(
                    hospital_id=hospital.id, voucher_id=voucher.id,
                    actor=reviewer, request=None, approved=True,
                )
                voucher = post_finance_voucher(
                    hospital_id=hospital.id,
                    voucher_id=voucher.id,
                    actor=user,
                    request=None,
                )
        receipt = FinanceVoucher.objects.get(
            hospital=hospital, voucher_number="DEMO-AR-ALLOC-RECEIPT"
        )
        payment = FinanceVoucher.objects.get(
            hospital=hospital, voucher_number="DEMO-AP-PAYMENT"
        )
        ar_posted = list(
            ReceivableInvoice.objects.filter(
                hospital=hospital,
                invoice_number="SYN-AR-003",
                journal_entry__isnull=False,
            ).order_by("invoice_number")
        )
        ap_posted = list(
            PayableInvoice.objects.filter(
                hospital=hospital,
                invoice_number="SYN-AP-004",
                journal_entry__isnull=False,
            ).order_by("invoice_number")
        )
        if len(ar_posted) != 1 or len(ap_posted) != 1:
            raise CommandError(
                "The named FIN demo allocation invoices are not posted; refusing to allocate arbitrary invoices."
            )
        for invoice, paid_amount, voucher in (
            (ar_posted[0], ar_posted[0].amount, receipt),
            (ap_posted[0], ap_posted[0].amount, payment),
        ):
            side = (
                "receivable" if invoice._meta.model is ReceivableInvoice else "payable"
            )
            self._ensure_demo_allocation(
                hospital=hospital,
                invoice=invoice,
                voucher=voucher,
                side=side,
                amount=paid_amount,
                user=user,
            )
            # Do not rewrite an existing invoice's workflow state while adding
            # missing demo allocations; persisted business records are preserved.

        self.stdout.write(
            self.style.SUCCESS(
                f"FIN synthetic demo initialized: hospital={hospital.hospital_code}; "
                f"accounts={len(accounts)}; open_period={period.name}; "
                "posted_journals>=6; draft_journals=1; posted_vouchers>=8. All figures are illustrative synthetic data."
            )
        )
        if generated_password:
            self.stdout.write(
                self.style.WARNING(
                    f"LOCAL DEMO LOGIN (shown once): username={USERNAME} password={generated_password}"
                )
            )
        else:
            self.stdout.write(
                "Existing local Finance demo password retained; use the previously displayed credential or rerun with --rotate-password."
            )
        if generated_checker_password:
            self.stdout.write(
                self.style.WARNING(
                    "LOCAL DEMO CHECKER LOGIN (shown once): "
                    f"username={CHECKER_USERNAME} password={generated_checker_password}"
                )
            )
        else:
            self.stdout.write(
                "Existing local Finance checker password retained; use the previously displayed credential or rerun with --rotate-password."
            )
        if generated_poster_password:
            self.stdout.write(
                self.style.WARNING(
                    "LOCAL DEMO POSTER LOGIN (shown once): "
                    f"username={POSTER_USERNAME} password={generated_poster_password}"
                )
            )
        else:
            self.stdout.write(
                "Existing local Finance poster password retained; use the previously displayed credential or rerun with --rotate-password."
            )
