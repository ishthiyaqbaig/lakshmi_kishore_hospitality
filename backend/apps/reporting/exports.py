from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from html import escape
from io import BytesIO
from typing import Any
from zoneinfo import ZoneInfo

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from rest_framework.renderers import BaseRenderer

from apps.common.pdf import (
    BORDER_LINE,
    BRAND_NAVY,
    BRAND_TEAL,
    SURFACE_MUTED,
    format_ist_datetime,
)

IST_ZONE = ZoneInfo("Asia/Kolkata")
FORMULA_TRIGGER_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")


class XlsxBinaryRenderer(BaseRenderer):
    """DRF binary renderer supporting XLSX downloads."""

    media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    format = "xlsx"
    charset = None
    render_style = "binary"

    def render(self, data, accepted_media_type=None, renderer_context=None):
        return data


def sanitize_spreadsheet_cell(value: Any) -> Any:
    """Neutralize spreadsheet formula/DDE injection payloads in text cells."""
    if value is None or isinstance(value, (bool, int, float, Decimal)):
        return value
    if isinstance(value, (datetime, date)):
        if isinstance(value, datetime):
            return format_ist_datetime(value)
        return value.isoformat()
    text = str(value)
    stripped_leading = text.lstrip(" \t\r\n")
    if text.startswith(FORMULA_TRIGGER_PREFIXES) or stripped_leading.startswith(
        FORMULA_TRIGGER_PREFIXES
    ):
        return f"'{text}"
    return text


def format_inr(value: Decimal | str | None) -> str:
    if value is None:
        return "Unavailable"
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return f"INR {dec.quantize(Decimal('0.01')):,}"


def _draw_rpt_footer(
    canvas,
    doc,
    *,
    footer_label: str,
) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#475569"))
    canvas.drawString(15 * mm, 11 * mm, footer_label[:110])
    canvas.drawRightString(
        A4[0] - 15 * mm,
        11 * mm,
        f"Page {doc.page} • {format_ist_datetime(timezone.now())}",
    )
    canvas.restoreState()


def build_reporting_pdf(
    *,
    hospital_name: str,
    hospital_lines: list[str],
    report_title: str,
    export_reference: str,
    metadata_rows: list[tuple[str, str]],
    sections: list[dict[str, Any]],
    unavailable_notes: list[str] | None = None,
    privacy_notice: str,
    presentation: dict | None = None,
) -> bytes:
    """Render an A4 branded management/operational ReportLab PDF with exact values."""
    if presentation and presentation.get("language", "en") != "en":
        from apps.common.regional_pdf import render_regional_pdf
        return render_regional_pdf(hospital_name=hospital_name, hospital_lines=hospital_lines,
            title=report_title, reference=export_reference, metadata=metadata_rows,
            sections=[(s["title"], s["headers"], s["rows"], None) for s in sections],
            summary=[], notes=[privacy_notice, *(unavailable_notes or [])], watermark=None,
            presentation=presentation)
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=19 * mm,
        title=f"{report_title} ({export_reference})",
    )
    presentation = presentation or {}
    font = presentation.get("font", "Helvetica")
    bold = "Helvetica-Bold" if font == "Helvetica" else font
    navy = colors.HexColor(presentation.get("primary_color", "#102D43"))
    teal = colors.HexColor(presentation.get("accent_color", "#087F80"))
    styles = getSampleStyleSheet()
    style_title = ParagraphStyle(
        "RptTitle",
        parent=styles["Heading1"],
        fontName=bold,
        fontSize=14,
        leading=17,
        textColor=navy,
        spaceAfter=2,
    )
    style_section = ParagraphStyle(
        "RptSection",
        parent=styles["Heading2"],
        fontName=bold,
        fontSize=10.5,
        leading=13,
        textColor=teal,
        spaceBefore=6,
        spaceAfter=3,
    )
    style_body = ParagraphStyle(
        "RptBody",
        parent=styles["Normal"],
        fontName=font,
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#1E293B"),
    )
    style_cell = ParagraphStyle(
        "RptCell",
        parent=styles["Normal"],
        fontName=font,
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#0F172A"),
    )
    style_header_cell = ParagraphStyle(
        "RptHeaderCell",
        parent=styles["Normal"],
        fontName=bold,
        fontSize=8,
        leading=10,
        textColor=colors.white,
    )

    elements: list[Any] = []
    if presentation.get("logo_png"):
        from reportlab.platypus import Image
        logo = Image(BytesIO(presentation["logo_png"]))
        logo._restrictSize(45 * mm, 20 * mm)
        elements.append(logo)
    elements.append(Paragraph(escape(presentation.get("display_name") or hospital_name), style_title))
    for line in [*hospital_lines, presentation.get("contact_line"), presentation.get("header")]:
        if line:
            elements.append(Paragraph(escape(line), style_body))
    elements.append(Spacer(1, 3 * mm))
    elements.append(
        Paragraph(escape(f"{report_title} — Ref {export_reference}"), style_section)
    )
    elements.append(Paragraph(escape(privacy_notice), style_body))
    elements.append(Spacer(1, 2 * mm))

    meta_table = Table(
        [
            [
                Paragraph(f"<b>{escape(k)}</b>", style_cell),
                Paragraph(escape(v), style_cell),
            ]
            for k, v in metadata_rows
        ],
        colWidths=[52 * mm, 128 * mm],
    )
    meta_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), SURFACE_MUTED),
                ("GRID", (0, 0), (-1, -1), 0.4, BORDER_LINE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elements.append(meta_table)

    usable_width_mm = 180.0
    for sec in sections:
        elements.append(Spacer(1, 3 * mm))
        elements.append(Paragraph(escape(sec["title"]), style_section))
        headers: list[str] = sec["headers"]
        rows: list[list[Any]] = sec["rows"]
        if not rows:
            rows = [["No matching source records in the selected IST window."] + [""] * (len(headers) - 1)]
        col_count = max(1, len(headers))
        col_widths = [
            (usable_width_mm / col_count) * mm for _ in range(col_count)
        ]
        table_data = [
            [Paragraph(escape(str(h)), style_header_cell) for h in headers]
        ]
        for r in rows:
            padded = list(r) + [""] * max(0, col_count - len(r))
            table_data.append(
                [Paragraph(escape(str(c if c is not None else "—")), style_cell) for c in padded[:col_count]]
            )
        tbl = Table(table_data, colWidths=col_widths, repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), navy),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, SURFACE_MUTED]),
                    ("GRID", (0, 0), (-1, -1), 0.4, BORDER_LINE),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        elements.append(tbl)

    if unavailable_notes:
        elements.append(Spacer(1, 3 * mm))
        elements.append(Paragraph("Unavailable / Pending Source Ledgers", style_section))
        for note in unavailable_notes:
            elements.append(Paragraph(f"• {escape(note)}", style_body))

    footer_label = presentation.get("footer") or f"{hospital_name} • {report_title} • Ref {export_reference}"
    doc.build(
        elements,
        onFirstPage=lambda c, d: _draw_rpt_footer(c, d, footer_label=footer_label),
        onLaterPages=lambda c, d: _draw_rpt_footer(c, d, footer_label=footer_label),
    )
    return buffer.getvalue()


def build_reporting_xlsx(
    *,
    hospital_name: str,
    report_title: str,
    export_reference: str,
    metadata_rows: list[tuple[str, str]],
    sections: list[dict[str, Any]],
    unavailable_notes: list[str] | None = None,
    privacy_notice: str,
    presentation: dict | None = None,
) -> bytes:
    """Render an Excel XLSX workbook with formula-injection neutralization."""
    presentation = presentation or {}
    primary = presentation.get("primary_color", "#102D43").lstrip("#")
    wb = Workbook()
    wb.properties.creator = "NextCare FR-RPT"
    wb.properties.title = sanitize_spreadsheet_cell(report_title)

    header_fill = PatternFill(start_color=primary, end_color=primary, fill_type="solid")
    sub_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    title_font = Font(color=primary, bold=True, size=12)
    bold_font = Font(bold=True, size=10)

    ws_meta = wb.active
    ws_meta.title = "Overview"
    # Excel print headers use ampersand control sequences. Escape configured text.
    if presentation.get("header"):
        ws_meta.oddHeader.center.text = presentation["header"].replace("&", "&&")
    if presentation.get("footer"):
        ws_meta.oddFooter.center.text = presentation["footer"].replace("&", "&&")
    if presentation.get("logo_png"):
        from openpyxl.drawing.image import Image as WorkbookImage
        logo = WorkbookImage(BytesIO(presentation["logo_png"]))
        scale = min(1, 100 / logo.width, 50 / logo.height)
        logo.width, logo.height = logo.width * scale, logo.height * scale
        ws_meta.add_image(logo, "D1")
    ws_meta.append([sanitize_spreadsheet_cell(presentation.get("display_name") or hospital_name)])
    ws_meta["A1"].font = title_font
    ws_meta.append([sanitize_spreadsheet_cell(f"{report_title} ({export_reference})")])
    ws_meta["A2"].font = bold_font
    ws_meta.append([sanitize_spreadsheet_cell(privacy_notice)])
    ws_meta.append([])
    ws_meta.append(["Parameter", "Value"])
    for cell in ws_meta[5]:
        cell.fill = header_fill
        cell.font = header_font
    for k, v in metadata_rows:
        ws_meta.append([sanitize_spreadsheet_cell(k), sanitize_spreadsheet_cell(v)])

    if unavailable_notes:
        ws_meta.append([])
        ws_meta.append(["Unavailable / Partial Source Ledgers"])
        ws_meta[ws_meta.max_row][0].font = bold_font
        for note in unavailable_notes:
            ws_meta.append([sanitize_spreadsheet_cell(note)])

    for key in ("contact_line", "header", "footer"):
        if presentation.get(key):
            ws_meta.append([sanitize_spreadsheet_cell(presentation[key])])

    ws_meta.column_dimensions["A"].width = 34
    ws_meta.column_dimensions["B"].width = 68

    used_titles = {"Overview"}
    for idx, sec in enumerate(sections, start=1):
        raw_name = "".join(ch if ch.isalnum() or ch in (" ", "_", "-") else "_" for ch in sec["title"])
        sheet_title = (raw_name.strip() or f"Section_{idx}")[:28]
        base_title = sheet_title
        suffix = 1
        while sheet_title in used_titles:
            sheet_title = f"{base_title[:24]}_{suffix}"
            suffix += 1
        used_titles.add(sheet_title)

        ws = wb.create_sheet(title=sheet_title)
        headers: list[str] = sec["headers"]
        ws.append([sanitize_spreadsheet_cell(h) for h in headers])
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="left", vertical="center")

        rows: list[list[Any]] = sec["rows"]
        for row_idx, row in enumerate(rows, start=2):
            sanitized = [sanitize_spreadsheet_cell(c) for c in row]
            ws.append(sanitized)
            if row_idx % 2 == 1:
                for cell in ws[row_idx]:
                    cell.fill = sub_fill
            for cell in ws[row_idx]:
                if isinstance(cell.value, str):
                    cell.data_type = "s"

        for col_idx in range(1, max(1, len(headers)) + 1):
            col_letter = get_column_letter(col_idx)
            max_len = max(
                len(str(ws.cell(row=r, column=col_idx).value or ""))
                for r in range(1, ws.max_row + 1)
            )
            ws.column_dimensions[col_letter].width = min(max(max_len + 4, 14), 52)

    stream = BytesIO()
    wb.save(stream)
    return stream.getvalue()
