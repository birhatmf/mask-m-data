"""Adres tespiti testleri: format matrisi + negatifler."""

from __future__ import annotations

import unittest

from mask_data.addresses import find_addresses


# (ad, metin, bulgunun içinde geçmesi gereken çapa)
TR_CASES = [
    ("ilce konut", "Atatürk Mah. Cumhuriyet Cad. No: 12 İç Kapı: 3 34710 Kadıköy/İstanbul", "No: 12"),
    ("site blok", "Örnek Mah. Gül Cad. Yeşil Sitesi A Blok No: 5/7 Kadıköy/İstanbul", "Sitesi"),
    ("plaza", "Merkez Mah. Barbaros Bulv. Kule Plaza No: 12 Kat: 5 Daire/Ofis: 3 Beşiktaş/İstanbul", "Bulv"),
    ("cikmaz", "Örnek Mah. Papatya Çıkmazı No: 8 Üsküdar/İstanbul", "Çıkmazı"),
    ("koy mevkii", "Köy Mah. Karşıyaka Mevkii No: 3 Çekmeköy/İstanbul", "Mevkii"),
    ("kume evleri", "Örnek Mah. Güney Küme Evleri No: 7 Beykoz/İstanbul", "Küme Evleri"),
    ("osb", "Dudullu OSB Mah. 1. Cad. No: 15 Ümraniye/İstanbul", "OSB"),
    ("osb parsel", "Dudullu OSB 2. Sokak No: 4 Ada: 12 Parsel: 7 Ümraniye/İstanbul", "Parsel"),
    ("kss", "Örnek San. Sit. A Blok No: 24 İkitelli/İstanbul", "San. Sit."),
    ("avm", "Örnek Mah. Bağdat Cad. Marmara AVM No: 30 Zemin Kat Mağaza No: 5 Maltepe/İstanbul", "AVM"),
    ("kampus", "İstanbul Üniversitesi Avcılar Yerleşkesi, Mühendislik Fakültesi, B Blok Oda: 210 34320 Avcılar/İstanbul", "Yerleşkesi"),
    ("teknopark", "Yıldız Teknopark, B Blok Kat: 3 Ofis No: 305, İstanbul/İstanbul", "Teknopark"),
    ("terminal", "İstanbul Havalimanı, Dış Hatlar Terminali, Giden Yolcu Katı, Kapı: 12 / Ofis: 4 Arnavutköy/İstanbul", "Terminal"),
    ("serbest", "İstanbul Serbest Bölge Şubesi, 1. Sokak No: 8 Tuzla/İstanbul", "Serbest Bölge"),
    ("hastane", "Şehir Hastanesi, A Kule Binası, 3. Kat, Kardiyoloji Başakşehir/İstanbul", "Binası"),
    ("pk", "P.K. 123, Kadıköy PTT Merkez Müdürlüğü 34710 Kadıköy/İstanbul", "P.K. 123"),
    ("postrestant", "Ali Veli, Postrestant, Kadıköy PTT Şube, Kadıköy/İstanbul", "Postrestant"),
    ("kargo", "Kargo Dolap K-123, Migros AVM, Örnek Mahalle, Kadıköy/İstanbul", "Dolap K-123"),
    ("is hani", "Örnek Mah. Atatürk Cad. Gül Hanı No: 9 Asma Kat No: 2 Beyoğlu/İstanbul", "Hanı"),
    ("carsi", "Kapalıçarşı, Kavaflar Sok. No: 15 Fatih/İstanbul", "Sok."),
    ("marina", "Örnek Marina, B İskelesi, Mavi Yat, Bodrum/Muğla", "Marina"),
    ("km", "D100 Karayolu 12. Km, Dinlenme Tesisi, Gebze/Kocaeli", "12. Km"),
    ("yazlik", "Örnek Köy, Yazlık Site, Ada: 5, Parsel: 12, No: 8, Çeşme/İzmir", "Ada: 5"),
    ("askeri", "1. Tugay Komutanlığı, Kışla, Ankara/Ankara", "Tugay"),
]

INTL_CASES = [
    ("US", "1200 N Maple Ave NW, Washington, DC 20001", "20001"),
    ("US zip4", "500 Main St Apt 4B, Springfield, IL 62701-1234", "62701-1234"),
    ("US po", "P.O. Box 1234, Austin, TX 78701", "P.O. Box"),
    ("US rr", "RR 2 Box 15, Lincoln, NE 68502", "RR 2 Box"),
    ("CA", "123 Main Street, Toronto, ON M5V 2T6", "M5V 2T6"),
    ("CA fr", "45 rue Sainte-Catherine, Montréal, QC H2X 1Z4", "H2X 1Z4"),
    ("AU", "10 George Street, Sydney NSW 2000", "NSW 2000"),
    ("AU unit", "5/12 Beach Road, Bondi NSW 2026", "NSW 2026"),
    ("NZ", "12 Queen Street, Auckland 1010", "Street"),
    ("UK", "10 Downing Street, Westminster, London SW1A 2AA", "SW1A 2AA"),
    ("UK named", "Rose Cottage, High Street, Chipping Norton OX7 5AA", "OX7 5AA"),
    ("UK flat", "Flat 3, 22 Baker Street, London NW1 6XE", "NW1 6XE"),
    ("IE", "10 Main Street, Dublin, Co. Dublin, D02 X285", "D02 X285"),
    ("DE", "Hauptstraße 12, 10115 Berlin", "10115"),
    ("CH", "Bahnhofstrasse 5, 8001 Zürich", "8001"),
    ("FR", "12 rue de Rivoli, 75001 PARIS", "75001"),
    ("NL", "Damrak 1, 1012 AB Amsterdam", "1012 AB"),
    ("BE", "Rue Neuve 5 bus 3, 1000 Bruxelles", "1000"),
    ("ES", "Calle Mayor 10, 28013 Madrid", "28013"),
    ("IT", "Via Roma 25, 00184 Roma RM", "00184"),
    ("SE", "Storgatan 12, 111 22 Stockholm", "111 22"),
    ("PL", "ul. Marszałkowska 10/5, 00-001 Warszawa", "00-001"),
    ("CZ", "Národní 1010/22, 110 00 Praha 1", "110 00"),
    ("GR", "Ermou 10, 105 63 ΑΘΗΝΑ", "105 63"),
]

NEGATIVES = [
    "ALT 37.8 U/L 5 - 45",
    "0.8 mg",
    "19.05.2024",
    "TC Kimlik No: 12345678901",
    "1 x 100 ml",
    "Hemoglobin 13.5 g/L",
    "Sodyum 140 mmol/L",
    "Üre 45 mg/dL",
    "Doğum Tarihi: 1990-02-01",
    "Toplam 12345 TL",
    "Toplam 12345 ADET",
    "Toplam tutar 12345 TRY",
    "Kod: 12345",
    "Hasta 2024 yılında geldi.",
]


class AddressDetectionTests(unittest.TestCase):
    def test_turkish_formats(self) -> None:
        for name, text, needle in TR_CASES:
            with self.subTest(format=name):
                found = find_addresses(text)
                self.assertTrue(found, f"{name}: adres bulunamadı")
                joined = " ".join(item.value for item in found)
                self.assertIn(needle, joined, f"{name}: çapa '{needle}' bulgu içinde yok")

    def test_international_formats(self) -> None:
        for name, text, needle in INTL_CASES:
            with self.subTest(format=name):
                found = find_addresses(text)
                self.assertTrue(found, f"{name}: adres bulunamadı")
                joined = " ".join(item.value for item in found)
                self.assertIn(needle, joined, f"{name}: çapa '{needle}' bulgu içinde yok")

    def test_clinical_text_not_matched(self) -> None:
        for text in NEGATIVES:
            with self.subTest(text=text):
                self.assertEqual(find_addresses(text), [], f"yanlış pozitif: {text!r}")

    def test_labelled_address_does_not_swallow_diagnosis(self) -> None:
        text = "Adres: Örnek Mahallesi\nTest Sokak No: 12\nKadıköy / İstanbul\nTanı: Kontrol"
        found = find_addresses(text)
        self.assertTrue(found)
        for item in found:
            self.assertNotIn("Tanı", item.value)
            self.assertNotIn("Kontrol", item.value)


if __name__ == "__main__":
    unittest.main()
