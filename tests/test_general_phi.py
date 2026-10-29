"""Synthetic fixtures only. Never copy patient data into the test suite."""
import unittest

from mask_data.core import detect, mask_text


class GeneralPhiTests(unittest.TestCase):
    def test_provider_org_and_english_labels_masked(self):
        cases = [
            ("Doktor Adı Soyadı: Selim Hekim\nBulgular: Normal", ["Selim Hekim"], ["Bulgular: Normal"]),
            ("Hastane Adı: Acıbadem Hastanesi\nTanı: Kontrol", ["Acıbadem Hastanesi"], ["Tanı: Kontrol"]),
            ("Patient Name: John Smith\nDoctor: Jane Doe", ["John Smith", "Jane Doe"], []),
        ]
        for text, secrets, kept in cases:
            with self.subTest(text=text):
                masked = mask_text(text)
                for value in secrets:
                    self.assertNotIn(value, masked)
                for value in kept:
                    self.assertIn(value, masked)

    def test_dense_single_line_multiple_fields(self):
        text = "PATIENT NAME: Jonathan Miller MRN: 4829746\nDIAGNOSIS: Type 2 Diabetes Mellitus"
        masked = mask_text(text)
        self.assertNotIn("Jonathan Miller", masked)
        self.assertNotIn("4829746", masked)
        self.assertIn("Type 2 Diabetes Mellitus", masked)

    def test_standalone_prefixed_identifiers(self):
        masked = mask_text("Kayit HOSP54232899 ve DR4807C ile geldi.")
        self.assertNotIn("HOSP54232899", masked)
        self.assertNotIn("DR4807C", masked)

    def test_ssn_and_narrative_age(self):
        findings = {item.kind for item in detect("SSN 567-45-5412, hasta 46-year-old.")}
        self.assertIn("SSN", findings)
        self.assertIn("AGE", findings)


if __name__ == "__main__":
    unittest.main()
