"""Tablolar için gerçekçi sahte değer. Aynı girdi, aynı anahtarla her dosyada aynı sonucu verir.

Numaralar anahtarlı bir permütasyondan geçer: iki farklı TCKN hiçbir zaman aynı sahte TCKN'ye düşmez,
böylece UNIQUE kısıtları ve tablolar arası bağlar bozulmaz. Anahtar bu bilgisayardan çıkmamalıdır.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from datetime import date, timedelta
from functools import lru_cache

from . import settings
from .labels import plain
from .model import MaskError, fold
from .rules import valid_card, valid_iban, valid_tckn, valid_vkn

_FIRST = ("Ali Aslı Aylin Barış Berk Burcu Can Cem Ceren Deniz Derya Ebru Ece Efe Elif Emre Eren Esra Fatih Gamze Gizem Hakan Hande "
          "Kaan Kerem Levent Melis Mert Murat Nehir Oğuz Onur Ozan Pelin Pınar Selin Serkan Sinan Sude Tolga Tuna Umut Yasemin Zeynep").split()
_LAST = ("Acar Akın Aksoy Aktaş Arslan Aslan Aydın Bulut Çakır Çelik Çetin Demir Doğan Erdem Güler Güneş Kaplan Kara Kaya Keskin Kılıç Koç "
         "Korkmaz Kurt Özcan Özdemir Özer Öztürk Polat Şahin Şen Şimşek Taş Tekin Tunç Turan Uçar Ünal Uysal Yalçın Yavuz Yıldız Yılmaz Yüksel").split()
_CITY = "Adana Ankara Antalya Bursa Denizli Edirne Eskişehir İstanbul İzmir Kayseri Konya Mersin Rize Samsun Sivas Trabzon".split()
_STREET = "Akasya Badem Çınar Defne Erguvan Fulya Gül Ihlamur Karanfil Lale Menekşe Nergis Papatya Sümbül Yasemin Zambak".split()
_ISO = re.compile(r"(\d{4})([-/.])(\d{1,2})\2(\d{1,2})")
_TR = re.compile(r"(\d{1,2})([-/.])(\d{1,2})\2(\d{4}|\d{2})(?!\d)")


def key() -> bytes:
    """Firmanın gizli anahtarı. İlk kullanımda üretilir; bozuksa sessizce yenisi üretilmez, çünkü bağlar kopar."""
    from .sagtik import _sirayla

    path = settings._file().with_name("sahte.anahtar")
    with _sirayla("sahte.kilit"):
        if not path.exists():
            part = path.with_name("sahte.yeni")
            part.touch(0o600)
            part.write_text(secrets.token_hex(32), encoding="ascii")
            part.replace(path)
        try:
            raw = bytes.fromhex(path.read_text(encoding="ascii").strip())
        except ValueError:
            raw = b""
    if len(raw) != 32:
        raise MaskError(f"Sahte değer anahtarı okunamadı: {path}. Yedeğinden geri koyun.")
    return raw


def _upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


def _lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def _special(s: str) -> bool:
    return valid_tckn(s) or len(s) == 10 and valid_vkn(s) or len(s) in (15, 16) and valid_card(s)


class Faker:
    def __init__(self, secret: bytes | None = None):
        self.secret = secret or key()
        self.value = lru_cache(maxsize=200_000)(self._value)

    def _hash(self, *parts) -> int:
        return int.from_bytes(hmac.digest(self.secret, "\0".join(map(str, parts)).encode("utf-8", "surrogatepass"), hashlib.sha256), "big")

    def _hex(self, n: int, *parts) -> str:
        out = ""
        while len(out) < n:
            out += f"{self._hash(len(out), *parts):064x}"
        return out[:n]

    def _permute(self, size: int, x: int, tag: str) -> int:
        """[0, size) üzerinde birebir eşleme: Feistel ağı, aralık dışına düşerse yeniden uygulanır."""
        half = max(1, ((size - 1).bit_length() + 1) // 2)
        mask = (1 << half) - 1
        while True:
            a, b = x >> half, x & mask
            for r in range(8):
                a, b = b, a ^ (self._hash(tag, size, r, b) & mask)
            x = a << half | b
            if x < size:
                return x

    def _digits(self, s: str) -> str:
        """Aynı uzunlukta sayı. Geçerli TCKN, VKN ve kart yine geçerli, geçersiz olan yine geçersiz çıkar."""
        if valid_tckn(s):
            n = [int(c) for c in str(10**8 + self._permute(9 * 10**8, int(s[:9]) - 10**8, "tckn"))]
            n.append((7 * sum(n[0:9:2]) - sum(n[1:8:2])) % 10)
            return "".join(map(str, n)) + str(sum(n) % 10)
        body = s.lstrip("0")
        if not body:
            return s
        x, lo, hi, want = int(body), 10 ** (len(body) - 1), 10 ** len(body), _special(s)
        for limit in (2**31, 2**63):              # INT ve BIGINT sütununa sığan sayı yine sığsın
            if lo < limit < hi:
                lo, hi = (lo, limit) if x < limit else (limit, hi)
        zeros = s[:len(s) - len(body)]
        while True:
            x = lo + self._permute(hi - lo, x - lo, "sayi")
            if _special(zeros + str(x)) == want:
                return zeros + str(x)

    def _letters(self, s: str) -> str:
        x = 0
        for c in s:
            x = x * 26 + ord(c) - 97
        x, out = self._permute(26 ** len(s), x, "harf"), ""
        for _ in s:
            x, r = divmod(x, 26)
            out = chr(97 + r) + out
        return out

    def _code(self, text: str, letters: bool = True) -> str:
        if letters and re.fullmatch(r"[0-9a-fA-F-]{16,}", text) and re.search("[a-fA-F]", text):
            pool = iter(self._hex(len(text), "hex", text.lower()))
            return "".join(c if c == "-" else next(pool).upper() if c.isupper() else next(pool) for c in text)
        digits = iter(self._digits("".join(c for c in text if c in "0123456789")))
        low = fold(text) if letters else ""
        chars = iter(self._letters("".join(c for c in low if "a" <= c <= "z")))
        out = []
        for i, c in enumerate(text):
            if c in "0123456789":
                out.append(next(digits))
            elif letters and "a" <= low[i] <= "z":
                n = next(chars)
                out.append(n.upper() if c.isupper() else n)
            else:
                out.append(c)
        return "".join(out)

    def _phone(self, text: str) -> str:
        """Son 9 hane değişir: "+90 532 ..." ile "0532 ..." aynı sahte numaraya gider."""
        d = "".join(c for c in text if c in "0123456789")
        if len(d) < 10:
            return self._code(text, letters=False)
        new = iter(d[:-9] + f"{self._permute(10**9, int(d[-9:]), 'telefon'):09d}")
        return "".join(next(new) if c in "0123456789" else c for c in text)

    def _iban(self, text: str) -> str:
        if not valid_iban(text):
            return self._code(text, letters=False)
        d = re.sub(r"\D", "", text)
        body = f"{self._permute(10**22, int(d[2:]), 'iban'):022d}"
        new = iter(f"{98 - int(body + '292700') % 97:02d}" + body)
        return "".join(next(new) if c in "0123456789" else c for c in text)

    def _name(self, text: str, column: str) -> str:
        words = list(re.finditer(r"[^\W\d_]+(?:['’][^\W\d_]+)*(?!\w*\.)", text))
        col = plain(column.rpartition(".")[2])
        last = bool(re.search(r"(?<!ad )(?<!adi )(?:soyad\w*|surname|last ?name)$", col))
        first = bool(re.fullmatch(r"(?:.* )?(?:ad|adi|isim|first ?name|given ?name|middle ?name)", col))

        def pick(m):
            w = m.group()
            family = last or not first and len(words) > 1 and m.start() == words[-1].start()
            pool, n = (_LAST if family else _FIRST), 0
            while fold(new := pool[self._hash("ad", fold(w), n) % len(pool)]) == fold(w):
                n += 1
            return _upper(new) if w.isupper() and len(w) > 1 else _lower(new) if w.islower() else new

        return re.sub(r"[^\W\d_]+(?:['’][^\W\d_]+)*(?!\w*\.)", pick, text)

    def _date(self, text: str) -> str:
        back = timedelta(days=self._hash("tarih", text) % 365 + 1)
        try:
            if m := _ISO.search(text):
                d = date(int(m[1]), int(m[3]), int(m[4])) - back
                new = f"{d.year:04d}{m[2]}{d.month:0{len(m[3])}d}{m[2]}{d.day:0{len(m[4])}d}"
            elif m := _TR.search(text):
                year = int(m[4]) + (1900 if len(m[4]) == 2 else 0)
                d = date(year, int(m[3]), int(m[1])) - back
                new = f"{d.day:02d}{m[2]}{d.month:02d}{m[2]}{str(d.year)[-len(m[4]):]}"
            elif re.fullmatch(r"(?:19|20)\d\d", text):
                return str(int(text) - back.days % 3 - 1)
            else:
                return "1980-01-01" if any(c in "123456789" for c in text) else text
        except (ValueError, OverflowError):       # "0000-00-00" gibi boş tarih
            return "1980-01-01" if any(c in "123456789" for c in text) else text
        return text[:m.start()] + new + text[m.end():]

    def _value(self, kind: str, text: str, column: str = "") -> str:
        same = " ".join(fold(text).split())
        if text.strip()[:1] in ("{", "[", '"') and (new := self._json(text)) is not None:      # tür ne olursa olsun JSON, JSON kalır
            return new
        if kind == "PERSON":
            return self._name(text, column)
        if kind == "EMAIL":                       # example.com ayrılmış alan adıdır, posta kimseye gitmez
            return f"kisi.{self._hex(12, 'eposta', same)}@example.com"
        if kind == "PHONE":
            return self._phone(text)
        if kind == "IBAN":
            return self._iban(text)
        if kind in ("TCKN", "ID", "CARD", "PLATE", "BARCODE"):
            return self._code(text)
        if kind in ("BIRTH", "DATE"):
            return self._date(text)
        h = self._hash(kind, same)
        if kind == "ADDRESS":
            return f"{_STREET[h % 16]} Mah. {_STREET[h // 16 % 16]} Sok. No: {h // 256 % 120 + 1} {_CITY[h // 65536 % 16]}"
        if kind == "BIRTHPLACE":
            return _CITY[h % 16]
        if kind == "ORG":
            return f"Örnek Firma {h % 10**6}"
        if kind == "IP":
            return f"10.{h % 256}.{h // 256 % 256}.{h // 65536 % 254 + 1}"
        if kind == "SECRET":
            return self._digits(text) if re.fullmatch(r"[0-9]+", text) else self._hex(min(len(text), 64), "gizli", text)
        new = f"Gizli-{self._hex(12, 'ozel', same)}"
        if re.fullmatch(r"\{.*\}", text.strip(), re.S):              # PostgreSQL dizisi
            return self._code(text, letters=False) if re.fullmatch(r"[\d{},.\s-]*", text) else "{" + new + "}"
        return new

    def _json(self, text: str) -> str | None:
        """Yapı ve alan adları kalır, içindeki bütün değerler değişir."""
        def walk(v):
            if isinstance(v, dict):
                return {(self._value("CUSTOM", k) if "@" in k or sum(c.isdigit() for c in k) >= 7 or " " in k else k): walk(x) for k, x in v.items()}
            if isinstance(v, list):
                return [walk(x) for x in v]
            if isinstance(v, bool) or v is None or v == "":
                return v
            if isinstance(v, (int, float)):
                return json.loads(self._code(json.dumps(v), letters=False)) if "e" not in json.dumps(v) else 0
            if "@" in v:
                return self._value("EMAIL", v)
            return self._code(v) if re.fullmatch(r"[\d.,+-]+|[0-9a-fA-F-]{16,}", v) else f"Gizli-{self._hex(12, 'ozel', ' '.join(fold(v).split()))}"

        try:
            return json.dumps(walk(json.loads(text)), ensure_ascii=False)
        except ValueError:
            return None
