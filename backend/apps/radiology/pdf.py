from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.common.pdf import format_ist_datetime


def render_imaging_report_pdf(report, version):
    """Private clinical PDF; callers must enforce release authorization first."""
    buffer = BytesIO()
    styles = getSampleStyleSheet()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    order, patient = report.order, report.order.patient
    hospital_address = ", ".join(
        p for p in [report.hospital.address_line, report.hospital.district, report.hospital.state, report.hospital.pin_code] if p
    )
    story = [
        Paragraph(escape(report.hospital.hospital_name), styles["Title"]),
    ]
    if hospital_address:
        story.append(Paragraph(escape(hospital_address), styles["BodyText"]))
    story.extend([Paragraph("RADIOLOGY REPORT", styles["Heading2"]), Spacer(1, 3 * mm)])
    if version.status == "draft":
        story.append(
            Paragraph(
                "<b>DRAFT — NOT FOR CLINICAL USE</b>",
                ParagraphStyle("RadDraft", parent=styles["BodyText"], textColor=colors.red),
            )
        )
        story.append(Spacer(1, 3 * mm))
    elif version.version > 1:
        story.append(
            Paragraph(
                f"<b>CORRECTED / AMENDED REPORT (Version {version.version})</b>",
                ParagraphStyle("RadAmended", parent=styles["BodyText"], textColor=colors.HexColor("#102d43")),
            )
        )
        story.append(Spacer(1, 3 * mm))
    encounter_no = order.encounter.encounter_number if getattr(order, "encounter", None) else "—"
    modality_name = order.procedure.modality.name if getattr(order.procedure, "modality", None) else ""
    proc_label = f"{order.procedure.name} ({modality_name})" if modality_name else order.procedure.name
    authored_name = version.authored_by.full_name if getattr(version, "authored_by", None) else "—"
    approved_name = version.approved_by.full_name if getattr(version, "approved_by", None) else "Not approved"
    ordered_by_name = order.ordered_by.full_name if getattr(order, "ordered_by", None) else "—"
    rows = [
        ["Report", escape(report.report_number), "Version", f"v{version.version} ({escape(version.status.upper())})"],
        ["Patient", escape(f"{patient.first_name} {patient.last_name}".strip()), "UHID", escape(patient.uhid)],
        ["Order", escape(order.order_number), "Encounter", escape(encounter_no)],
        ["Procedure", escape(proc_label), "Ordered By", escape(ordered_by_name)],
        ["Radiologist", escape(authored_name), "Approved By", escape(approved_name)],
        [
            "Approved At",
            escape(format_ist_datetime(version.approved_at) if version.approved_at else "Not approved"),
            "Released At",
            escape(format_ist_datetime(version.released_at) if version.released_at else "Not released"),
        ],
    ]
    table = Table(rows, colWidths=[28 * mm, 62 * mm, 28 * mm, 52 * mm])
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ("BACKGROUND", (0, 0), (0, -1), colors.whitesmoke),
                ("BACKGROUND", (2, 0), (2, -1), colors.whitesmoke),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(table)
    story.append(Spacer(1, 5 * mm))
    sections = [
        ("Clinical indication", order.clinical_indication),
        ("Technique", version.technique),
        ("Findings", version.findings),
        ("Impression", version.impression),
        ("Recommendations", version.recommendations),
    ]
    if version.amendment_reason:
        sections.append(("Amendment reason", version.amendment_reason))
    for label, value in sections:
        story.extend(
            [
                Paragraph(f"<b>{escape(label)}</b>", styles["Heading3"]),
                Paragraph(
                    escape(value or "—").replace("\n", "<br/>"), styles["BodyText"]
                ),
                Spacer(1, 3 * mm),
            ]
        )
    doc.build(story)
    return buffer.getvalue()
