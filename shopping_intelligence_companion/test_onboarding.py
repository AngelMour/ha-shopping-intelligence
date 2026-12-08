import unittest
from onboarding import onboarding_section

class OnboardingTests(unittest.TestCase):
    def test_new_user(self):
        page = onboarding_section([])
        self.assertIn("Not started", page)
        self.assertIn("https://www.walmart.com/orders", page)
        self.assertIn("docs/walmart-import.md#set-up-the-collector-on-windows", page)
        self.assertIn("Pairing is a separate step", page)
        self.assertNotIn('type="password"', page)

    def test_label_is_not_authorization(self):
        page = onboarding_section([{"retailer":"walmart","label":"<script>"}])
        self.assertIn("Account label created", page)
        self.assertIn("does not authorize this app", page)
        self.assertNotIn("<script>", page)

    def test_other_retailer_does_not_advance_setup(self):
        self.assertIn("Not started", onboarding_section([{"retailer":"costco"}]))
