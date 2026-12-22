from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.graphics.barcode import code128
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.administration.models import HospitalProfile
from apps.common.pdf import format_ist_datetime


def _hospital_heading(hospital_id):
    hospital = HospitalProfile.objects.filter(id=hospital_id).first()
    if hospital is None:
        return "NextCare Hospital", ""
    address = ", ".join(p for p in [hospital.address_line, hospital.district, hospital.state, hospital.pin_code] if p)
    return hospital.hospital_name, address


def _format_ref_range(ref_range):
    if not isinstance(ref_range, dict) or not ref_range:
        return "—"
    parts = []
    if ref_range.get("low") is not None or ref_range.get("high") is not None:
        parts.append(f"{ref_range.get('low', '')} - {ref_range.get('high', '')}".strip(" -"))
    crit = []
    if ref_range.get("critical_low") is not None:
        crit.append(f"<={ref_range['critical_low']}")
    if ref_range.get("critical_high") is not None:
        crit.append(f">={ref_range['critical_high']}")
    if crit:
        parts.append(f"Critical: {' / '.join(crit)}")
    return "; ".join(parts) if parts else str(ref_range)


def _format_dt_label(value):
    if not value:
        return ""
    if isinstance(value, str):
        from django.utils.dateparse import parse_datetime

        parsed = parse_datetime(value)
        if parsed is not None:
            return format_ist_datetime(parsed)
        return value
    return format_ist_datetime(value)


def render_lab_report_pdf(report, version):
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=18 * mm, leftMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm)
    styles = getSampleStyleSheet()
    title = ParagraphStyle("LabTitle", parent=styles["Title"], alignment=TA_CENTER, textColor=colors.HexColor("#102d43"), fontSize=16)
    small = styles["BodyText"]
    story = []
    hospital_name, address = _hospital_heading(report.hospital_id)
    story.extend([Paragraph(escape(hospital_name), title), Paragraph(escape(address), ParagraphStyle("LabAddress", parent=small, alignment=TA_CENTER)), Spacer(1, 8 * mm)])
    if version.status != "released":
        story.append(Paragraph("<b>DRAFT — NOT FOR CLINICAL USE</b>", ParagraphStyle("Draft", parent=small, alignment=TA_CENTER, textColor=colors.red)))
        story.append(Spacer(1, 4 * mm))
    elif version.version > 1:
        story.append(Paragraph(f"<b>CORRECTED REPORT (Version {version.version})</b>", ParagraphStyle("Corrected", parent=small, alignment=TA_CENTER, textColor=colors.HexColor("#102d43"))))
        story.append(Spacer(1, 4 * mm))
    snapshot = version.snapshot or {}
    meta = [
        ["Report Number", escape(report.report_number), "Version", str(version.version)],
        ["Order Number", escape(snapshot.get("order_number", "")), "Priority", escape(snapshot.get("priority", "").upper())],
        ["Patient", escape(snapshot.get("patient_name", "")), "UHID", escape(snapshot.get("uhid", ""))],
        ["Ordered At", escape(_format_dt_label(snapshot.get("ordered_at", ""))), "Released At", escape(_format_dt_label(version.released_at) if version.released_at else "Not released")],
    ]
    table = Table(meta, colWidths=[27 * mm, 55 * mm, 27 * mm, 55 * mm])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.35, colors.lightgrey), ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f1f5f9")), ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#f1f5f9")), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("FONTSIZE", (0, 0), (-1, -1), 8), ("PADDING", (0, 0), (-1, -1), 5)]))
    story.extend([table, Spacer(1, 7 * mm), Paragraph("<b>Investigation Results</b>", styles["Heading2"])])
    rows = [["Test", "Sample", "Result", "Unit", "Reference Range", "Flag"]]
    for item in snapshot.get("results", []):
        flag_text = "CRITICAL" if item.get("is_critical") else (item.get("abnormal_flag") or "normal").upper()
        rows.append([
            Paragraph(escape(item.get("test_name", "")), small),
            escape(item.get("sample_number", "")),
            Paragraph(escape(str(item.get("result_value", ""))), small),
            escape(item.get("unit", "")),
            Paragraph(escape(_format_ref_range(item.get("reference_range"))), small),
            escape(flag_text),
        ])
    results_table = Table(rows, repeatRows=1, colWidths=[39 * mm, 22 * mm, 31 * mm, 18 * mm, 42 * mm, 17 * mm])
    results_table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#102d43")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("GRID", (0, 0), (-1, -1), 0.35, colors.lightgrey), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("FONTSIZE", (0, 0), (-1, -1), 8), ("PADDING", (0, 0), (-1, -1), 5)]))
    story.extend([results_table, Spacer(1, 8 * mm)])
    if version.correction_reason:
        story.append(Paragraph(f"<b>Correction reason:</b> {escape(version.correction_reason)}", small))
    story.append(Spacer(1, 8 * mm))
    story.append(Paragraph("This report is generated from the approved laboratory record. Reference ranges are shown as configured for the test; interpretation must be made by an authorized clinician.", ParagraphStyle("Disclaimer", parent=small, fontSize=7, textColor=colors.grey)))
    doc.build(story)
    return buffer.getvalue()


def render_sample_label_pdf(sample):
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=12 * mm, leftMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm)
    styles = getSampleStyleSheet()
    story = [Paragraph("<b>NextCare Laboratory</b> — Specimen Label", styles["Heading3"]), Spacer(1, 3 * mm)]
    story.append(Paragraph(f"Order: {escape(sample.order_item.order.order_number)}", styles["BodyText"]))
    story.append(Paragraph(f"Sample: {escape(sample.sample_number)}", styles["BodyText"]))
    story.append(Paragraph(f"UHID: {escape(sample.order_item.order.patient.uhid)}", styles["BodyText"]))
    story.append(Paragraph(f"Test: {escape(sample.order_item.test_name_snapshot)}", styles["BodyText"]))
    story.append(Paragraph(f"Specimen: {escape(sample.specimen_type)}", styles["BodyText"]))
    story.append(Spacer(1, 4 * mm))
    barcode = code128.Code128(sample.barcode, barHeight=18 * mm, barWidth=0.45 * mm, humanReadable=True)
    story.append(barcode)
    doc.build(story)
    return buffer.getvalue()
