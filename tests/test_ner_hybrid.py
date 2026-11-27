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
        ids = feeds["input_ids"][0]
        logits = np.full((1, len(ids), self._num_labels), -4.0, dtype=np.float32)
        for pos, tid in enumerate(ids):
            lbl = self._label_by_id.get(int(tid), 0)
            logits[0, pos, lbl] = 5.0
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
