"""Etiketsiz, başlıksız serbest metin isim tespiti.

Sinyaller:
- Türkçe yaygın ad listesi (gazetteer) — en güçlü sinyal
- Belge içinde tekrar (personel adları onlarca kez tekrar eder, tıbbi terim etmez)
- Bağlam: "Dr.", "Sayın", "Hasta" gibi öncüller
- Şekil: 2-3 büyük harfle başlayan (Title-case) token, rakam yok

Yalnızca Title-case token'lar aday sayılır; tümü büyük yazılan ilaç/marka adları
("SEROQUEL", "ENSURE") aday dışı kalır.
"""

from __future__ import annotations

import re

from .core import Finding, normalize

FIRST_NAMES = {
    "ahmet", "mehmet", "mustafa", "ali", "hüseyin", "hasan", "ibrahim", "ismail",
    "osman", "yusuf", "murat", "ömer", "ramazan", "süleyman", "halil", "recep",
    "kemal", "fatih", "emre", "burak", "serkan", "onur", "ercan", "samet", "celal",
    "birsen", "ayşe", "fatma", "emine", "hatice", "zeynep", "elif", "merve",
    "özlem", "sevinç", "sevim", "eda", "nevra", "hande", "simten", "birhat",
    "burcu", "ceren", "damla", "deniz", "dilek", "duygu", "ece", "esra", "ezgi",
    "gamze", "gizem", "gül", "hale", "irem", "kübra", "leyla", "melis", "nazlı",
    "nilüfer", "pınar", "selin", "sema", "serap", "sibel", "tuğba", "yasemin",
    "yeşim", "zehra", "aliye", "arzu", "aslı", "aylin", "başak", "berna", "betül",
    "canan", "cansu", "çiğdem", "ebru", "filiz", "funda", "hülya", "ipek",
    "kadriye", "meltem", "mine", "neşe", "nur", "serpil", "songül", "şule",
    "tülay", "ümit", "volkan", "yavuz", "metin", "nedim", "nihat", "oğuz",
    "özgür", "polat", "rıza", "sedat", "selim", "sinan", "tarık", "tolga",
    "tuncay", "uğur", "ulvi", "vedat", "yaşar", "zafer", "abdullah", "adem",
    "alper", "arda", "barış", "berk", "can", "cenk", "çağrı", "doruk", "efe",
    "egemen", "eray", "erdem", "erkut", "ertan", "ferhat", "gökhan", "gürkan",
    "hakan", "ilker", "kaan", "kadir", "levent", "mert", "mesut", "miraç",
    "muhammet", "nuri", "okan", "orhan", "önder", "resul", "rüştü", "sadık",
    "sami", "serhat", "sertaç", "şahin", "şeref", "taner", "tayfun", "turgut",
    "umut", "veli", "yasin", "yiğit", "yunus", "zahit",
    # veri setinde sık geçen ek adlar
    "enes", "bahadır", "buse", "şimal", "aybüke", "habip", "aykut", "evrim",
    "utku", "yılmaz", "ilkay", "şenel", "sıla", "bülent", "sağlam",
}

DRUG_SUFFIXES = (
    "mab", "vir", "zol", "pam", "ksel", "kain", "misin", "mycin", "penem",
    "floksasin", "pril", "sartan", "statin", "olol", "dipin", "azol", "profen",
    "setron", "tidin", "parin", "oksazin", "kort",
)
DOSE = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:mg|ml|gr|mcg|iu|mmol|meq|kg|%|ampul|flakon|tablet|kapsül|kapsul)",
    re.IGNORECASE,
)
CONTEXT_BEFORE = re.compile(
    r"(?:dr|prof|doc|op|uzm|hekim|doktor|sayın|sayin|sn|hasta|bayan|bay)\b[.:\s]*$",
    re.IGNORECASE,
)
# Title-case token: ilk harf büyük, kalanı küçük. Tümü büyük ilaç adları elenir.
NAME_TOKEN = re.compile(r"[A-ZÇĞİÖŞÜ][a-zçğıöşü'’-]*")

SENTENCE_WORDS = {
    "tarih", "saat", "sayfa", "rapor", "sonuc", "sonuç", "tetkik", "tahlil",
    "hasta", "doktor", "hekim", "servis", "klinik", "poliklinik", "birim",
    "referans", "aciklama", "tanı", "tani", "bulgular", "adres", "telefon",
    "adı", "adi", "soyadı", "soyadi", "plan", "saati", "notu", "uygulama",
    "zamanı", "zamani", "tipi", "no", "numarası", "numarasi", "protokol",
    "hastalıkları", "hastaliklari", "hastalığı", "hastaligi", "hastalık",
    "hastalik", "hekimliği", "hekimligi", "klinik", "poliklinik", "muayene",
    "servis", "bölüm", "bolum", "acil", "maruz", "kalma", "kasıtlı", "kasitli",
    "kendine", "zarar", "verme", "burun", "tıkanıklığı", "tikanikligi",
    "vulvanın", "vulvanin", "diğer", "diger", "enflamatuvar", "olmayan",
    "sigorta", "şirketi", "sirketi", "infüzyon", "infuzyon", "solüsyon",
    "solusyon", "süspansiyon", "suspansiyon", "kurumu", "tarafından",
    "tarafindan", "doldurulacak", "detay", "doğum", "dogum", "muayeneler",
    "planlı", "planli",
}

MEDICAL_WORDS = {
    "sodyum", "klorür", "klorur", "potasyum", "potasyumlu", "kalsiyum",
    "magnezyum", "dekstroz", "hidro", "hydro", "enjeksiyonluk", "enjeksiyon",
    "flakon", "ampul", "tablet", "krem", "merhem", "damla", "toz", "solüsyon",
    "solusyon", "izotonik", "majistral", "serum", "şurup", "surup", "jel",
    "losyon", "sprey", "kapsül", "kapsul", "kutu", "adet", "doz", "mg", "ml",
    "dialysate", "dializat", "sürüp", "surup", "sürüpü", "surubu",
    "enjektor", "enjektör", "fiber", "solüsyonu", "solusyonu", "içeren",
    "iceren", "konsantre", "liofilize", "liyofilize", "intravenöz", "intravenoz",
    "sodyumlu", "klorürlü", "klorurlu", "için", "icin", "toz", "çözelti",
    "cozelti", "içeren", "iceren", "enjeksiyonu", "solüsyonu", "solusyonu",
    "sodium", "citrate", "albumin", "calciosel", "fentanyl", "propofol",
    "hydrocort", "elektrolit", "hazırlamak", "hazirlamak", "portakal", "poset",
    "abound", "acıbadem", "acibadem", "altunizade", "hst", "pol", "remanest",
    "zygosis", "sedever", "multibic", "dapacin", "maxipen", "enox", "ensure",
    "kaliphos", "kalipos", "seladrenalin", "aromalı", "aromali", "vanilya",
    "pf", "enoks", "dextroz", "glukoz", "glucose", "salin", "nacl",
    "hastane", "hastanesi", "merkezi", "sağlık", "saglik",
    "nacosel",
}

_FIRST_FOLDED = {normalize(name).casefold() for name in FIRST_NAMES}
_SENTENCE_FOLDED = {normalize(word).casefold() for word in SENTENCE_WORDS}
_MEDICAL_FOLDED = {normalize(word).casefold() for word in MEDICAL_WORDS}


def fold(text: str) -> str:
    return normalize(text)


def looks_like_name(value: str) -> bool:
    tokens = [token for token in value.split() if any(ch.isalpha() for ch in token)]
    if len(tokens) < 2:
        return False
    return all(token[:1].isupper() for token in tokens)


def looks_like_drug(value: str) -> bool:
    folded = fold(value).casefold()
    if DOSE.search(folded):
        return True
    for token in folded.split():
        if len(token) > 5 and token.endswith(DRUG_SUFFIXES):
            return True
    return False


def _bad_token(name: str) -> bool:
    token = name.strip("'’-")
    if len(token) < 2 or any(ch.isdigit() for ch in token):
        return True
    folded = fold(token).casefold()
    return folded in _SENTENCE_FOLDED or folded in _MEDICAL_FOLDED


def _contiguous(window: list[tuple[str, int, int]]) -> bool:
    for (_, _, end), (_, start, _) in zip(window, window[1:]):
        gap = start - end
        if gap < 1 or gap > 3:
            return False
    return True


def _numbered_list_item(text: str, start: int) -> bool:
    prefix = text[max(0, start - 3) : start]
    return bool(re.search(r"\d\s*[.)]\s*$", prefix))


def _score(
    names: list[str],
    key: str,
    text: str,
    normalized_text: str,
    start: int,
) -> int:
    folded_names = [fold(name).casefold() for name in names]
    key_occurrences = normalized_text.count(" ".join(folded_names))
    # Bağlam yalnızca aynı satırda aranır; aksi hâlde "Selim Hekim" gibi bir adın
    # sonundaki "Hekim" bir sonraki satırdaki klinik metne unvan sayılır.
    line_start = text.rfind("\n", 0, start) + 1
    before = text[line_start:start]
    context = bool(CONTEXT_BEFORE.search(before))

    score = 0
    if folded_names[0] in _FIRST_FOLDED:
        score += 3
    elif any(name in _FIRST_FOLDED for name in folded_names[1:]):
        score += 1
    if key_occurrences >= 2:
        score += 2
    if context:
        score += 3
    if all(len(name) >= 3 for name in names):
        score += 1

    if folded_names[0] not in _FIRST_FOLDED and len(names[0]) <= 4 and names[0].isupper():
        return 0
    # Yalnızca tekrar sinyali yetmez; tıbbi terimler de tekrar eder. Ad, ilk
    # token'ın gazeteer'da olması ya da bir unvan bağlamı gerektirir.
    strong = folded_names[0] in _FIRST_FOLDED or context
    return score if strong else 0


def find_names(text: str, min_score: int = 3) -> list[Finding]:
    tokens = [
        (match.group(), match.start(), match.end())
        for match in NAME_TOKEN.finditer(text)
    ]
    normalized_text = " ".join(fold(text).casefold().split())
    findings: list[Finding] = []
    used: set[int] = set()

    for index in range(len(tokens) - 1):
        if index in used:
            continue
        for size in (2, 3):
            window = tokens[index : index + size]
            if len(window) < size:
                continue
            if not _contiguous(window):
                continue
            names = [token[0] for token in window]
            if any(_bad_token(name) for name in names):
                continue
            if _numbered_list_item(text, window[0][1]):
                continue
            nearby = text[max(0, window[0][1] - 40) : window[-1][2] + 40]
            if looks_like_drug(" ".join(names)) or DOSE.search(nearby):
                continue
            key = " ".join(names).casefold()
            score = _score(names, key, text, normalized_text, window[0][1])
            if score < min_score:
                continue
            findings.append(
                Finding(
                    window[0][1],
                    window[-1][2],
                    "PERSON",
                    text[window[0][1] : window[-1][2]],
                )
            )
            used.update(range(index, index + size))
            break
    return findings
