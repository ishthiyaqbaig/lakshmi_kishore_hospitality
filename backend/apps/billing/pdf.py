from decimal import Decimal
from xml.sax.saxutils import escape

from django.apps import apps

from apps.administration.models import HospitalProfile
from apps.common.pdf import build_hospital_pdf_document, format_ist_datetime

from .models import Invoice, InvoiceStatus
from .settlement import invoice_settlement


def _format_inr(amount: Decimal) -> str:
    return f"INR {amount.quantize(Decimal('0.01'))}"


def _resolve_patient_summary(patient_id, hospital_id=None) -> tuple[str, str]:
    """Return safe (patient_name, uhid_label) using Patient lookup when installed."""
    if not apps.is_installed("apps.patients"):
        return f"Patient {str(patient_id)[:8]}", "UHID Pending"
    PatientModel = apps.get_model("patients", "Patient")
    patient = (
        PatientModel.objects.filter(id=patient_id, hospital_id=hospital_id)
        .only("uhid", "first_name", "middle_name", "last_name")
        .first()
    )
    if patient is None:
        return f"Patient {str(patient_id)[:8]}", "UHID Pending"
    name_parts = [
        (patient.first_name or "").strip(),
        (patient.middle_name or "").strip(),
        (patient.last_name or "").strip(),
    ]
    full_name = " ".join(p for p in name_parts if p) or f"Patient {str(patient_id)[:8]}"
    return full_name, patient.uhid or "UHID Pending"


def _resolve_hospital_header(hospital: HospitalProfile | None = None) -> tuple[str, list[str]]:
    if hospital is None:
        hospital = HospitalProfile.objects.filter(is_active=True).order_by("created_at").first()
    if hospital is None:
        return "NextCare Hospital", []

    location_parts = [
        p.strip()
        for p in [hospital.address_line, hospital.district, hospital.state, hospital.pin_code]
        if p and p.strip()
    ]
    lines: list[str] = []
    if location_parts:
        lines.append(escape(", ".join(location_parts)))
    contact_parts = []
    if hospital.contact_number.strip():
        contact_parts.append(f"Phone: {escape(hospital.contact_number.strip())}")
    if hospital.email.strip():
        contact_parts.append(f"Email: {escape(hospital.email.strip())}")
    if hospital.registration_number.strip():
        contact_parts.append(f"Reg No: {escape(hospital.registration_number.strip())}")
    if hospital.tax_registration.strip():
        contact_parts.append(f"Tax ID: {escape(hospital.tax_registration.strip())}")
    if contact_parts:
        lines.append(" • ".join(contact_parts))
    return escape(hospital.hospital_name), lines


def _actor_label(user) -> str:
    if user is None:
        return "—"
    full_name = f"{(user.first_name or '').strip()} {(user.last_name or '').strip()}".strip()
    return full_name or getattr(user, "username", str(user.id))


def render_invoice_pdf(invoice: Invoice, *, language="en") -> bytes:
    """Render an immutable A4 ReportLab PDF for an Invoice using stored line snapshots."""
    hospital_name, hospital_lines = _resolve_hospital_header(invoice.hospital)
    from django.utils import timezone

    from apps.administration.presentation import resolve_presentation
    presentation = resolve_presentation(invoice.hospital, "invoice", language=language,
        at=invoice.finalized_at or timezone.now(), title="Invoice", number=invoice.invoice_number)
    from xml.sax.saxutils import escape
    if presentation.get("display_name"):
        hospital_name = escape(presentation["display_name"])
    patient_name, uhid_label = _resolve_patient_summary(
        invoice.patient_id, invoice.hospital_id
    )

    watermark_text: str | None = None
    doc_title = f"PATIENT {invoice.invoice_type} INVOICE"
    if invoice.status == InvoiceStatus.DRAFT:
        watermark_text = "DRAFT - NOT FINALIZED"
        doc_title = f"DRAFT {invoice.invoice_type} INVOICE"
    elif invoice.status == InvoiceStatus.CANCELLED:
        watermark_text = "CANCELLED"
        doc_title = f"CANCELLED {invoice.invoice_type} INVOICE"

    metadata_rows: list[tuple[str, str]] = [
        ("Invoice Number", escape(invoice.invoice_number)),
        ("Invoice Status", escape(invoice.status.upper())),
        ("Invoice Date", escape(invoice.billing_date.strftime("%d-%m-%Y"))),
        ("Patient Name", escape(patient_name)),
        ("Patient UHID", escape(uhid_label)),
    ]
    if invoice.encounter_id is not None:
        metadata_rows.append(("Encounter Ref", escape(str(invoice.encounter_id))))
    if invoice.admission_id:
        metadata_rows.append(("Admission Ref", str(invoice.admission_id)))
    if invoice.finalized_at is not None:
        metadata_rows.append(
            (
                "Finalized",
                escape(
                    f"{format_ist_datetime(invoice.finalized_at)} by {_actor_label(invoice.finalized_by)}"
                ),
            )
        )
    if invoice.cancelled_at is not None:
        metadata_rows.append(
            (
                "Cancelled",
                escape(
                    f"{format_ist_datetime(invoice.cancelled_at)} by {_actor_label(invoice.cancelled_by)}"
                ),
            )
        )
        if invoice.cancel_reason.strip():
            metadata_rows.append(("Cancellation Reason", escape(invoice.cancel_reason.strip())))

    lines = invoice.items.all()
    if invoice.status != "cancelled":
        lines = lines.filter(is_active=True)
    elif invoice.pricing_snapshot.get("lines"):
        lines = lines.filter(pk__in=list(invoice.pricing_snapshot["lines"]))
    else:
        from apps.audit.models import AuditEvent
        released = AuditEvent.objects.filter(module_code="FR-BIL", resource_type="Invoice",
            resource_id=invoice.pk, action="billing.draft.line_released").values_list("after_snapshot", flat=True)
        lines = lines.exclude(pk__in=[row["item"] for row in released if row and row.get("item")])
    items = list(lines.order_by("line_number", "id"))
    table_headers = [
        "#",
        "Service Code",
        "Description",
        "Qty",
        "Unit Price",
        "Discount",
        "Tax",
        "Amount (INR)",
    ]
    table_rows: list[list[str]] = []
    for item in items:
        pricing = invoice.pricing_snapshot.get("lines", {}).get(str(item.id), {})
        allocation = pricing.get("allocation")
        description = item.description
        if allocation:
            description += " / " + " ".join(filter(None, (
                allocation["kind"], allocation.get("package_id"), allocation.get("version"),
                allocation["reference"],
            )))
        if pricing:
            description += f" / {pricing['payer']} / {pricing['treatment']}"
        table_rows.append(
            [
                str(item.line_number),
                escape(item.service_code),
                escape(description),
                str(item.quantity),
                str(item.unit_price.quantize(Decimal("0.01"))),
                str(item.discount_amount.quantize(Decimal("0.01"))),
                str(item.tax_amount.quantize(Decimal("0.01"))),
                str(item.net_amount.quantize(Decimal("0.01"))),
            ]
        )

    summary_rows = [
        ("Subtotal (Gross)", _format_inr(invoice.gross_amount)),
        ("Total Discount", _format_inr(invoice.discount_amount)),
        ("Total Tax", _format_inr(invoice.tax_amount)),
        ("Final Invoice Amount (Net)", _format_inr(invoice.net_amount)),
        ("Balance Due", _format_inr(invoice.balance_due)),
    ]

    for part in invoice.pricing_snapshot.get("breakdown", []):
        label = f"{part['component']} {part['rate']}% ({part['treatment']})"
        summary_rows.append((escape(label), _format_inr(Decimal(part["amount"]))))
    for key, label in (("reverse_tax", "Reverse charge (separate)"), ("withheld", "Calculated withholding")):
        value = Decimal(invoice.pricing_snapshot.get(key, "0"))
        if value:
            summary_rows.append((label, _format_inr(value)))
    settlement = invoice_settlement(invoice)
    if settlement:
        for label, key in (("Advance applied", "advance"), ("Credit notes", "credit"),
                           ("Debit notes", "debit"), ("Collected", "collected"), ("Completed refunds", "refunded"),
                           ("Net paid", "paid"), ("Insurance and scheme credits", "payer_credit")):
            summary_rows.append((label, _format_inr(Decimal(settlement[key]))))
        summary_rows.extend([("Patient responsibility", settlement["patient_due"] or "Under review"),
                             ("Approved payer receivable", settlement["payer_due"])])
        if not settlement["reconciled"]:
            summary_rows.append(("Reconciliation required", "Check balance before collection"))

    notes: list[str] = [
        f"Prepared by billing user: {escape(_actor_label(invoice.created_by))} • Currency: {escape(invoice.currency)}"
    ]
    if settlement:
        for claim in settlement["claims"]:
            notes.append(escape(f'{claim["payer"]} / {claim["claim"]} / {claim["status"]} / settled {claim["settled"]}'))
        for entry in invoice.balance_entries.filter(decision="approved").order_by("decided_at"):
            notes.append(escape(f'{entry.kind} {entry.reference} / {entry.amount} / {entry.decided_at.date()}'))
    if invoice.status == InvoiceStatus.DRAFT:
        notes.append("Notice: This is an unfinalized draft invoice and does not represent a final bill.")
    elif invoice.status == InvoiceStatus.CANCELLED:
        notes.append("Cancelled after finalization. Original amounts retained." if invoice.finalized_at else "Draft cancelled. Linked charges released.")

    return build_hospital_pdf_document(
        hospital_name=hospital_name,
        hospital_lines=hospital_lines,
        document_title=doc_title,
        document_number=invoice.invoice_number,
        metadata_rows=metadata_rows,
        table_headers=table_headers,
        table_rows=table_rows,
        col_widths_mm=[8, 23, 43, 13, 20, 18, 16, 21],
        summary_rows=summary_rows,
        notes=notes,
        watermark_text=watermark_text,
        presentation=presentation,
    )
