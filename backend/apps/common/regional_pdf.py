"""Shaped, embedded-font PDF output for regional hospital documents.

Clinical values are rendered verbatim. Only fixed document labels are localized.
"""
from html import unescape
from io import BytesIO
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from fpdf.fonts import FontFace

FONT_DIR = Path(__file__).resolve().parents[1] / "administration" / "document_fonts"
LABELS = {
    "te": {"OUTPATIENT PRESCRIPTION": "బాహ్య రోగి ప్రిస్క్రిప్షన్", "Prescription Number": "ప్రిస్క్రిప్షన్ సంఖ్య",
        "Patient Name": "రోగి పేరు", "Patient UHID": "రోగి UHID", "Department": "విభాగం", "Status": "స్థితి",
        "Invoice Number": "బిల్లు సంఖ్య", "Invoice Status": "బిల్లు స్థితి", "Invoice Date": "బిల్లు తేదీ",
        "Dose": "మోతాదు", "Instructions": "సూచనలు", "Description": "వివరణ", "Qty": "పరిమాణం",
        "Total Prescribed Items": "సూచించిన అంశాల మొత్తం", "General Instructions": "సాధారణ సూచనలు",
        "Authorized Prescriber Sign-off": "అధీకృత వైద్యుని సంతకం"},
    "hi": {"OUTPATIENT PRESCRIPTION": "बाह्य रोगी पर्चा", "Prescription Number": "पर्चा संख्या",
        "Patient Name": "रोगी का नाम", "Patient UHID": "रोगी UHID", "Department": "विभाग", "Status": "स्थिति",
        "Invoice Number": "बिल संख्या", "Invoice Status": "बिल की स्थिति", "Invoice Date": "बिल की तारीख",
        "Dose": "खुराक", "Instructions": "निर्देश", "Description": "विवरण", "Qty": "मात्रा",
        "Total Prescribed Items": "निर्धारित वस्तुओं की कुल संख्या", "General Instructions": "सामान्य निर्देश",
        "Authorized Prescriber Sign-off": "अधिकृत चिकित्सक के हस्ताक्षर"},
    "ur": {"OUTPATIENT PRESCRIPTION": "بیرونی مریض کا نسخہ", "Prescription Number": "نسخہ نمبر",
        "Patient Name": "مریض کا نام", "Patient UHID": "مریض UHID", "Department": "شعبہ", "Status": "حالت",
        "Invoice Number": "بل نمبر", "Invoice Status": "بل کی حالت", "Invoice Date": "بل کی تاریخ",
        "Dose": "خوراک", "Instructions": "ہدایات", "Description": "تفصیل", "Qty": "مقدار",
        "Total Prescribed Items": "تجویز کردہ اشیا کی کل تعداد", "General Instructions": "عمومی ہدایات",
        "Authorized Prescriber Sign-off": "مجاز معالج کے دستخط"},
}


# Fixed labels only. Patient, medication, tariff and clinician-entered values remain unchanged.
ADDITIONAL_LABELS = {
    "DRAFT PRESCRIPTION": ("ముసాయిదా ప్రిస్క్రిప్షన్", "प्रारूप पर्चा", "مسودہ نسخہ"),
    "CANCELLED PRESCRIPTION": ("రద్దైన ప్రిస్క్రిప్షన్", "रद्द पर्चा", "منسوخ نسخہ"),
    "DRAFT": ("ముసాయిదా", "प्रारूप", "مسودہ"),
    "CANCELLED": ("రద్దు చేయబడింది", "रद्द किया गया", "منسوخ"),
    "DRAFT - NOT FINALIZED": ("ముసాయిదా - ఖరారు కాలేదు", "प्रारूप - अंतिम नहीं", "مسودہ - حتمی نہیں"),
    "Date & Time (IST)": ("తేదీ & సమయం (IST)", "दिनांक और समय (IST)", "تاریخ اور وقت (IST)"),
    "Encounter Reference": ("వైద్య సందర్శన సూచన", "मुलाकात संदर्भ", "ملاقات کا حوالہ"),
    "Encounter Ref": ("వైద్య సందర్శన సూచన", "मुलाकात संदर्भ", "ملاقات کا حوالہ"),
    "Prescribing Doctor": ("సూచించిన వైద్యుడు", "पर्चा लिखने वाले चिकित्सक", "نسخہ لکھنے والے معالج"),
    "Doctor Registration #": ("వైద్యుని రిజిస్ట్రేషన్ సంఖ్య", "चिकित्सक पंजीकरण संख्या", "معالج کا رجسٹریشن نمبر"),
    "Valid Until": ("చెల్లుబాటు గడువు", "वैधता तक", "تاریخِ میعاد"),
    "Cancelled At": ("రద్దు చేసిన సమయం", "रद्द करने का समय", "منسوخی کا وقت"),
    "Cancellation Reason": ("రద్దుకు కారణం", "रद्द करने का कारण", "منسوخی کی وجہ"),
    "Medicine / Strength / Form": ("మందు / బలం / రూపం", "दवा / क्षमता / रूप", "دوا / طاقت / شکل"),
    "Route / Freq": ("వాడే విధానం / తరచుదనం", "विधि / आवृत्ति", "طریقہ / تعدد"),
    "Duration / Qty": ("వ్యవధి / పరిమాణం", "अवधि / मात्रा", "مدت / مقدار"),
    "Non-Formulary Safety Review": ("ఫార్ములరీ వెలుపలి భద్రత సమీక్ష", "सूची से बाहर की दवा की सुरक्षा समीक्षा", "فہرست سے باہر دوا کا حفاظتی جائزہ"),
    "Service Code": ("సేవ కోడ్", "सेवा कोड", "خدمت کا کوڈ"),
    "Unit Price": ("యూనిట్ ధర", "प्रति इकाई मूल्य", "فی اکائی قیمت"),
    "Discount": ("తగ్గింపు", "छूट", "رعایت"),
    "Tax": ("పన్ను", "कर", "ٹیکس"),
    "Amount (INR)": ("మొత్తం (INR)", "राशि (INR)", "رقم (INR)"),
    "Subtotal (Gross)": ("ఉపమొత్తం (స్థూలం)", "उप-योग (सकल)", "ذیلی کل (مجموعی)"),
    "Total Discount": ("మొత్తం తగ్గింపు", "कुल छूट", "کل رعایت"),
    "Total Tax": ("మొత్తం పన్ను", "कुल कर", "کل ٹیکس"),
    "Final Invoice Amount (Net)": ("తుది బిల్లు మొత్తం", "अंतिम बिल राशि (शुद्ध)", "حتمی بل کی رقم"),
    "Balance Due": ("చెల్లించాల్సిన బాకీ", "बकाया राशि", "واجب الادا رقم"),
    "Finalized": ("ఖరారు చేయబడింది", "अंतिम रूप दिया गया", "حتمی کیا گیا"),
    "Cancelled": ("రద్దయింది", "रद्द किया गया", "منسوخ"),
}
for index, language in enumerate(("te", "hi", "ur")):
    LABELS[language].update({key: values[index] for key, values in ADDITIONAL_LABELS.items()})


def render_regional_pdf(*, hospital_name, hospital_lines, title, reference, metadata,
                        sections, summary, notes, watermark, presentation):
    language = presentation["language"]
    labels = LABELS.get(language, {})
    def clean(value):
        text = unescape(str(value if value is not None else "—"))
        return labels.get(text, text)

    class Document(FPDF):
        def footer(self):
            self.set_y(-14)
            self.set_font("regional", size=8)
            self.set_text_color(71, 85, 105)
            self.multi_cell(0, 4, clean(presentation.get("footer") or reference) + " • " + str(self.page_no()), align="C")

    def document_title(value):
        # Invoice type codes are preserved as identifiers.
        parts = str(value).split()
        if len(parts) == 3 and parts[0] in ("PATIENT", "DRAFT", "CANCELLED") and parts[1] in ("OPD", "OTHER") and parts[2] == "INVOICE":
            prefixes = {
                "te": {"PATIENT": "రోగి", "DRAFT": "ముసాయిదా", "CANCELLED": "రద్దైన"},
                "hi": {"PATIENT": "रोगी", "DRAFT": "प्रारूप", "CANCELLED": "रद्द"},
                "ur": {"PATIENT": "مریض", "DRAFT": "مسودہ", "CANCELLED": "منسوخ"},
            }
            invoice = {"te": "బిల్లు", "hi": "बिल", "ur": "بل"}[language]
            return f"{prefixes[language][parts[0]]} {parts[1]} {invoice}"
        return clean(value)

    pdf = Document()
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(True, margin=20)
    pdf.add_font("regional", fname=presentation["font_path"])
    pdf.add_font("latin", fname=str(FONT_DIR / "NotoSans-Regular.ttf"))
    pdf.set_fallback_fonts(["latin"])
    pdf.set_text_shaping(True)
    pdf.set_title(document_title(title))
    pdf.add_page()
    def line(value, size=10, color=(30, 41, 59)):
        if value:
            pdf.set_font("regional", size=size)
            pdf.set_text_color(*color)
            pdf.multi_cell(0, 5 if size < 14 else 8, clean(value), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    def rgb(value, fallback):
        try:
            return tuple(int(value[i:i+2], 16) for i in (1, 3, 5)) if len(value) == 7 else fallback
        except (ValueError, TypeError):
            return fallback
    navy = rgb(presentation.get("primary_color", "#102D43"), (16, 45, 67))
    teal = rgb(presentation.get("accent_color", "#087F80"), (8, 127, 128))
    if presentation.get("logo_png"):
        pdf.image(BytesIO(presentation["logo_png"]), w=35)
        pdf.ln(3)
    line(presentation.get("display_name") or hospital_name, 15, navy)
    for value in [*hospital_lines, presentation.get("contact_line"), presentation.get("header")]:
        line(value, 8)
    line(document_title(title), 13, teal)
    if watermark:
        line(watermark, 10, (170, 35, 35))
    pdf.ln(3)

    def table(headers, rows, widths=None, shaded_header=True):
        if not headers:
            return
        count = len(headers)
        weights = tuple(widths) if widths and len(widths) == count else tuple([1] * count)
        pdf.set_font("regional", size=8)
        pdf.set_text_color(20, 35, 48)
        pdf.set_draw_color(203, 213, 225)
        with pdf.table(col_widths=weights, line_height=5, first_row_as_headings=shaded_header,
                       headings_style=FontFace(), padding=1, width=pdf.epw) as tbl:
            all_rows = ([headers] if shaded_header else []) + list(rows)
            for values in all_rows:
                row = tbl.row()
                for i in range(count):
                    row.cell(clean(values[i]) if i < len(values) else "")
        pdf.ln(3)

    if metadata:
        table(["", ""], metadata, (1, 3), False)
    for section_title, headers, rows, widths in sections:
        line(section_title, 12, teal)
        table(headers, rows or [["—"]], widths)
    if summary:
        table(["", ""], summary, (2, 1), False)
    for note in notes:
        line(note, 8)
    return bytes(pdf.output())
