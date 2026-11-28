"""Microsoft Presidio tarzı bağlam güçlendirici ve klinik veto kalibrasyonu.

Amaç:
- Recall'ı artırmak için pozitif kimlik bağlamında ("Hasta", "Dr.", "Sayın",
  "ikamet", "oğlu/kızı") NER ve sezgisel adayların güven skorunu yükseltmek.
- Klinik içeriği korumak için doz/birim/tanı bağlamında ("mg", "ml", "sendromu",
  "lezyon", "U/L") veya `HEALTH_DATA` / tıbbi terim çakışmasında yanlış pozitif
  adayların güven skorunu düşürerek elemek.
"""

from __future__ import annotations

import re

from .core import Finding, normalize
from .names import ADMIN_CAPS, DOSE, MEDICAL_WORDS, SENTENCE_WORDS, looks_like_drug

ICD10_LINE = re.compile(r"(?<!\w)[A-Z]\d{2}(?:\.\d{1,2})?\s*[-–]", re.UNICODE)

# Çıplak tıbbi branş / bölüm adları kurum kimliği değildir; korunmalıdır.
CLINICAL_DEPARTMENTS = frozenset(
    {
        "acil", "acil tip", "tip", "aile hekimligi", "dahiliye", "ic hastaliklari",
        "kulak burun bogaz", "kulak burun bogaz hastaliklari", "kbb",
        "tibbi biyokimya", "biyokimya", "mikrobiyoloji", "tibbi mikrobiyoloji",
        "kardiyoloji", "noroloji", "ortopedi", "ortopedi ve travmatoloji",
        "uroloji", "psikiyatri", "dermatoloji", "cildiye", "radyoloji",
        "patoloji", "tibbi patoloji", "fizik tedavi", "fiziksel tip",
        "goz hastaliklari", "goz", "genel cerrahi", "beyin cerrahisi",
        "cocuk sagligi", "cocuk hastaliklari", "kadin hastaliklari", "kadin dogum",
        "gogus hastaliklari", "enfeksiyon hastaliklari", "yogun bakim",
        "anestezi", "anesteziyoloji", "onkoloji", "hematoloji", "endokrinoloji",
        "gastroenteroloji", "nefroloji", "romatoloji", "poliklinik", "servis",
        "detay goruntule", "goruntule", "muayene", "genel muayeneler",
    }
)

ORG_IDENTITY_HINT = re.compile(
    r"(?i)\b(?:hastane(?:si)?|tip\s*merkez[i]?|merkez[i]?|poliklinig[i]?|klinig[i]?|"
    r"universite(?:si)?|sigorta|laboratuvar[i]?|saglik\s*(?:tesisi|kurulusu|ocagi|merkezi)|"
    r"vakf[i]?|medikal|medical|hospital|clinic|center|centre|institute|university|"
    r"a\.?\s*s\.?|ltd\.?|inc\.?|llc|ozel|devlet|sehir)\b"
)

ALLCAPS_NON_PERSON_WORDS = frozenset(
    {
        "ve", "ile", "veya", "diger", "oncesi", "sonrasi", "girme", "ise",
        "muayene", "muayeneler", "enflamasyon", "enflamasyonu", "vajen", "vulva",
        "vulvanin", "tanimlanmamis", "yaralanmasi", "yuzeysel", "solunum",
        "yolunun", "hastaligi", "alerjik", "mevsimsel", "rinit", "konka",
        "hipertrofi", "hipertrofisi", "mukoza", "soluk", "sikayet", "sikayeti",
        "baslangic", "karar", "tedavi", "fiziki", "burun", "tikanikligi",
        "fayda", "gormuyor", "kullaniyor", "artmis", "onerildi", "detay",
        "goruntule", "nushasi", "verildi", "elektronik", "imzalanmistir",
    }
)

_ADMIN_FOLDED = frozenset(normalize(w).casefold() for w in ADMIN_CAPS)

POSITIVE_PERSON_CONTEXT = re.compile(
    r"(?i)\b(?:hasta(?:mız|miz|nın|nin|ya|yı|yi)?|sayın|sayin|sn|dr|uzm|prof|doç|doc|op|"
    r"hekim|doktor|tabip|hemşire|hemsire|refakatçi|refakatci|yakını|yakini|anne|baba|"
    r"oğlu|oglu|kızı|kizi|velisi|vasisi|alıcı|alici|verici|sigortalı|sigortali|"
    r"onaylayan|isteyen|düzenleyen|duzenleyen|muayene\s+eden|patient|doctor|physician)\b"
)

POSITIVE_ADDRESS_CONTEXT = re.compile(
    r"(?i)\b(?:adres[i]?|ikamet(?:gah)?|oturan|mah(?:alle|allesi)?|cad(?:de|desi)?|"
    r"sok(?:ak|ağı|agi)?|bulv(?:ar|arı|ari)?|no\s*:|daire|kat|ilçe|ilce|şehir|sehir|"
    r"posta\s*kodu|address|residence)\b"
)

POSITIVE_ORG_CONTEXT = re.compile(
    r"(?i)\b(?:hastane(?:si)?|klinik|poliklinik|tıp\s*merkezi|tip\s*merkezi|kurum(?:u)?|"
    r"sağlık\s*(?:tesisi|kuruluşu|kurulusu)|laboratuvar[ıi]?|üniversite(?:si)?|universite(?:si)?|"
    r"sigorta|devlet|özel|ozel|şehir\s*hastanesi|sehir\s*hastanesi|hospital|clinic|center|medical)\b"
)

NEGATIVE_CLINICAL_CONTEXT = re.compile(
    r"(?i)\b(?:sendromu?|hastalığı|hastaligi|bozukluğu|bozuklugu|yetmezliği|yetmezligi|"
    r"karsinomu?|tümörü?|tumoru?|lezyon(?:u)?|nodül(?:ü)?|nodulu?|kist(?:i)?|lob(?:u)?|"
    r"segment(?:i)?|arter(?:i)?|ven(?:i)?|sinir(?:i)?|kas(?:ı|i)?|kemik|eklem|"
    r"testi?|tahlili?|referans|değeri?|degeri?|sonucu?|pozitif|negatif|"
    r"tedavisi?|dozu?|reçete|recete|infüzyon|infuzyon|solüsyon|solusyon|"
    r"flakon|ampul|tablet|kapsül|kapsul|şurup|surup|krem|merhem|"
    r"2x1|3x1|1x1|mg/dl|g/dl|u/l|iu/l|mmol/l|meq/l|mcg|ml|mg)\b"
)

CLINICAL_EPONYMS = frozenset(
    {
        "behcet", "hashimoto", "parkinson", "alzheimer", "crohn", "addison", "cushing",
        "graves", "hodgkin", "marfan", "raynaud", "sjogren", "turner", "down", "guillain",
        "barre", "kawasaki", "meniere", "paget", "reye", "tourette", "wilson", "zollinger",
        "ellison", "wernicke", "korsakoff", "huntington", "bell", "babinski", "romberg",
        "murphy", "mcburney", "douglas", "langerhans", "schwann", "purkinje", "henle",
        "ringer", "hartmann", "glasgow", "apgar", "killip", "nyha", "child", "pugh",
        "gleason", "breslow", "clark", "figo", "tnm", "bi-rads", "birads", "ti-rads",
    }
)

_MEDICAL_FOLDED = frozenset(normalize(w).casefold() for w in (MEDICAL_WORDS | SENTENCE_WORDS))

IMMEDIATE_RIGHT_CLINICAL = re.compile(
    r"^\s*(?:\d+(?:[.,]\d+)?\s*(?:mg|ml|gr|mcg|iu|mmol|meq|%|flakon|ampul|tablet|kapsül|kapsul)|"
    r"(?:sendromu?|hastalığı|hastaligi|bozukluğu|bozuklugu|yetmezliği|yetmezligi|"
    r"karsinomu?|tümörü?|tumoru?|lezyon(?:u)?|nodül(?:ü)?|nodulu?|kist(?:i)?|testi?|tahlili?)\b)",
    re.IGNORECASE,
)

IMMEDIATE_STREET_SUFFIX = re.compile(
    r"^\s*(?:mah(?:allesi|\.)?|cad(?:desi|\.)?|sok(?:ak|ağı|agi|\.)?|bulv(?:arı|ari|\.)?|blv\.?|sitesi|apt\.?|apartmanı)\b",
    re.IGNORECASE,
)

# Devlet/kanun/ülke başlıkları kişisel kurum veya hasta adresi değildir (haber NER'i bunu sıkça işaretler)
PUBLIC_NON_PII_ENTITIES = frozenset(
    {
        "turkiye", "turkive", "turk", "tur", "tc", "t.c", "t.c.",
        "turkiye cumhuriyeti", "republic of turkiye",
        "sosyal guvenlik kurumu", "sgk", "icisleri bakanligi", "t.c. icisleri bakanligi",
        "saglik bakanligi", "t.c. saglik bakanligi", "milli egitim bakanligi",
        "calisma ve sosyal guvenlik", "calisma ve sosyal guvenlik bakanligi",
        "t.c. calisma ve sosyal guvenlik bakanligi",
        "ticaret bakanligi", "t.c. ticaret bakanligi",
        "hazine ve maliye bakanligi", "adalet bakanligi", "sanayi ve teknoloji bakanligi",
        "turkiye odalar ve borsalar birligi", "tobb", "turk ticaret kanunu",
        "kisisel verileri koruma kurumu", "kvkk", "e-devlet", "e-nabiz",
        "yuksekogretim kurulu", "yok", "dekanlik", "mudurluk", "rektorluk",
    }
)

# NER'in haber eğitiminden ötürü düşük güvende halüsinasyon ürettiği durumlar için sıkı eşikler
NER_KIND_MIN_SCORE: dict[str, float] = {
    "PERSON": 0.72,
    "PROVIDER": 0.70,
    "ADDRESS": 0.75,
    "ORGANIZATION": 0.78,
}

# Doğrudan KVKK/PII veri setiyle eğitilmiş modeller (ModernBERT-TR, ersanbil KVKK) daha iyi kalibrelidir
KVKK_NER_KIND_MIN_SCORE: dict[str, float] = {
    "PERSON": 0.56,
    "PROVIDER": 0.56,
    "ADDRESS": 0.58,
    "ORGANIZATION": 0.62,
    "TCKN": 0.60,
    "PHONE": 0.58,
    "EMAIL": 0.58,
    "IBAN": 0.60,
    "BIRTH_DATE": 0.60,
    "IDENTIFIER": 0.62,
}

_KVKK_NER_RULE_IDS = frozenset(
    {
        "ner_kisi_ad_soyad", "ner_adres", "ner_posta_kodu", "ner_tuzel_kisi",
        "ner_tckn", "ner_telefon", "ner_email", "ner_dogum_tarihi", "ner_iban_tr",
        "ner_plaka", "ner_pasaport_no", "ner_kimlik_belge_no", "ner_surucu_belgesi_no",
        "ner_vkn", "ner_mersis_no", "ner_hesap_no", "ner_kart_no",
        "ner_ettn_efatura_id", "ner_ip_adres", "ner_swift_bic",
        "ner_person", "ner_address", "ner_org_company", "ner_tax_office",
    }
)

_PERSON_TITLE_WORDS = frozenset({"dr", "prof", "doc", "uzm", "op", "yrd", "dt", "ecz"})

# Bir kurum/üniversite/cadde adının parçası olan özel isimler ("Celal Bayar Üniversitesi") kişi sayılmasın
INSTITUTION_RIGHT_SUFFIX = re.compile(
    r"^\s*(?:üniversite(?:si|sinde|sine)?|universite(?:si|sinde|sine)?|hastane(?:si)?|"
    r"fakülte(?:si)?|fakulte(?:si)?|enstitü(?:sü)?|enstitu(?:su)?|lise(?:si)?|"
    r"ilköğretim|ortaokul|vakf[ıi]|bulvar[ıi]|caddesi|mahallesi|sokağ[ıi])\b",
    re.IGNORECASE,
)

# NER / sezgisel kaynaklar için kalibre edilmiş minimum kabul eşikleri (recall öncelikli)
KIND_MIN_SCORE: dict[str, float] = {
    "PERSON": 0.50,
    "PROVIDER": 0.52,
    "ADDRESS": 0.52,
    "ORGANIZATION": 0.58,
}

# Deterministik / kesin etiketli kaynaklar veto edilmez
DETERMINISTIC_SOURCES = frozenset({"checksum", "label", "spatial_kv", "regex", "ocr_fuzzy"})


def _overlaps_any(start: int, end: int, spans: list[tuple[int, int, str, float]]) -> bool:
    for s, e, _lbl, _sc in spans:
        if start < e and s < end:
            overlap = min(end, e) - max(start, s)
            if overlap / max(1, end - start) >= 0.5:
                return True
    return False


def _is_clinical_eponym_or_drug(value: str, context_window: str) -> bool:
    folded_val = normalize(value).casefold()
    tokens = [tok for tok in re.findall(r"[a-z]+", folded_val) if tok]
    if not tokens:
        return True
    if looks_like_drug(value):
        return True
    # Tüm token'lar tıbbi/cümle sözlüğündeyse kesinlikle klinik terimdir
    if all(tok in _MEDICAL_FOLDED for tok in tokens):
        return True
    # Eponim (ör. "Behçet Hastalığı", "Parkinson Sendromu", "Ringer Laktat")
    if any(tok in CLINICAL_EPONYMS for tok in tokens):
        if NEGATIVE_CLINICAL_CONTEXT.search(context_window) or len(tokens) == 1:
            return True
    return False


def calibrate_findings(
    text: str,
    findings: list[Finding],
    clinical_spans: list[tuple[int, int, str, float]] | None = None,
) -> list[Finding]:
    """Bulguların güven skorlarını bağlam ve klinik veto sinyalleriyle kalibre eder."""
    veto_spans = clinical_spans or []
    calibrated: list[Finding] = []
    text_len = len(text)

    for item in findings:
        # Kesin kurallar (checksum, etiketli alan, spatial KV, regex) kalibrasyonla elenmez
        if item.source in DETERMINISTIC_SOURCES:
            calibrated.append(item)
            continue

        # Yalnızca NER / sezgisel / gazeteer adaylarına bağlam ve klinik veto uygula
        left_ctx = text[max(0, item.start - 55) : item.start]
        right_ctx = text[item.end : min(text_len, item.end + 55)]
        around = f"{left_ctx} {item.value} {right_ctx}"

        score = item.confidence

        # 1) NER'in kendi HEALTH_DATA / klinik aralığıyla örtüşme cezası
        if veto_spans and _overlaps_any(item.start, item.end, veto_spans):
            score -= 0.45

        # 2) İlaç / tıbbi eponim / doz / branş / ICD-10 kontrolü
        norm_right_ctx = normalize(right_ctx)
        if item.source == "ner" and item.kind == "IDENTIFIER":
            compact_id = re.sub(r"[\s./_-]+", "", item.value)
            if len(compact_id) < 6 or sum(1 for ch in compact_id if ch.isdigit()) < 3:
                score -= 0.65

        if item.kind in {"PERSON", "PROVIDER", "ORGANIZATION", "ADDRESS"}:
            folded_val = " ".join(normalize(item.value).casefold().split())
            val_words = [w.strip(".,:;()'-/") for w in folded_val.split() if w.strip(".,:;()'-/")]

            # Arayüz butonu, çıplak klinik branş adı veya ülke/kamu mevzuat başlığı
            if folded_val in CLINICAL_DEPARTMENTS or folded_val in PUBLIC_NON_PII_ENTITIES:
                score -= 0.75

            # "Celal Bayar Üniversitesi" gibi kurum adının içindeki tarihi özel ismi PERSON sanma
            # (Türkçe büyük İ/Ü için normalize(right_ctx) kullanılır)
            if item.kind == "PERSON" and INSTITUTION_RIGHT_SUFFIX.match(norm_right_ctx):
                score -= 0.65

            # Tek kelimelik il/ülke/cadde adı (ör. "Manisa", "CUMHURİYET") adres bağlamı yoksa NER ADDRESS olmasın
            if item.source == "ner" and item.kind == "ADDRESS" and len(val_words) == 1:
                if not POSITIVE_ADDRESS_CONTEXT.search(left_ctx[-36:]):
                    score -= 0.50

            # OCR bozuk harf dizileri (ünlü/ünsüz oranı bozuk veya harf-rakam karışık NER PERSON)
            if item.source == "ner" and item.kind == "PERSON":
                if any(ch.isdigit() or ch in "<>/" for ch in item.value):
                    score -= 0.55
                # Çok kelimeli ama 2+ kelimesi normal Türkçe/Latince hece yapısına uymayan OCR çöpü
                if any(re.search(r"[bcdfghjklmnpqrstvwxyz]{5,}", w) for w in val_words):
                    score -= 0.50

            # Aynı satırda adayın öncesinde ICD-10 tanı kodu varsa (ör. "N76 - VAJEN...", "Z02.1 - İŞE GİRME...")
            line_start = text.rfind("\n", 0, item.start) + 1
            line_end = text.find("\n", item.end)
            if line_end == -1:
                line_end = text_len
            line_prefix = text[line_start : item.start]
            # Önceki satır da ICD-10 satırının sarmalanmış devamı olabilir (maks 1 satır yukarı bak)
            prev_line_start = text.rfind("\n", 0, max(0, line_start - 1)) + 1 if line_start > 0 else 0
            prev_line = text[prev_line_start : max(0, line_start - 1)]
            if item.source == "ner" and (
                ICD10_LINE.search(line_prefix)
                or (ICD10_LINE.search(prev_line) and item.value.isupper() and not POSITIVE_PERSON_CONTEXT.search(left_ctx[-30:]))
            ):
                score -= 0.65

            # Cased BERTurk NER tamamı BÜYÜK HARF tıbbi metinlerde halüsinasyon üretir:
            if item.source == "ner":
                if item.kind == "ORGANIZATION":
                    # Kurum göstergesi olmayan tek kelimelik veya tamamı büyük harfli klinik ifadeleri ele
                    if not ORG_IDENTITY_HINT.search(normalize(item.value)):
                        if item.value.isupper() or len(val_words) <= 2:
                            score -= 0.55
                elif item.kind == "PERSON":
                    # Tümü büyük harfli cümle/tanı parçaları (ör. "İŞE GİRME ÖNCESİ MUAYENE") kişi değildir.
                    # Unvan sözcükleri ("Prof.", "Dr.", "Uzm.") kişi adının parçası olabilir, ceza almamalı.
                    non_title_words = [w for w in val_words if w not in _PERSON_TITLE_WORDS]
                    if any(w in ALLCAPS_NON_PERSON_WORDS or w in _ADMIN_FOLDED for w in non_title_words):
                        score -= 0.60
                    elif item.value.isupper() and len(non_title_words) > 3:
                        score -= 0.45

            if _is_clinical_eponym_or_drug(item.value, around):
                score -= 0.50
            elif item.kind in {"PERSON", "ADDRESS"} and IMMEDIATE_RIGHT_CLINICAL.match(norm_right_ctx):
                # Hemen sağında doz veya "sendromu/lezyonu/hastalığı" varsa güçlü ceza
                score -= 0.40
            # Türkçe cadde/mahalle isimleri ("Cemal Gürsel Caddesi", "Atatürk Mahallesi") PERSON değil ADDRESS parçasıdır
            if item.kind == "PERSON" and IMMEDIATE_STREET_SUFFIX.match(norm_right_ctx):
                score -= 0.55

        # 3) Pozitif bağlam desteği (Recall güçlendirici)
        if item.kind in {"PERSON", "PROVIDER"} and POSITIVE_PERSON_CONTEXT.search(left_ctx[-36:]):
            score += 0.22
        elif item.kind == "ADDRESS" and POSITIVE_ADDRESS_CONTEXT.search(around):
            score += 0.20
        elif item.kind == "ORGANIZATION" and POSITIVE_ORG_CONTEXT.search(around):
            score += 0.18

        # Tek kelimelik NER kişi/yer adayları bağlam olmadan gürültü üretebilir;
        # çok kelimeli (Ad + Soyad) veya pozitif bağlamlı adaylara öncelik ver.
        if item.source == "ner" and item.kind == "PERSON":
            words = [w for w in item.value.split() if any(ch.isalpha() for ch in w)]
            if len(words) == 1 and not POSITIVE_PERSON_CONTEXT.search(left_ctx[-36:]):
                score -= 0.24
        if item.source == "ner" and item.kind == "ADDRESS":
            words = [w for w in item.value.split() if any(ch.isalpha() for ch in w)]
            if len(words) == 1 and len(words[0]) <= 4 and not POSITIVE_ADDRESS_CONTEXT.search(left_ctx[-30:]):
                score -= 0.35

        score = round(max(0.0, min(0.92 if item.source == "ner" else 0.98, score)), 3)
        if item.source == "ner":
            if item.rule_id in _KVKK_NER_RULE_IDS:
                threshold = KVKK_NER_KIND_MIN_SCORE.get(item.kind, 0.60)
            else:
                threshold = NER_KIND_MIN_SCORE.get(item.kind, 0.72)
        else:
            threshold = KIND_MIN_SCORE.get(item.kind, 0.50)
        if score >= threshold:
            calibrated.append(
                Finding(
                    item.start,
                    item.end,
                    item.kind,
                    item.value,
                    confidence=score,
                    source=item.source,
                    rule_id=item.rule_id,
                )
            )
    return calibrated
