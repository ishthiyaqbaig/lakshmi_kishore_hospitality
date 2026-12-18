from django.test import SimpleTestCase

from .constants import BASELINE_ROLES, V4_PORTALS


class IamConstantsTests(SimpleTestCase):
    def test_baseline_roles_count_and_codes(self):
        self.assertEqual(len(BASELINE_ROLES), 17)
        codes = [r[0] for r in BASELINE_ROLES]
        self.assertEqual(codes[0], "R-01")
        self.assertEqual(codes[-1], "R-17")

    def test_v4_portals_count_and_public_grant_flag(self):
        self.assertEqual(len(V4_PORTALS), 24)
        public = [p for p in V4_PORTALS if p["audience"] == "public"]
        self.assertEqual(len(public), 1)
        self.assertFalse(public[0]["requires_grant"])
        for portal in V4_PORTALS:
            if portal["audience"] != "public":
                self.assertTrue(portal["requires_grant"])
