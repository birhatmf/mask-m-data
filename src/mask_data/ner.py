"""Yerel, PyTorch gerektirmeyen Türkçe PII/PHI NER motoru (onnxruntime + tokenizers).

Desteklenen ONNX model şemaları (`config.json` içindeki `id2label` üzerinden otomatik tanınır):
- `ytu-ce-cosmos/modernbert-tr-pii-ner` (Apache 2.0): 25 KVKK sınıfı (KISI_AD_SOYAD, ADRES, TUZEL_KISI, SAGLIK_BILGISI vb.)
- `ersanbil/kvkk-pii-ner` (Apache 2.0): PERSON, ADDRESS, ORG_COMPANY, TAX_OFFICE + HEALTH_DATA (klinik koruma)
- `akdeniz27/bert-base-turkish-cased-ner-quantized` (MIT): PER, ORG, LOC

Özellikler:
- Çalışma zamanında sıfır ağ erişimi; yalnızca yerel `models.resolve_ner_model_dir()` üzerinden yüklenir.
- 512 token kayar pencere (128 token örtüşme) ve toplu (batched) pencere çıkarımı ile uzun epikrizleri hızlı tarar.
- `tokenizers` `offsets` eşlemesiyle hem WordPiece (BERTurk) hem ByteLevel-BPE (ModernBERT) parçalarını
  orijinal metin indekslerine kaymasız bağlar.
- Kısa/sayısal/placeholder metinler için sıfır maliyetli hızlı atlama (fast-path) ve kısa metin önbelleği içerir.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .core import Finding
from .models import resolve_ner_model_dir, resolve_ner_onnx_file

logger = logging.getLogger(__name__)

# Model etiketlerini mask-data türlerine eşler.
# HEALTH_DATA / SAGLIK_BILGISI / ILAC / HASTALIK gibi klinik etiketler PII sayılmaz;
# klinik koruma (veto) aralığı olarak döner.
PII_LABEL_MAP: dict[str, str] = {
    # Klasik Türkçe NER / ersanbil KVKK / berturk-kvkk
    "PER": "PERSON",
    "PERSON": "PERSON",
    "NAME": "PERSON",
    "LOC": "ADDRESS",
    "LOCATION": "ADDRESS",
    "ADDRESS": "ADDRESS",
    "ORG": "ORGANIZATION",
    "ORGANIZATION": "ORGANIZATION",
    "ORGANISATION": "ORGANIZATION",
    "ORG_COMPANY": "ORGANIZATION",
    "TAX_OFFICE": "ORGANIZATION",
    # ytu-ce-cosmos/modernbert-tr-pii-ner (25 KVKK etiketi)
    "KISI_AD_SOYAD": "PERSON",
    "ADRES": "ADDRESS",
    "POSTA_KODU": "ADDRESS",
    "TUZEL_KISI": "ORGANIZATION",
    "TCKN": "TCKN",
    "TELEFON": "PHONE",
    "EMAIL": "EMAIL",
    "DOGUM_TARIHI": "BIRTH_DATE",
    "IBAN_TR": "IBAN",
    "PLAKA": "IDENTIFIER",
    "PASAPORT_NO": "IDENTIFIER",
    "KIMLIK_BELGE_NO": "IDENTIFIER",
    "SURUCU_BELGESI_NO": "IDENTIFIER",
    "VKN": "IDENTIFIER",
    "MERSIS_NO": "IDENTIFIER",
    "HESAP_NO": "IDENTIFIER",
    "KART_NO": "IDENTIFIER",
    "ETTN_EFATURA_ID": "IDENTIFIER",
    "IP_ADRES": "IDENTIFIER",
    "SWIFT_BIC": "IDENTIFIER",
    # OpenMed / ai4privacy tarzı şemalar
    "FIRSTNAME": "PERSON",
    "MIDDLENAME": "PERSON",
    "LASTNAME": "PERSON",
    "STREET": "ADDRESS",
    "CITY": "ADDRESS",
    "COUNTY": "ADDRESS",
    "STATE": "ADDRESS",
    "ZIPCODE": "ADDRESS",
    "DATEOFBIRTH": "BIRTH_DATE",
    "PHONE": "PHONE",
    "IBAN": "IBAN",
}

# Doğrudan PII/KVKK alanına özel eğitilmiş etiketler (haber NER'i PER/ORG/LOC değil).
KVKK_NATIVE_LABELS: frozenset[str] = frozenset(
    {
        "KISI_AD_SOYAD",
        "ADRES",
        "POSTA_KODU",
        "TUZEL_KISI",
        "TCKN",
        "TELEFON",
        "EMAIL",
        "DOGUM_TARIHI",
        "IBAN_TR",
        "PLAKA",
        "PASAPORT_NO",
        "KIMLIK_BELGE_NO",
        "SURUCU_BELGESI_NO",
        "VKN",
        "MERSIS_NO",
        "HESAP_NO",
        "KART_NO",
        "ETTN_EFATURA_ID",
        "IP_ADRES",
        "SWIFT_BIC",
        "PERSON",
        "ADDRESS",
        "ORG_COMPANY",
        "TAX_OFFICE",
    }
)

CLINICAL_VETO_LABELS: frozenset[str] = frozenset(
    {
        "HEALTH_DATA",
        "HEALTH",
        "SAGLIK_BILGISI",
        "ILAC",
        "HASTALIK",
        "SEMPTOM",
        "ORGAN",
        "TEST",
        "DISEASE",
        "DRUG",
        "MEDICATION",
    }
)

_PLACEHOLDER_RE = re.compile(r"\[[A-Z][A-Z0-9_]{1,30}\]")
_SHORT_CACHE_MAX_CHARS = 256
_SHORT_CACHE_MAX_ITEMS = 512


@dataclass(frozen=True, slots=True)
class NerResult:
    findings: list[Finding]
    clinical_spans: list[tuple[int, int, str, float]]


def _softmax(logits):
    import numpy as np

    shifted = logits - np.max(logits, axis=-1, keepdims=True)
    exps = np.exp(shifted)
    return exps / np.sum(exps, axis=-1, keepdims=True)


def _parse_bio_tag(tag: str) -> tuple[str, str]:
    if not tag or tag == "O":
        return "O", ""
    if "-" in tag:
        prefix, label = tag.split("-", 1)
        return prefix.upper(), label.upper()
    return "B", tag.upper()


def _should_skip_ner(text: str) -> bool:
    """Sayısal, çok kısa veya yalnızca yer tutucu içeren metinlerde ONNX çıkarımını atlar."""
    stripped = text.strip()
    if len(stripped) < 4:
        return True
    # Yalnızca [PERSON], [LABELLED_VALUE] gibi maske yer tutucularından oluşan hücre/satırları atla
    without_ph = _PLACEHOLDER_RE.sub("", stripped).strip()
    if len(without_ph) < 4:
        return True
    alpha_count = sum(1 for ch in without_ph if ch.isalpha())
    # En az 4 harf yoksa (ör. "37.8", "U/L", "0-40", "2026-05-01", "P-1004") NER kişi/adres bulamaz
    if alpha_count < 4:
        return True
    return False


class LocalTurkishNER:
    """Saf `onnxruntime` + `tokenizers` tabanlı toplu kayar pencereli BIO token sınıflandırıcısı."""

    def __init__(
        self,
        session: Any,
        tokenizer: Any,
        id2label: dict[int, str],
        *,
        max_length: int = 512,
        stride: int = 128,
        min_score: float = 0.50,
        cls_id: int | None = None,
        sep_id: int | None = None,
        pad_id: int | None = None,
        window_batch_size: int = 1,
    ) -> None:
        self._session = session
        self._tokenizer = tokenizer
        self._id2label = id2label
        self._input_names = {inp.name for inp in session.get_inputs()}
        self._max_length = max(64, max_length)
        self._stride = min(stride, self._max_length // 2)
        self._min_score = min_score
        self._window_batch_size = max(1, window_batch_size)
        # CLS / SEP için 2 token rezerve et
        self._content_window = self._max_length - 2

        resolved_cls = cls_id
        if resolved_cls is None:
            resolved_cls = tokenizer.token_to_id("[CLS]")
        if resolved_cls is None:
            resolved_cls = tokenizer.token_to_id("<s>")
        self._cls_id = 2 if resolved_cls is None else int(resolved_cls)

        resolved_sep = sep_id
        if resolved_sep is None:
            resolved_sep = tokenizer.token_to_id("[SEP]")
        if resolved_sep is None:
            resolved_sep = tokenizer.token_to_id("</s>")
        self._sep_id = 3 if resolved_sep is None else int(resolved_sep)

        resolved_pad = pad_id
        if resolved_pad is None:
            resolved_pad = tokenizer.token_to_id("[PAD]")
        if resolved_pad is None:
            resolved_pad = tokenizer.token_to_id("<pad>")
        self._pad_id = 0 if resolved_pad is None else int(resolved_pad)

        self._cache_lock = threading.Lock()
        self._short_cache: OrderedDict[str, NerResult] = OrderedDict()

    @classmethod
    def from_dir(cls, model_dir: Path, min_score: float = 0.50) -> LocalTurkishNER:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        onnx_path = resolve_ner_onnx_file(model_dir)
        if onnx_path is None:
            raise FileNotFoundError(f"ONNX model dosyası bulunamadı: {model_dir}")
        config = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
        raw_id2label = config.get("id2label", {})
        id2label = {int(k): str(v) for k, v in raw_id2label.items()}
        # ModernBERT 8192 bağlam desteklese de CPU'da 512 token penceresi hem 1.5x daha hızlı
        # hem de eğitim dağılımına uyduğu için daha yüksek isabet verir.
        max_len = min(512, int(config.get("max_position_embeddings", 512)))

        tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        # Kayar pencereyi manuel yönetiyoruz; tokenizer'ın kendi truncation/padding'ini kapat.
        tokenizer.no_truncation()
        tokenizer.no_padding()

        cls_id = config.get("cls_token_id")
        if cls_id is None:
            cls_id = config.get("bos_token_id")
        sep_id = config.get("sep_token_id")
        if sep_id is None:
            sep_id = config.get("eos_token_id")
        pad_id = config.get("pad_token_id")

        sess_options = ort.SessionOptions()
        sess_options.intra_op_num_threads = max(1, min(4, os.cpu_count() or 1))
        sess_options.inter_op_num_threads = 1
        sess_options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        session = ort.InferenceSession(
            str(onnx_path),
            sess_options=sess_options,
            providers=["CPUExecutionProvider"],
        )
        return cls(
            session,
            tokenizer,
            id2label,
            max_length=max_len,
            min_score=min_score,
            cls_id=cls_id,
            sep_id=sep_id,
            pad_id=pad_id,
        )

    def _run_window(self, token_ids: list[int]):
        import numpy as np

        full_ids = [self._cls_id, *token_ids, self._sep_id]
        seq_len = len(full_ids)
        feeds: dict[str, Any] = {
            "input_ids": np.asarray([full_ids], dtype=np.int64),
        }
        if "attention_mask" in self._input_names:
            feeds["attention_mask"] = np.ones((1, seq_len), dtype=np.int64)
        if "token_type_ids" in self._input_names:
            feeds["token_type_ids"] = np.zeros((1, seq_len), dtype=np.int64)
        outputs = self._session.run(None, feeds)
        logits = outputs[0][0]  # (seq_len, num_labels)
        probs = _softmax(logits[1:-1])  # CLS ve SEP hariç
        return probs

    def _run_windows_batch(self, windows: list[list[int]]):
        """Birden çok kayar pencereyi tek ONNX çağrısında işler."""
        if len(windows) == 1:
            return [self._run_window(windows[0])]
        import numpy as np

        seqs = [[self._cls_id, *w, self._sep_id] for w in windows]
        max_len = max(len(s) for s in seqs)
        batch_size = len(seqs)
        input_ids = np.full((batch_size, max_len), self._pad_id, dtype=np.int64)
        attn_mask = np.zeros((batch_size, max_len), dtype=np.int64)
        for i, seq in enumerate(seqs):
            n = len(seq)
            input_ids[i, :n] = seq
            attn_mask[i, :n] = 1

        feeds: dict[str, Any] = {"input_ids": input_ids}
        if "attention_mask" in self._input_names:
            feeds["attention_mask"] = attn_mask
        if "token_type_ids" in self._input_names:
            feeds["token_type_ids"] = np.zeros((batch_size, max_len), dtype=np.int64)
        outputs = self._session.run(None, feeds)
        batch_logits = outputs[0]  # (batch, max_len, num_labels)
        results = []
        for i, w in enumerate(windows):
            content_len = len(w)
            results.append(_softmax(batch_logits[i, 1 : 1 + content_len]))
        return results

    def predict(self, text: str) -> NerResult:
        if not text or _should_skip_ner(text):
            return NerResult([], [])

        use_cache = len(text) <= _SHORT_CACHE_MAX_CHARS
        if use_cache:
            with self._cache_lock:
                cached = self._short_cache.get(text)
                if cached is not None:
                    self._short_cache.move_to_end(text)
                    return cached

        import numpy as np

        encoding = self._tokenizer.encode(text, add_special_tokens=False)
        ids: list[int] = list(encoding.ids)
        offsets: list[tuple[int, int]] = list(encoding.offsets)
        if not ids:
            return NerResult([], [])

        num_tokens = len(ids)
        num_labels = max(self._id2label.keys(), default=0) + 1
        best_probs = np.zeros((num_tokens, num_labels), dtype=np.float32)
        seen_counts = np.zeros(num_tokens, dtype=np.int32)

        step = max(1, self._content_window - self._stride)
        spans: list[tuple[int, int]] = []
        start_idx = 0
        while start_idx < num_tokens:
            end_idx = min(num_tokens, start_idx + self._content_window)
            spans.append((start_idx, end_idx))
            if end_idx >= num_tokens:
                break
            start_idx += step

        # Pencereleri küçük gruplar halinde (batch) çalıştır
        for b_start in range(0, len(spans), self._window_batch_size):
            batch_spans = spans[b_start : b_start + self._window_batch_size]
            batch_windows = [ids[s:e] for s, e in batch_spans]
            try:
                batch_probs = self._run_windows_batch(batch_windows)
            except Exception:  # noqa: BLE001
                # Sabit batch=1 bekleyen eski ONNX dışa aktarımları için güvenli geriye dönüş
                batch_probs = [self._run_window(w) for w in batch_windows]
            for (s, e), window_probs in zip(batch_spans, batch_probs):
                best_probs[s:e] += window_probs
                seen_counts[s:e] += 1

        avg_probs = best_probs / np.maximum(seen_counts[:, None], 1)
        pred_ids = np.argmax(avg_probs, axis=-1)
        pred_scores = np.max(avg_probs, axis=-1)

        result = self._decode_bio(text, offsets, pred_ids.tolist(), pred_scores.tolist())
        if use_cache:
            with self._cache_lock:
                self._short_cache[text] = result
                self._short_cache.move_to_end(text)
                if len(self._short_cache) > _SHORT_CACHE_MAX_ITEMS:
                    self._short_cache.popitem(last=False)
        return result

    def _decode_bio(
        self,
        text: str,
        offsets: list[tuple[int, int]],
        pred_ids: list[int],
        pred_scores: list[float],
    ) -> NerResult:
        raw_entities: list[tuple[int, int, str, float]] = []
        cur_label = ""
        cur_start = -1
        cur_end = -1
        cur_scores: list[float] = []

        def flush() -> None:
            nonlocal cur_label, cur_start, cur_end, cur_scores
            if cur_label and cur_start >= 0 and cur_end > cur_start:
                mean_score = sum(cur_scores) / max(1, len(cur_scores))
                if mean_score >= self._min_score:
                    raw_entities.append((cur_start, cur_end, cur_label, mean_score))
            cur_label = ""
            cur_start = -1
            cur_end = -1
            cur_scores = []

        for (tok_start, tok_end), label_id, score in zip(offsets, pred_ids, pred_scores):
            if tok_end <= tok_start:
                continue
            # ByteLevel-BPE tokenizer'ları (ModernBERT) başlangıç boşluğunu token offset'ine dahil edebilir
            while tok_start < tok_end and text[tok_start].isspace():
                tok_start += 1
            if tok_end <= tok_start:
                continue
            tag = self._id2label.get(label_id, "O")
            prefix, label = _parse_bio_tag(tag)
            if prefix == "O" or not label:
                # Alt-kelime (gap == 0) içinde etiket kopmasını engelle: önceki aktif varlığa bitişikse devam ettir
                if cur_label and tok_start == cur_end:
                    cur_end = tok_end
                    cur_scores.append(score * 0.85)
                else:
                    flush()
                continue

            # Aynı etiketin devamı: ASLA satır sonu (\n/\r) veya sütun (\t) üzerinden birleştirme!
            gap_text = text[cur_end:tok_start] if cur_end >= 0 and tok_start >= cur_end else ""
            same_line_gap = "\n" not in gap_text and "\r" not in gap_text and "\t" not in gap_text
            same_word_or_space = (
                cur_end >= 0
                and same_line_gap
                and (tok_start == cur_end or (len(gap_text) <= 2 and gap_text.strip() in {"", "-", "/", "'", "’", "."}))
            )
            if cur_label == label and (prefix == "I" or tok_start == cur_end) and same_word_or_space:
                cur_end = tok_end
                cur_scores.append(score)
            else:
                flush()
                cur_label = label
                cur_start = tok_start
                cur_end = tok_end
                cur_scores = [score]
        flush()

        findings: list[Finding] = []
        clinical_spans: list[tuple[int, int, str, float]] = []

        # Mevcut [PLACEHOLDER] aralıklarını maskeleme doğrulamasında asla yeniden tespit etme
        placeholder_spans = [(m.start(), m.end()) for m in _PLACEHOLDER_RE.finditer(text)]

        for start, end, label, score in raw_entities:
            # Sınır boşluklarını, dengesiz tırnakları ve noktalama taşmalarını temizle
            while start < end and (text[start].isspace() or text[start] in "\"'«»„“"):
                start += 1
            while end > start and (text[end - 1].isspace() or text[end - 1] in ",;:\"'«»„“"):
                end -= 1
            if end - start < 2:
                continue

            # Klinik veto aralıklarını kelime sınırına genişlet (ByteLevel-BPE parçalarını tam koru)
            if label in CLINICAL_VETO_LABELS:
                v_start, v_end = start, end
                while v_start > 0 and text[v_start - 1].isalnum():
                    v_start -= 1
                while v_end < len(text) and text[v_end].isalnum():
                    v_end += 1
                clinical_spans.append((v_start, v_end, label, round(float(score), 3)))
                continue

            # Kelime ortasından başlayan veya kelime ortasında biten alt-kelime (## / BPE) parçalarını atla
            if start > 0 and text[start - 1].isalnum():
                continue
            if end < len(text) and text[end].isalnum():
                continue
            # [PERSON], [LABELLED_VALUE] gibi yer tutucularla örtüşen NER çıktılarını yoksay
            if any(start < pe and ps < end for ps, pe in placeholder_spans):
                continue

            value = text[start:end]
            mapped_kind = PII_LABEL_MAP.get(label)
            if mapped_kind is None:
                continue
            # Metin tabanlı PII türlerinde en az 1 harf; kimlik/telefon türlerinde en az 1 harf veya rakam gerekir
            if mapped_kind in {"PERSON", "ADDRESS", "ORGANIZATION"}:
                if not any(ch.isalpha() for ch in value):
                    continue
            elif not any(ch.isalnum() for ch in value):
                continue

            # Dengesiz parantez veya OCR gürültü kalıntılarını ("Mal Igier)", "Müh.", "Apt.") ele
            if value.count("(") != value.count(")") or value.count("[") != value.count("]"):
                continue
            if value.endswith((".", "/", "\\")) and len(value) <= 5:
                continue
            if len(value.strip()) <= 3 and mapped_kind in {"PERSON", "ADDRESS", "ORGANIZATION"}:
                continue

            # Etiket adlarının kendisini ("T.C.", "Adı Soyadı", "Tanı") veya kod/ID benzerlerini NER ile bozma
            from .core import FIELD_LABEL, label_kind, normalize

            cleaned_val = normalize(value).strip(" \t\r\n:|-.")
            if label_kind(value) is not None or FIELD_LABEL.fullmatch(cleaned_val):
                continue
            if mapped_kind == "ORGANIZATION" and (":" in value or any(ch.isdigit() for ch in value)):
                continue

            # KVKK/PII odaklı modeller daha iyi kalibreli olasılık üretir; haber NER'i için 0.90 sönümleme uygula
            is_kvkk = label in KVKK_NATIVE_LABELS
            conf_scale = 0.96 if is_kvkk else 0.90
            findings.append(
                Finding(
                    start,
                    end,
                    mapped_kind,
                    value,
                    # Nöral model olasılıksal sinyaldir; deterministik etiket/checksum (0.94-0.98) altında kalır
                    confidence=round(min(0.88 if is_kvkk else 0.86, float(score) * conf_scale), 3),
                    source="ner",
                    rule_id=f"ner_{label.lower()}",
                )
            )
        return NerResult(findings=findings, clinical_spans=clinical_spans)


_LOCK = threading.Lock()
_CACHED_ENGINE: LocalTurkishNER | None = None
_LOAD_ATTEMPTED = False


def reset_cache() -> None:
    """Testler veya model dizini değişimi için önbelleği sıfırlar."""
    global _CACHED_ENGINE, _LOAD_ATTEMPTED
    with _LOCK:
        _CACHED_ENGINE = None
        _LOAD_ATTEMPTED = False


def _disabled() -> bool:
    return os.environ.get("MASK_DATA_DISABLE_NER") == "1"


def get_engine() -> LocalTurkishNER | None:
    global _CACHED_ENGINE, _LOAD_ATTEMPTED
    if _disabled():
        return None
    if _LOAD_ATTEMPTED:
        return _CACHED_ENGINE
    with _LOCK:
        if _LOAD_ATTEMPTED:
            return _CACHED_ENGINE
        _LOAD_ATTEMPTED = True
        model_dir = resolve_ner_model_dir()
        if model_dir is None:
            return None
        try:
            _CACHED_ENGINE = LocalTurkishNER.from_dir(model_dir)
            logger.info("Yerel Türkçe NER ONNX modeli yüklendi: %s", model_dir)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Yerel NER modeli yüklenemedi (%s); kural tabanlı moda devam ediliyor.", exc)
            _CACHED_ENGINE = None
        return _CACHED_ENGINE


def present() -> bool:
    """Model dosyaları diskte mi? ONNX oturumunu YÜKLEMEZ (health endpoint için hızlı ve hafif)."""
    if _disabled():
        return False
    try:
        return resolve_ner_model_dir() is not None
    except Exception:  # noqa: BLE001
        return False


def available() -> bool:
    return get_engine() is not None


def detect_ner(text: str) -> NerResult:
    """Metinde yerel ONNX NER çıkarımı çalıştırır; model yoksa boş sonuç döner."""
    if not text or _should_skip_ner(text):
        return NerResult([], [])
    engine = get_engine()
    if engine is None:
        return NerResult([], [])
    try:
        return engine.predict(text)
    except Exception as exc:  # noqa: BLE001
        logger.warning("NER çıkarımı başarısız oldu: %s", exc)
        return NerResult([], [])
