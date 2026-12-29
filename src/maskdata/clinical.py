"""Klinik koruma. Yalnızca NER sonucuna uygulanır; kesin kuralları ve etiketleri asla silmez."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from .model import fold

_DISEASE = r"(?:hastal\w*|sendrom\w*|tiroidit\w*|bulgu\w*|refleks\w*|test\w*|bosluk\w*|boslug\w*|skor\w*|koma\w*|kontraktur\w*|lenfoma\w*|yetmezli\w*|mellitus|apandisit\w*|anemi\w*|hipertansiyon\w*|pnomoni\w*|rinit\w*|kolik|migren|belirtisi|manevrasi|fraktur\w*|kirig\w*|hipertrofi\w*)"
_ICD = re.compile(r"(?m)(?:^|(?<=[\t;,:]))[ \t]*[a-z]\d{2}(?:\.\d{1,2})?[ \t]*[-:][^\n\t]*")
_NAMED = re.compile(rf"[\w-]+[ \t]+{_DISEASE}")
_DOSE = re.compile(r"[\w-]+[ ]+\d+(?:[.,]\d+)?[ ]*(?:mg|mcg|ml|gr|g|iu|meq|mmol|%|ampul|flakon|tablet|kapsul)(?!\w)")
_UNIT = re.compile(r"(?:\d[\d^x]*/)?(?:m?i?u/m?l|m?u/l|[mnpu]?g/[dm]?l|mmol/l|meq/l|fl|pg|%|10\^\d+/ul)$")
_HEAD = set(
    "oyku oykusu ve klinik seyir tani tanilar bulgular bulgu sonuc sonuclar yorum oneri oneriler epikriz raporu rapor konsultasyon notu radyoloji "
    "laboratuvar patoloji anamnez ozgecmis ozgecmisi ozgecmisinde soygecmis fizik fiziki muayene sikayet tedavi tedavisi plan ilaclar tetkik tetkikler test birim "
    "referans hasta hastanin hastamiz bilgileri basvuru taburcu ozeti ameliyat islem genel durum vital sistem sorgusu alerjiler tarih tarihi saat adi soyadi "
    "kimlik no numarasi protokol dosya telefon adres dogum yeri cinsiyet yas doktor hekim uzman imza kase sayfa servis bolum acil formu saglik bakanligi "
    "devlet hastanesi merkezi ozel kizi oglu esi annesi babasi kardesi yakini yakinina komsusu olay sonrasi once sonra kontrol recete normal pozitif negatif "
    "sag sol alt ust ile icin kan idrar kultur grafi tomografi ultrason hemogram kreatinin glukoz ferritin sodyum potasyum biyokimya hormon tc sgk hanim bey ad soyad isim gsm tel not aciklama durum sira kat daire mah sok cad sayin dr prof doc uzm op hemsire".split()
)
_PHARMA = set(
    "ampul flakon kutu tablet tb ftb kapsul poset sase film kapli krem merhem jel surup sprey toz solusyon sol soln solusyonu cozelti cozeltisi infuzyon inf enjeksiyon "
    "enjeksiyonluk enj enjektor konsantre liyofilize iceren izotonik izotonik dekstroz dextroz klorur sulfat fosfat sitrat potasyum magnezyum kalsiyum "
    "nacl pvc pp iv im sc po pol pot aromali vanilya fiber plus forte adet set kanul kateter eldiven maske filtre planli acil durdurulmus majistral ilac istem "
    "hasta uygulama uygulanacak gore dozu tipi crrt detay goruntule aciklama raporu islemler tarihlerinde yuz vucut cilt mg ml mcg meq iu g gr lt cc "
    "sut kodu kdv dahil toplam tutar iskonto hizmet dokumu grup tum genel yogun bakim kurum ve veya dudak bebek steril tek kullanimlik".split()
)
_EPONYM = set("behcet hashimoto parkinson alzheimer crohn addison cushing graves hodgkin marfan raynaud sjogren turner down guillain barre kawasaki meniere paget reye tourette wilson wernicke korsakoff huntington bell babinski romberg murphy mcburney douglas langerhans ringer hartmann glasgow apgar killip gleason breslow".split())


_PHARMA |= set(
    "kardiyoloji psikiyatri ortopedi travmatoloji kalp damar romatoloji noroloji norosirurji anesteziyoloji anestezi reanimasyon dermatoloji uroloji nefroloji hematoloji "
    "onkoloji gastroenteroloji endokrinoloji enfeksiyon gogus goz kulak burun bogaz kbb cocuk kadin hastaliklari cerrahisi cerrahi dahiliye fizik rehabilitasyon poliklinik poliklinigi "
    "femur tibia humerus akciger diz kalca eklem grafisi direkt uriner ap pa konka septum mukoza tikanikligi radyofrekans ekg eeg emg mr bt usg aptt tdbk baso eos lym mono neut nrbc hct hgb mch mchc mcv mpv pct pdw plcr plt rbc rdw wbc ast alt crp tsh hdl ldl "
    "sozlesme sozlesmesi taraf taraflar kira kiraya kiraci kiralanan veren alan mecur bayilik franchise madde bedel bedeli sure suresi yetki surucu adaylari "
    "pudrali eldiveni elektrodu sabit loinc nodul parankim ekojenite vaskulerite".split()
)
_SUFFIX = re.compile(r"\w{2,}(?:[iu]yor|[iu]yordu|maktadir|mektedir|liklari|likleri|larin|lerin|larda|lerde|larinda|lerinde|daki|deki|taki|teki|lara|lere|acaktir|ecektir|acak|ecek|lar|ler|lari|leri|sini|mesi|masi|yici|dan|den|tan|ten|m[iu]s|m[iu]stir|madi|medi)")


@lru_cache(maxsize=2)
def words(file: str = "kelimeler.txt") -> frozenset[str]:
    path = Path(__file__).parent / "data" / file
    return frozenset(w for w in path.read_text(encoding="utf-8").split("\n") if w and w[0] != "#")


def ordinary(word: str) -> bool:
    """Kişi adı olarak bilinmeyen günlük sözcük mü?"""
    w = fold(word).split("'")[0].strip(".-")
    if is_common(w):
        return True
    if w in words("adlar.txt"):
        return False
    if word.isupper() and (len(w) <= 3 or not re.search(r"[aeiou]", w)):
        return True                          # BUN, EKG, ASG gibi kısaltmalar
    return w in words() or bool(_SUFFIX.fullmatch(w))


@lru_cache(maxsize=1)
def drugs() -> frozenset[str]:
    words: set[str] = set()
    for path in (Path(__file__).parent / "data" / "ilaclar.txt", Path.home() / ".maskdata" / "ilaclar.txt"):
        if path.is_file():
            words |= {fold(w).strip() for w in path.read_text(encoding="utf-8").splitlines() if w.strip() and w[0] != "#"}
    return frozenset(words)


def is_common(word: str) -> bool:
    w = fold(word).split("'")[0]
    return w in _HEAD or w in _PHARMA


def protected(text: str) -> bytearray:
    """Klinik olduğu bilinen karakterleri 1 ile işaretler."""
    low, mark = fold(text), bytearray(len(text))

    def on(a: int, b: int) -> None:
        mark[a:b] = b"\1" * (b - a)

    for rx in (_ICD, _NAMED, _DOSE):
        for m in rx.finditer(low):
            on(*m.span())
    names = drugs()
    for m in re.finditer(r"[^\s,;()]+", low):
        w = m.group().strip(".:'\"")
        stem = w.split("'")[0]
        if stem in names or _UNIT.match(w) or stem in _HEAD or stem in _PHARMA or any(p in _EPONYM for p in stem.split("-")):
            on(*m.span())
    for m in re.finditer(r"[^\n\t]+", text):      # tablo hücresindeki kısa test kodu
        cell = m.group().strip()
        if re.fullmatch(r"[A-ZÇĞİÖŞÜ][A-ZÇĞİÖŞÜ0-9+-]{1,5}", cell) and "\t" in text[max(0, m.start() - 1):m.end() + 1]:
            on(*m.span())
    return mark
