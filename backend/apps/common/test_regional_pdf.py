import re
import unittest
from pathlib import Path

from apps.common.regional_pdf import FONT_DIR, render_regional_pdf


class RegionalPdfTests(unittest.TestCase):
    def test_regional_scripts_embed_fonts_and_paginate(self):
        cases = (
            ("te", "NotoSansTelugu", "\u0c30\u0c4b\u0c17\u0c3f"),
            ("hi", "NotoSansDevanagari", "\u0930\u094b\u0917\u0940"),
            ("ur", "NotoNaskhArabic", "\u0645\u0631\u06cc\u0636"),
        )
        for language, font, text in cases:
            with self.subTest(language=language):
                content = render_regional_pdf(hospital_name=text, hospital_lines=["NextCare"],
                    title="Prescription", reference="TEST", metadata=[("Patient Name", text)],
                    sections=[("Items", ["Dose", "Instructions"], [[text, "10 mg"]] * 60, None)],
                    summary=[("Total", "60")], notes=[], watermark=None,
                    presentation={"language": language, "font_path": str(FONT_DIR / (font + "-Regular.ttf"))})
                self.assertTrue(content.startswith(b"%PDF"))
                self.assertIn(b"/ToUnicode", content)
                self.assertIn(b"/FontFile2", content)
                self.assertGreater(len(re.findall(rb"/Type /Page\b", content)), 1)
