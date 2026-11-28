"""Yerel ONNX NER motoru, kayar pencere, bağlam kalibrasyonu ve klinik veto testleri."""

from __future__ import annotations

import unittest

import numpy as np

from mask_data import ner
from mask_data.core import Finding, MaskPolicy, detect, mask_text
from mask_data.scoring import calibrate_findings


class _FakeInput:
    def __init__(self, name: str) -> None:
        self.name = name


class _FakeEncoding:
    def __init__(self, ids: list[int], offsets: list[tuple[int, int]]) -> None:
        self.ids = ids
        self.offsets = offsets


class _FakeTokenizer:
    def __init__(self, tokens_and_offsets: list[tuple[str, int, int]]) -> None:
        self._items = tokens_and_offsets

    def token_to_id(self, tok: str) -> int:
        return {"[CLS]": 2, "[SEP]": 3}.get(tok, 1)

    def encode(self, text: str, add_special_tokens: bool = False):
        ids = list(range(10, 10 + len(self._items)))
        offsets = [(s, e) for _, s, e in self._items]
        return _FakeEncoding(ids, offsets)


class _FakeSession:
    def __init__(self, label_by_id: dict[int, int], num_labels: int) -> None:
        self._label_by_id = label_by_id
        self._num_labels = num_labels

    def get_inputs(self):
        return [_FakeInput("input_ids"), _FakeInput("attention_mask")]

    def run(self, _outputs, feeds):
        batch_ids = feeds["input_ids"]
        bsz, seq_len = batch_ids.shape
        logits = np.full((bsz, seq_len, self._num_labels), -4.0, dtype=np.float32)
        for b in range(bsz):
            for pos, tid in enumerate(batch_ids[b]):
                lbl = self._label_by_id.get(int(tid), 0)
                logits[b, pos, lbl] = 5.0
        return [logits]


class NerUnitTests(unittest.TestCase):
    def test_sliding_window_and_kvkk_health_veto_decoding(self) -> None:
        # "Zülfikar Karahan" -> PERSON, "Behçet" -> HEALTH_DATA (veto)
        text = "Hasta Zülfikar Karahan kontrolünde Behçet sendromu izlendi."
        tokens = [
            ("Hasta", 0, 5),
            ("Zülfikar", 6, 14),
            ("Karahan", 15, 22),
            ("kontrolünde", 23, 34),
            ("Behçet", 35, 41),
            ("sendromu", 42, 50),
            ("izlendi", 51, 58),
        ]
        id2label = {0: "O", 1: "B-PERSON", 2: "I-PERSON", 3: "B-HEALTH_DATA", 4: "I-HEALTH_DATA"}
        # ids: 10..16 -> 11=B-PERSON, 12=I-PERSON, 14=B-HEALTH_DATA, 15=I-HEALTH_DATA
        sess = _FakeSession({11: 1, 12: 2, 14: 3, 15: 4}, num_labels=5)
        tok = _FakeTokenizer(tokens)
        # Küçük pencere ile kayar pencere birleştirmesini zorla
        engine = ner.LocalTurkishNER(sess, tok, id2label, max_length=6, stride=2, min_score=0.50)

        res = engine.predict(text)
        self.assertEqual(len(res.findings), 1)
        self.assertEqual(res.findings[0].kind, "PERSON")
        self.assertEqual(res.findings[0].value, "Zülfikar Karahan")
        self.assertEqual(len(res.clinical_spans), 1)
        self.assertEqual(res.clinical_spans[0][2], "HEALTH_DATA")

    def test_context_scorer_boosts_person_and_vetoes_clinical_eponym(self) -> None:
        text = "Sayın Zülfikar Karahan için Behçet hastalığı ve 500 mg Parol değerlendirildi."
        p_start = text.index("Zülfikar Karahan")
        b_start = text.index("Behçet")
        candidates = [
            Finding(p_start, p_start + len("Zülfikar Karahan"), "PERSON", "Zülfikar Karahan", confidence=0.55, source="ner"),
            Finding(b_start, b_start + len("Behçet"), "PERSON", "Behçet", confidence=0.72, source="ner"),
        ]
        calibrated = calibrate_findings(text, candidates, clinical_spans=[])
        values = {item.value for item in calibrated}
        self.assertIn("Zülfikar Karahan", values)
        self.assertNotIn("Behçet", values)
        boosted = next(item for item in calibrated if item.value == "Zülfikar Karahan")
        self.assertGreater(boosted.confidence, 0.70)

    def test_fast_path_skips_numeric_short_and_placeholder_inputs(self) -> None:
        self.assertTrue(ner._should_skip_ner(""))
        self.assertTrue(ner._should_skip_ner("37.8"))
        self.assertTrue(ner._should_skip_ner("U/L"))
        self.assertTrue(ner._should_skip_ner("P-1042"))
        self.assertTrue(ner._should_skip_ner("[PERSON] [TCKN]"))
        self.assertFalse(ner._should_skip_ner("Hasta Ayşe Yılmaz"))

    def test_modernbert_kvkk_schema_decoding_and_batched_windows(self) -> None:
        text = "Hasta Şemseddin Karakoç için Parkinson sendromu ekarte edildi."
        tokens = [
            ("Hasta", 0, 5),
            (" Şemseddin", 5, 15),
            (" Karakoç", 15, 23),
            (" için", 23, 28),
            (" Parkinson", 28, 38),
            (" sendromu", 38, 47),
            (" ekarte", 47, 54),
            (" edildi", 54, 61),
        ]
        id2label = {
            0: "O",
            1: "B-KISI_AD_SOYAD",
            2: "I-KISI_AD_SOYAD",
            3: "B-SAGLIK_BILGISI",
            4: "I-SAGLIK_BILGISI",
        }
        sess = _FakeSession({11: 1, 12: 2, 14: 3, 15: 4}, num_labels=5)
        tok = _FakeTokenizer(tokens)
        engine = ner.LocalTurkishNER(sess, tok, id2label, max_length=6, stride=2, min_score=0.50, window_batch_size=2)
        res = engine.predict(text)
        self.assertEqual(len(res.findings), 1)
        self.assertEqual(res.findings[0].kind, "PERSON")
        self.assertEqual(res.findings[0].value, "Şemseddin Karakoç")
        self.assertEqual(res.findings[0].rule_id, "ner_kisi_ad_soyad")
        self.assertEqual(len(res.clinical_spans), 1)
        self.assertEqual(res.clinical_spans[0][2], "SAGLIK_BILGISI")

    def test_rule_regressions_org_newline_address_prose_and_title_person(self) -> None:
        text = (
            "FİZİKİ MUAYENE: HER İKİ ALT KONKA HİPERTROFİK, MUKOZA SOLUK.\n"
            "ACİL TIP POLİKLİNİĞİ - DETAY GÖRÜNTÜLE\n"
            "İşyeri Adresi: Mansuroğlu Mahallesi 286/4 Sokak No:12 Bayraklı İzmir\n"
            "Sosyal Güvenlik Kurumu ve 6698 sayılı KVKK hükümleri kapsamında düzenlenmiştir.\n"
            "İşbu sözleşme Türk Ticaret Kanunu uyarınca imza altına alınmıştır.\n"
        )
        masked = mask_text(text, policy=MaskPolicy(use_ner=False))
        self.assertNotIn("Mansuroğlu Mahallesi", masked)
        self.assertIn("ALT KONKA", masked)
        self.assertIn("ACİL TIP POLİKLİNİĞİ", masked)
        self.assertIn("Sosyal Güvenlik Kurumu", masked)
        self.assertIn("6698 sayılı KVKK", masked)
        self.assertIn("Türk Ticaret Kanunu", masked)

        # Unvanlı NER kişi adayları (Prof. Dr. ...) yanlışlıkla ADMIN_CAPS cezası almamalı
        p_text = "Takibi Prof. Dr. Abdülkadir Gündoğdu tarafından devralındı."
        p_start = p_text.index("Prof. Dr. Abdülkadir Gündoğdu")
        cand = [
            Finding(
                p_start,
                p_start + len("Prof. Dr. Abdülkadir Gündoğdu"),
                "PERSON",
                "Prof. Dr. Abdülkadir Gündoğdu",
                confidence=0.82,
                source="ner",
                rule_id="ner_kisi_ad_soyad",
            )
        ]
        calibrated = calibrate_findings(p_text, cand)
        self.assertEqual(len(calibrated), 1)

    def test_precision_filters_block_absurd_form_prose_and_short_code_fps(self) -> None:
        text = (
            "Web adresi üzerinden sisteme girmenizi sağlayacak olan bilgiler paylaşılmıştır.\n"
            "Adres:\nMERSİS No\nTicaret\n"
            "Adı: Okulu\n"
            "Belge No: 43 12\n"
            "MANİSA CELAL BAYAR ÜNİVERSİTESİ\n"
            "Çalışma ve Sosyal Güvenlik Bakanlığı tarafından onaylanmıştır.\n"
        )
        findings = detect(text, policy=MaskPolicy(use_ner=False))
        values = [f.value for f in findings]
        self.assertFalse(any("sisteme girmenizi" in v for v in values), values)
        self.assertFalse(any("MERSİS" in v for v in values), values)
        self.assertFalse(any(v == "Okulu" for v in values), values)
        self.assertFalse(any(v == "43 12" for v in values), values)
        self.assertFalse(any("CELAL BAYAR" in v and f.kind == "PERSON" for f in findings for v in [f.value]), values)

        # Kısa 4 karakterlik NER IDENTIFIER ("ME60") ve bakanlık NER ORGANIZATION elenmeli
        ner_cands = [
            Finding(0, 4, "IDENTIFIER", "ME60", confidence=0.64, source="ner", rule_id="ner_kimlik_belge_no"),
            Finding(10, 36, "ORGANIZATION", "Çalışma ve Sosyal Güvenlik", confidence=0.76, source="ner", rule_id="ner_tuzel_kisi"),
            Finding(40, 50, "ADDRESS", "CUMHURİYET", confidence=0.63, source="ner", rule_id="ner_adres"),
        ]
        sample = "ME60      Çalışma ve Sosyal Güvenlik    CUMHURİYET belgesi"
        self.assertEqual(calibrate_findings(sample, ner_cands), [])


@unittest.skipUnless(ner.available(), "Yerel Türkçe NER ONNX modeli kurulu değil")
class RealOnnxNerIntegrationTests(unittest.TestCase):
    def test_real_ner_catches_unlabelled_rare_names_and_addresses_while_keeping_clinical(self) -> None:
        text = (
            "Konsültasyon notu: Hasta Şemseddin Karakoç bugün polikliniğe başvurdu.\n"
            "İkamet bilgisi olarak Bostanlı Mahallesi Cemal Gürsel Caddesi Karşıyaka İzmir belirtildi.\n"
            "Muayenede Behçet hastalığı şüphesi ekarte edildi; ALT 42 U/L ve 500 mg Parol önerildi.\n"
        )
        findings = detect(text, policy=MaskPolicy(use_ner=True))
        masked = mask_text(text, findings)

        # Gazetteer'da olmayan nadir isim ve etiketsiz adres yakalanmalı
        self.assertNotIn("Şemseddin", masked)
        self.assertNotIn("Karakoç", masked)
        self.assertNotIn("Bostanlı", masked)
        # Klinik içerik korunmalı
        self.assertIn("Behçet", masked)
        self.assertIn("ALT 42 U/L", masked)
        self.assertIn("500 mg Parol", masked)


if __name__ == "__main__":
    unittest.main()
