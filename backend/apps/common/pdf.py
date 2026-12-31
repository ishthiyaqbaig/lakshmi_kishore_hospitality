from io import BytesIO
from zoneinfo import ZoneInfo

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from rest_framework.renderers import BaseRenderer


class PdfBinaryRenderer(BaseRenderer):
    """DRF content-negotiation renderer supporting Accept: application/pdf."""

    media_type = "application/pdf"
    format = "pdf"
    charset = None
    render_style = "binary"

    def render(self, data, accepted_media_type=None, renderer_context=None):
        return data

IST_ZONE = ZoneInfo("Asia/Kolkata")
BRAND_NAVY = colors.HexColor("#102D43")
BRAND_TEAL = colors.HexColor("#087F80")
BORDER_LINE = colors.HexColor("#CBD5E1")
SURFACE_MUTED = colors.HexColor("#F8FAFC")


def format_ist_datetime(dt) -> str:
    """Render timezone-aware datetime consistently in Asia/Kolkata IST."""
    if dt is None:
        return "—"
    return dt.astimezone(IST_ZONE).strftime("%Y-%m-%d %H:%M IST")


def _draw_watermark_and_footer(
    canvas,
    doc,
    *,
    watermark_text: str | None,
    footer_label: str,
    font: str = "Helvetica",
) -> None:
    canvas.saveState()
    if watermark_text:
        canvas.setFont("Helvetica-Bold", 38)
        canvas.setFillColor(colors.Color(0.72, 0.14, 0.21, alpha=0.14))
        canvas.translate(A4[0] / 2, A4[1] / 2)
        canvas.rotate(32)
        canvas.drawCentredString(0, 0, watermark_text)
        canvas.restoreState()
        canvas.saveState()

    canvas.setFont(font, 8)
    canvas.setFillColor(colors.HexColor("#475569"))
    canvas.drawString(16 * mm, 11 * mm, footer_label)
    canvas.drawRightString(
        A4[0] - 16 * mm,
        11 * mm,
        f"Page {doc.page} • Generated {format_ist_datetime(timezone.now())}",
    )
    canvas.restoreState()


def build_hospital_pdf_document(
    *,
    hospital_name: str,
    hospital_lines: list[str],
    document_title: str,
    document_number: str,
    metadata_rows: list[tuple[str, str]],
    table_headers: list[str],
    table_rows: list[list[str]],
    col_widths_mm: list[float],
    summary_rows: list[tuple[str, str]],
    notes: list[str] | None = None,
    watermark_text: str | None = None,
    presentation: dict | None = None,
) -> bytes:
    """Build a print-friendly A4 ReportLab PDF document with hospital branding and INR totals."""
    if presentation and presentation.get("language", "en") != "en":
        from apps.common.regional_pdf import render_regional_pdf
        return render_regional_pdf(hospital_name=hospital_name, hospital_lines=hospital_lines,
            title=document_title, reference=document_number, metadata=metadata_rows,
            sections=[(None, table_headers, table_rows, col_widths_mm)], summary=summary_rows,
            notes=notes or [], watermark=watermark_text, presentation=presentation)
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=20 * mm,
        title=f"{document_title} {document_number}",
    )

    presentation = presentation or {}
    font = presentation.get("font", "Helvetica")
    bold = "Helvetica-Bold" if font == "Helvetica" else font
    navy = colors.HexColor(presentation.get("primary_color", "#102D43"))
    teal = colors.HexColor(presentation.get("accent_color", "#087F80"))
    styles = getSampleStyleSheet()
    style_title = ParagraphStyle(
        "NextCareHospitalTitle",
        parent=styles["Heading1"],
        fontName=bold,
        fontSize=15,
        leading=18,
        textColor=navy,
        spaceAfter=2,
    )
    style_subtitle = ParagraphStyle(
        "NextCareDocTitle",
        parent=styles["Heading2"],
        fontName=bold,
        fontSize=11,
        leading=14,
        textColor=teal,
        spaceBefore=6,
        spaceAfter=4,
    )
    style_body = ParagraphStyle(
        "NextCareBody",
        parent=styles["Normal"],
        fontName=font,
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#0F172A"),
    )
    style_small = ParagraphStyle(
        "NextCareSmall",
        parent=styles["Normal"],
        fontName=font,
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#475569"),
    )

    elements: list = [
        Paragraph(hospital_name or "NextCare Hospital", style_title),
    ]
    if presentation.get("logo_png"):
        from reportlab.platypus import Image
        logo = Image(BytesIO(presentation["logo_png"]))
        logo._restrictSize(45 * mm, 20 * mm)
        elements.insert(0, logo)
    from xml.sax.saxutils import escape
    for line in [*hospital_lines, presentation.get("contact_line"), presentation.get("header")]:
        if line:
            elements.append(Paragraph(escape(line) if line in (presentation.get("contact_line"), presentation.get("header")) else line, style_small))

    elements.append(Paragraph(document_title, style_subtitle))

    if metadata_rows:
        meta_table_data = [
            [Paragraph(f"<b>{label}</b>", style_body), Paragraph(val, style_body)]
            for label, val in metadata_rows
        ]
        meta_table = Table(meta_table_data, colWidths=[45 * mm, 133 * mm])
        meta_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, -1), SURFACE_MUTED),
                    ("GRID", (0, 0), (-1, -1), 0.5, BORDER_LINE),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        elements.extend([meta_table, Spacer(1, 5 * mm)])

    formatted_rows = [[Paragraph(f"<b>{h}</b>", style_small) for h in table_headers]]
    for row in table_rows:
        formatted_rows.append([Paragraph(cell, style_small) for cell in row])

    items_table = Table(
        formatted_rows,
        colWidths=[w * mm for w in col_widths_mm],
        repeatRows=1,
    )
    items_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), navy),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, SURFACE_MUTED]),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER_LINE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    elements.extend([items_table, Spacer(1, 5 * mm)])

    if summary_rows:
        summary_data = [
            [
                Paragraph(f"<b>{k}</b>", style_body),
                Paragraph(f"<b>{v}</b>" if idx >= len(summary_rows) - 2 else v, style_body),
            ]
            for idx, (k, v) in enumerate(summary_rows)
        ]
        summary_table = Table(summary_data, colWidths=[125 * mm, 53 * mm])
        summary_table.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.5, BORDER_LINE),
                    ("BACKGROUND", (0, -2), (-1, -1), SURFACE_MUTED),
                    ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        elements.extend([summary_table, Spacer(1, 4 * mm)])

    for note in notes or []:
        if note:
            elements.append(Paragraph(note, style_small))

    footer_label = presentation.get("footer") or f"{document_title} • {document_number}"

    def _on_page(canvas, current_doc):
        _draw_watermark_and_footer(
            canvas,
            current_doc,
            watermark_text=watermark_text,
            footer_label=footer_label,
            font=font,
        )

    doc.build(elements, onFirstPage=_on_page, onLaterPages=_on_page)
    return buffer.getvalue()
