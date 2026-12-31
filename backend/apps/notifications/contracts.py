"""Typed FR-COM integration contracts and approved EN/TE/UR zero-PHI default templates."""

from __future__ import annotations

FR_COM_OUTBOX_EVENTS = (
    "com.dispatch.requested.v1",
    "com.dispatch.failed.v1",
    "com.announcement.published.v1",
)

FR_COM_SUBSCRIBED_DOMAIN_EVENTS = {
    "APT": ("apt.requested", "apt.confirmed", "apt.rejected", "apt.rescheduled", "apt.cancelled", "apt.reminder"),
    "QUE": ("que.checked_in", "que.called", "que.recalled"),
    "QUE": ("que.checked_in", "que.called", "que.recalled", "que.cancelled"),
    "POR": ("por.patient_context_alert", "opd.followup_reminder"),
    "WEB": ("web.enquiry_received", "apt.requested"),
    "TEL": ("tel.booking_requested", "tel.session_ready", "tel.session_completed"),
    "RUR": ("rur.camp_registered", "rur.referral_created", "rur.token_announced"),
    "LAB": ("lab.order_created", "lab.report_released", "lab.result_critical"),
    "RAD": ("rad.report_released",),
    "PAY": ("pay.payment_recorded", "pay.refund_requested", "pay.refund_approved", "pay.refund_rejected", "pay.refund_completed"),
    "INV": ("inv.low_stock_alert",),
    "AST": ("ast.maintenance_alert",),
}

FR_COM_PENDING_DEPENDENCY_GAPS = (
    "External transports require approved provider configuration and delivery evidence.",
    "Reminder timing and translation approval require hospital configuration.",
)

# Strictly zero-PHI / zero-confidential-clinical-detail templates in English, Telugu & Urdu.
APPROVED_DEFAULT_TEMPLATES: tuple[dict[str, str], ...] = (
    # 1. Appointment confirmations / reminders
    {
        "template_code": "APT_CONFIRM_DEFAULT",
        "event_type": "apt.confirmed",
        "language": "en",
        "subject_template": "Appointment Confirmed ({ref})",
        "body_template": "Your hospital visit is scheduled on {date} at {time} in {department}. Reference: {ref}.",
    },
    {
        "template_code": "APT_CONFIRM_DEFAULT",
        "event_type": "apt.confirmed",
        "language": "te",
        "subject_template": "అపాయింట్‌మెంట్ నిర్ధారణ ({ref})",
        "body_template": "{department} విభాగంలో {date} తేదీన {time} కు మీ అపాయింట్‌మెంట్ నిర్ధారించబడింది. రిఫరెన్స్: {ref}.",
    },
    {
        "template_code": "APT_CONFIRM_DEFAULT",
        "event_type": "apt.confirmed",
        "language": "ur",
        "subject_template": "ملاقات کی تصدیق ({ref})",
        "body_template": "{department} شعبہ میں {date} کو {time} بجے آپ کی ملاقات مقرر ہے۔ حوالہ: {ref}۔",
    },
    {
        "template_code": "APT_REMINDER_DEFAULT",
        "event_type": "apt.reminder",
        "language": "en",
        "subject_template": "Appointment Reminder ({ref})",
        "body_template": "Reminder: Visit scheduled on {date} at {time} in {department}. Reference: {ref}.",
    },
    {
        "template_code": "APT_REMINDER_DEFAULT",
        "event_type": "apt.reminder",
        "language": "te",
        "subject_template": "అపాయింట్‌మెంట్ రిమైండర్ ({ref})",
        "body_template": "జ్ఞాపిక: {department} లో {date} న {time} కు మీ సందర్శన ఉంది. రిఫరెన్స్: {ref}.",
    },
    {
        "template_code": "APT_REMINDER_DEFAULT",
        "event_type": "apt.reminder",
        "language": "ur",
        "subject_template": "ملاقات کی یاددہانی ({ref})",
        "body_template": "یاددہانی: {department} میں {date} کو {time} بجے آپ کا وزٹ مقرر ہے۔ حوالہ: {ref}۔",
    },
    # 2. Queue / token notifications
    {
        "template_code": "QUE_CALLED_DEFAULT",
        "event_type": "que.called",
        "language": "en",
        "subject_template": "Queue Token {token}",
        "body_template": "Token {token} is now called at {counter} ({department}).",
    },
    {
        "template_code": "QUE_CALLED_DEFAULT",
        "event_type": "que.called",
        "language": "te",
        "subject_template": "క్యూ టోకెన్ {token}",
        "body_template": "టోకెన్ {token} ను {department} లోని {counter} వద్ద పిలుస్తున్నారు.",
    },
    {
        "template_code": "QUE_CALLED_DEFAULT",
        "event_type": "que.called",
        "language": "ur",
        "subject_template": "قطار ٹوکن {token}",
        "body_template": "ٹوکن {token} کو {department} کے {counter} پر بلایا جا رہا ہے۔",
    },
    # 3. Report availability notices (zero clinical findings)
    {
        "template_code": "LAB_REPORT_READY_DEFAULT",
        "event_type": "lab.report_released",
        "language": "en",
        "subject_template": "Diagnostic Report Ready ({ref})",
        "body_template": "Your laboratory report ({ref}) is ready in the NextCare Patient Portal.",
    },
    {
        "template_code": "LAB_REPORT_READY_DEFAULT",
        "event_type": "lab.report_released",
        "language": "te",
        "subject_template": "ల్యాబ్ రిపోర్ట్ సిద్ధంగా ఉంది ({ref})",
        "body_template": "మీ ల్యాబ్ రిపోర్ట్ ({ref}) నెక్స్ట్‌కేర్ పేషెంట్ పోర్టల్‌లో అందుబాటులో ఉంది.",
    },
    {
        "template_code": "LAB_REPORT_READY_DEFAULT",
        "event_type": "lab.report_released",
        "language": "ur",
        "subject_template": "لیب رپورٹ تیار ہے ({ref})",
        "body_template": "آپ کی لیب رپورٹ ({ref}) نیکسٹ کیئر پیشنٹ پورٹل پر دستیاب ہے۔",
    },
    {
        "template_code": "RAD_REPORT_READY_DEFAULT",
        "event_type": "rad.report_released",
        "language": "en",
        "subject_template": "Imaging Report Ready ({ref})",
        "body_template": "Your radiology report ({ref}) is ready in the NextCare Patient Portal.",
    },
    {
        "template_code": "RAD_REPORT_READY_DEFAULT",
        "event_type": "rad.report_released",
        "language": "te",
        "subject_template": "రేడియాలజీ రిపోర్ట్ సిద్ధంగా ఉంది ({ref})",
        "body_template": "మీ రేడియాలజీ రిపోర్ట్ ({ref}) పేషెంట్ పోర్టల్‌లో సిద్ధంగా ఉంది.",
    },
    {
        "template_code": "RAD_REPORT_READY_DEFAULT",
        "event_type": "rad.report_released",
        "language": "ur",
        "subject_template": "ریڈیولوجی رپورٹ تیار ہے ({ref})",
        "body_template": "آپ کی ریڈیولوجی رپورٹ ({ref}) پیشنٹ پورٹل پر دستیاب ہے۔",
    },
    # 4. Payment confirmations & follow-up reminders
    {
        "template_code": "PAY_RECEIPT_DEFAULT",
        "event_type": "pay.payment_recorded",
        "language": "en",
        "subject_template": "Payment Receipt {receipt}",
        "body_template": "Payment of INR {amount} received against receipt {receipt}.",
    },
    {
        "template_code": "PAY_RECEIPT_DEFAULT",
        "event_type": "pay.payment_recorded",
        "language": "te",
        "subject_template": "చెల్లింపు రసీదు {receipt}",
        "body_template": "రసీదు {receipt} పై రూ. {amount} చెల్లింపు స్వీకరించబడింది.",
    },
    {
        "template_code": "PAY_RECEIPT_DEFAULT",
        "event_type": "pay.payment_recorded",
        "language": "ur",
        "subject_template": "ادائیگی کی رسید {receipt}",
        "body_template": "رسید {receipt} کے تحت {amount} روپے کی ادائیگی موصول ہوئی۔",
    },
    {
        "template_code": "OPD_FOLLOWUP_DEFAULT",
        "event_type": "opd.followup_reminder",
        "language": "en",
        "subject_template": "Follow-Up Visit Reminder ({ref})",
        "body_template": "Follow-up visit reminder on {date} at {department}. Reference: {ref}.",
    },
    {
        "template_code": "OPD_FOLLOWUP_DEFAULT",
        "event_type": "opd.followup_reminder",
        "language": "te",
        "subject_template": "ఫాలో-అప్ సందర్శన జ్ఞాపిక ({ref})",
        "body_template": "{department} లో {date} తేదీన మీ ఫాలో-అప్ సందర్శన ఉంది. రిఫరెన్స్: {ref}.",
    },
    {
        "template_code": "OPD_FOLLOWUP_DEFAULT",
        "event_type": "opd.followup_reminder",
        "language": "ur",
        "subject_template": "فالو اپ ملاقات کی یاددہانی ({ref})",
        "body_template": "{department} میں {date} کو آپ کی فالو اپ ملاقات ہے۔ حوالہ: {ref}۔",
    },
    # 5. Hospital announcements
    {
        "template_code": "HOSPITAL_ANNOUNCEMENT_DEFAULT",
        "event_type": "com.hospital_announcement",
        "language": "en",
        "subject_template": "Hospital Notice: {subject}",
        "body_template": "{summary}",
    },
    {
        "template_code": "HOSPITAL_ANNOUNCEMENT_DEFAULT",
        "event_type": "com.hospital_announcement",
        "language": "te",
        "subject_template": "ఆసుపత్రి ప్రకటన: {subject}",
        "body_template": "{summary}",
    },
    {
        "template_code": "HOSPITAL_ANNOUNCEMENT_DEFAULT",
        "event_type": "com.hospital_announcement",
        "language": "ur",
        "subject_template": "ہسپتال اعلان: {subject}",
        "body_template": "{summary}",
    },
    # 6. Low-stock & equipment-maintenance alerts
    {
        "template_code": "INV_LOW_STOCK_DEFAULT",
        "event_type": "inv.low_stock_alert",
        "language": "en",
        "subject_template": "Low Stock Alert: {item_code}",
        "body_template": "Inventory item {item_code} is below reorder level in {store}.",
    },
    {
        "template_code": "INV_LOW_STOCK_DEFAULT",
        "event_type": "inv.low_stock_alert",
        "language": "te",
        "subject_template": "తక్కువ స్టాక్ హెచ్చరిక: {item_code}",
        "body_template": "{store} లో {item_code} స్టాక్ కనీస స్థాయి కంటే తక్కువగా ఉంది.",
    },
    {
        "template_code": "INV_LOW_STOCK_DEFAULT",
        "event_type": "inv.low_stock_alert",
        "language": "ur",
        "subject_template": "کم اسٹاک الرٹ: {item_code}",
        "body_template": "{store} میں اسٹاک آئٹم {item_code} کم ترین حد سے نیچے ہے۔",
    },
    {
        "template_code": "AST_MAINT_DUE_DEFAULT",
        "event_type": "ast.maintenance_alert",
        "language": "en",
        "subject_template": "Equipment Maintenance Due: {asset_code}",
        "body_template": "Scheduled maintenance is due for equipment {asset_code} in {department}.",
    },
    {
        "template_code": "AST_MAINT_DUE_DEFAULT",
        "event_type": "ast.maintenance_alert",
        "language": "te",
        "subject_template": "పరికర నిర్వహణ గడువు: {asset_code}",
        "body_template": "{department} లోని పరికరం {asset_code} కు నిర్వహణ సమయం ఆసన్నమైంది.",
    },
    {
        "template_code": "AST_MAINT_DUE_DEFAULT",
        "event_type": "ast.maintenance_alert",
        "language": "ur",
        "subject_template": "آلات کی مرمت کی اطلاع: {asset_code}",
        "body_template": "{department} میں آلہ {asset_code} کی مقررہ دیکھ بھال واجب ہے۔",
    },
)
