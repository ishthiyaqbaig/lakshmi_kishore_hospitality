from decimal import Decimal
from xml.sax.saxutils import escape

from apps.billing.pdf import _resolve_hospital_header
from apps.common.pdf import build_hospital_pdf_document, format_ist_datetime

from .models import Prescription, PrescriptionStatus


def _format_decimal_clean(val: Decimal | None) -> str:
    if val is None:
        return "—"
    normalized = val.normalize()
    s = format(normalized, "f")
    return s.rstrip("0").rstrip(".") if "." in s else s


def render_prescription_pdf(prescription: Prescription, *, language="en") -> bytes:
    """Render an authorized A4 ReportLab prescription using immutable prescribed snapshots."""
    patient = prescription.patient
    hospital_name, hospital_lines = _resolve_hospital_header(patient.hospital)
    from django.utils import timezone

    from apps.administration.presentation import resolve_presentation
    presentation = resolve_presentation(patient.hospital, "prescription", language=language,
        at=prescription.finalized_at or timezone.now(), title="Prescription", number=prescription.prescription_number)
    if presentation.get("display_name"):
        hospital_name = escape(presentation["display_name"])
    patient_name, uhid_label = patient.full_name, patient.uhid

    watermark_text: str | None = None
    doc_title = "OUTPATIENT PRESCRIPTION"
    if prescription.status == PrescriptionStatus.DRAFT:
        watermark_text = "DRAFT"
        doc_title = "DRAFT PRESCRIPTION"
    elif prescription.status == PrescriptionStatus.CANCELLED:
        watermark_text = "CANCELLED"
        doc_title = "CANCELLED PRESCRIPTION"

    issued_dt = prescription.finalized_at or prescription.created_at
    reg_no = (
        prescription.prescriber_registration_number_snapshot.strip()
        or "Not Configured"
    )
    prescriber_name = prescription.prescriber_name_snapshot.strip() or "Assigned Prescriber"
    dept_name = prescription.department_name_snapshot.strip() or prescription.department.name

    metadata_rows: list[tuple[str, str]] = [
        ("Prescription Number", escape(prescription.prescription_number)),
        ("Status", escape(prescription.status.upper())),
        ("Version", str(prescription.version)),
        ("Date & Time (IST)", escape(format_ist_datetime(issued_dt))),
        ("Encounter Reference", escape(prescription.encounter.encounter_number)),
        ("Department", escape(dept_name)),
        ("Patient Name", escape(patient_name)),
        ("Patient UHID", escape(uhid_label)),
        ("Prescribing Doctor", escape(prescriber_name)),
        ("Doctor Registration #", escape(reg_no)),
    ]
    if prescription.valid_until:
        metadata_rows.append(("Valid Until", escape(prescription.valid_until.isoformat())))
    if prescription.status == PrescriptionStatus.CANCELLED:
        metadata_rows.append(
            ("Cancelled At", escape(format_ist_datetime(prescription.cancelled_at)))
        )
        metadata_rows.append(
            ("Cancellation Reason", escape(prescription.cancellation_reason))
        )

    amended_from = getattr(prescription, "amended_from", None)
    amended_from_num = getattr(amended_from, "prescription_number", None)
    if isinstance(amended_from_num, str) and amended_from_num:
        amend_reason = getattr(prescription, "amendment_reason", "")
        reason_str = amend_reason.strip() if isinstance(amend_reason, str) else ""
        label = (
            f"{amended_from_num} ({reason_str})"
            if reason_str
            else amended_from_num
        )
        metadata_rows.append(("Amended From", escape(label)))

    amendments_mgr = getattr(prescription, "amendments", None)
    superseded_child = None
    if hasattr(amendments_mgr, "all"):
        all_children = amendments_mgr.all()
        if isinstance(all_children, (list, tuple)) or hasattr(all_children, "first"):
            first_child = all_children[0] if isinstance(all_children, (list, tuple)) and all_children else (
                all_children.first() if hasattr(all_children, "first") else None
            )
            if first_child is not None and isinstance(
                getattr(first_child, "prescription_number", None), str
            ):
                superseded_child = first_child
    if superseded_child is not None:
        metadata_rows.append(("Superseded By", escape(superseded_child.prescription_number)))

    table_headers = [
        "#",
        "Medicine / Strength / Form",
        "Dose",
        "Route / Freq",
        "Duration / Qty",
        "Instructions",
    ]

    items_list = list(prescription.items.all().order_by("line_number"))
    has_non_formulary = any(item.is_non_formulary for item in items_list)
    table_rows: list[list[str]] = []
    for item in items_list:
        med_label = item.medicine_name_snapshot
        if item.strength_snapshot:
            med_label = f"{med_label} ({item.strength_snapshot})"
        med_label = f"{med_label} — {item.dosage_form_snapshot}"
        if item.is_non_formulary:
            med_label = f"[NON-FORMULARY] {med_label}"

        dose_str = f"{_format_decimal_clean(item.dose)} {item.dose_unit}"
        route_freq = f"{item.route} • {item.frequency}"
        dur_str = f"{item.duration} {item.duration_unit}"
        if item.quantity is not None:
            dur_str = f"{dur_str} (Qty: {_format_decimal_clean(item.quantity)})"

        instr = item.instructions.strip() or "As directed"
        if item.is_non_formulary and item.non_formulary_reason.strip():
            instr = f"{instr} | Reason: {item.non_formulary_reason.strip()}"

        table_rows.append(
            [
                str(item.line_number),
                escape(med_label),
                escape(dose_str),
                escape(route_freq),
                escape(dur_str),
                escape(instr),
            ]
        )

    if not table_rows:
        table_rows.append(["—", "No medicine lines recorded in this draft", "—", "—", "—", "—"])

    summary_rows: list[tuple[str, str]] = [
        ("Total Prescribed Items", str(len(items_list))),
        (
            "General Instructions",
            escape(prescription.clinical_instructions.strip() or "None specified"),
        ),
        (
            "Authorized Prescriber Sign-off",
            escape(
                f"{prescriber_name} (Reg: {reg_no}) — Print / Institutional Signature Area"
            ),
        ),
    ]
    if has_non_formulary:
        summary_rows.append(
            (
                "Non-Formulary Safety Review",
                "Clinician reviewed & confirmed (limited automated formulary checks)"
                if prescription.non_formulary_review_confirmed
                else "Pending final clinician safety review",
            )
        )

    notes = [
        f"Prescription ID: {escape(str(prescription.id))} • Issued under Hospital FR-RX workflow.",
        "Physical / institutional clinician verification applies to printed prescriptions.",
    ]
    if isinstance(amended_from_num, str) and amended_from_num:
        notes.append(
            f"Amendment lineage: supersedes prior prescription {escape(amended_from_num)}."
        )
    if superseded_child is not None:
        notes.append(
            f"Superseded by replacement prescription {escape(superseded_child.prescription_number)}."
        )
    if has_non_formulary:
        notes.append(
            "Lines marked [NON-FORMULARY] were prescribed outside the active medicine catalogue with clinician justification and limited automated checks."
        )

    return build_hospital_pdf_document(
        hospital_name=hospital_name,
        hospital_lines=hospital_lines,
        document_title=doc_title,
        document_number=prescription.prescription_number,
        metadata_rows=metadata_rows,
        table_headers=table_headers,
        table_rows=table_rows,
        col_widths_mm=[10, 52, 24, 34, 28, 30],
        summary_rows=summary_rows,
        notes=notes,
        watermark_text=watermark_text,
        presentation=presentation,
    )
