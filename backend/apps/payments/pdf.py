from decimal import Decimal
from xml.sax.saxutils import escape

from apps.billing.pdf import (
    _actor_label,
    _resolve_hospital_header,
    _resolve_patient_summary,
)
from apps.common.pdf import build_hospital_pdf_document, format_ist_datetime

from .models import Payment, PaymentStatus, Refund, RefundStatus


def _format_inr(amount: Decimal) -> str:
    return f"INR {amount.quantize(Decimal('0.01'))}"


def render_payment_receipt_pdf(payment: Payment) -> bytes:
    """Render an immutable A4 ReportLab payment receipt using historical transaction snapshots."""
    from django.utils import timezone

    from apps.administration.presentation import resolve_presentation
    hospital = payment.invoice.hospital
    hospital_name, hospital_lines = _resolve_hospital_header(hospital)
    presentation = resolve_presentation(hospital, "branding", at=payment.paid_at or timezone.now())
    patient_name, uhid_label = _resolve_patient_summary(payment.patient_id, hospital.id)

    watermark_text: str | None = None
    doc_title = "PAYMENT RECEIPT"
    if payment.status == PaymentStatus.REVERSED:
        watermark_text = "REVERSED"
        doc_title = "REVERSED PAYMENT RECEIPT"
    elif payment.status == PaymentStatus.REFUNDED:
        watermark_text = "REFUNDED"
        doc_title = "REFUNDED PAYMENT RECEIPT"

    metadata_rows: list[tuple[str, str]] = [
        ("Receipt Number", escape(payment.receipt_number)),
        ("Payment Number", escape(payment.payment_number)),
        ("Invoice Number", escape(payment.invoice.invoice_number)),
        ("Payment Status", escape(payment.status.upper())),
        ("Payment Date", escape(format_ist_datetime(payment.paid_at))),
        ("Patient Name", escape(patient_name)),
        ("Patient UHID", escape(uhid_label)),
        ("Payment Method", escape(payment.payment_method.upper())),
    ]
    if payment.transaction_reference.strip():
        metadata_rows.append(
            ("Transaction Reference", escape(payment.transaction_reference.strip()))
        )
    metadata_rows.append(("Received By", escape(_actor_label(payment.recorded_by))))

    table_headers = [
        "Receipt #",
        "Invoice #",
        "Method",
        "Reference",
        "Amount Received (INR)",
    ]
    table_rows = [
        [
            escape(payment.receipt_number),
            escape(payment.invoice.invoice_number),
            escape(payment.payment_method.upper()),
            escape(payment.transaction_reference.strip() or "Counter Cash"),
            str(payment.amount.quantize(Decimal("0.01"))),
        ]
    ]

    summary_rows = [
        ("Invoice Total (Net)", _format_inr(payment.invoice_net_amount_snapshot)),
        ("Balance Before This Payment", _format_inr(payment.invoice_balance_before)),
        ("Amount Received", _format_inr(payment.amount)),
        (
            "Balance After This Payment (Transaction-Time)",
            _format_inr(payment.invoice_balance_after),
        ),
    ]

    notes = [
        "Manually recorded hospital payment receipt; balances above reflect the exact invoice state at the time this receipt was issued.",
        f"Currency: {escape(payment.currency)} • Payment Record ID: {escape(str(payment.id))}",
    ]
    if payment.notes.strip():
        notes.append(f"Remarks: {escape(payment.notes.strip())}")

    return build_hospital_pdf_document(
        hospital_name=hospital_name,
        hospital_lines=hospital_lines,
        document_title=doc_title,
        document_number=payment.receipt_number,
        metadata_rows=metadata_rows,
        table_headers=table_headers,
        table_rows=table_rows,
        col_widths_mm=[34, 34, 24, 52, 34],
        summary_rows=summary_rows,
        notes=notes,
        watermark_text=watermark_text,
        presentation=presentation,
    )


def render_refund_acknowledgement_pdf(refund: Refund) -> bytes:
    """Render an authorized A4 ReportLab refund acknowledgement record."""
    from django.utils import timezone

    from apps.administration.presentation import resolve_presentation
    hospital = refund.invoice.hospital
    hospital_name, hospital_lines = _resolve_hospital_header(hospital)
    presentation = resolve_presentation(hospital, "branding", at=refund.approved_at or refund.requested_at or timezone.now())
    patient_name, uhid_label = _resolve_patient_summary(refund.patient_id, hospital.id)

    watermark_text: str | None = None
    doc_title = "REFUND ACKNOWLEDGEMENT"
    if refund.status == RefundStatus.REQUESTED:
        watermark_text = "REQUESTED"
        doc_title = "REFUND REQUEST ACKNOWLEDGEMENT"
    elif refund.status == RefundStatus.APPROVED:
        watermark_text = "APPROVED"
        doc_title = "APPROVED REFUND ACKNOWLEDGEMENT"
    elif refund.status == RefundStatus.REJECTED:
        watermark_text = "REJECTED"
        doc_title = "REJECTED REFUND RECORD"

    metadata_rows: list[tuple[str, str]] = [
        ("Refund Reference", escape(refund.refund_number)),
        ("Refund Status", escape(refund.status.upper())),
        ("Original Payment #", escape(refund.payment.payment_number)),
        ("Original Receipt #", escape(refund.payment.receipt_number)),
        ("Invoice Number", escape(refund.invoice.invoice_number)),
        ("Patient Name", escape(patient_name)),
        ("Patient UHID", escape(uhid_label)),
        ("Requested By", escape(_actor_label(refund.requested_by))),
        ("Requested At", escape(format_ist_datetime(refund.requested_at))),
    ]
    if refund.approved_by_id:
        metadata_rows.append(("Approved By", escape(_actor_label(refund.approved_by))))
        if refund.approved_at:
            metadata_rows.append(("Approved At", escape(format_ist_datetime(refund.approved_at))))
    if refund.rejected_by_id:
        metadata_rows.append(("Rejected By", escape(_actor_label(refund.rejected_by))))
    if refund.completed_by_id:
        metadata_rows.append(("Completed By", escape(_actor_label(refund.completed_by))))
        if refund.completed_at:
            metadata_rows.append(("Completed At", escape(format_ist_datetime(refund.completed_at))))

    table_headers = [
        "Refund #",
        "Original Payment #",
        "Refund Method",
        "Reference",
        "Refund Amount (INR)",
    ]
    table_rows = [
        [
            escape(refund.refund_number),
            escape(refund.payment.payment_number),
            escape((refund.refund_method or "Pending").upper()),
            escape(refund.transaction_reference.strip() or "—"),
            str(refund.amount.quantize(Decimal("0.01"))),
        ]
    ]

    summary_rows = [
        ("Original Payment Amount", _format_inr(refund.payment.amount)),
        ("Refund Amount", _format_inr(refund.amount)),
        ("Invoice Net Total", _format_inr(refund.invoice.net_amount)),
        ("Current Invoice Balance Due", _format_inr(refund.invoice.balance_due)),
    ]

    notes = [
        f"Reason: {escape(refund.reason)}",
        "Payment refund reopens invoice balance without cancelling or issuing a credit note.",
        f"Currency: {escape(refund.currency)} • Refund Record ID: {escape(str(refund.id))}",
    ]
    if refund.rejection_reason.strip():
        notes.append(f"Rejection Reason: {escape(refund.rejection_reason.strip())}")
    if refund.notes.strip():
        notes.append(f"Notes: {escape(refund.notes.strip())}")

    return build_hospital_pdf_document(
        hospital_name=hospital_name,
        hospital_lines=hospital_lines,
        document_title=doc_title,
        document_number=refund.refund_number,
        metadata_rows=metadata_rows,
        table_headers=table_headers,
        table_rows=table_rows,
        col_widths_mm=[34, 38, 28, 44, 34],
        summary_rows=summary_rows,
        notes=notes,
        watermark_text=watermark_text,
        presentation=presentation,
    )
