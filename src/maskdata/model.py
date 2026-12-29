"""Bütün formatların ortak belge modeli."""
from __future__ import annotations

from dataclasses import dataclass, field

Rect = tuple[float, float, float, float]

# Bir karakter bir karakter kalır; bulunan konumlar özgün metni gösterir.
_FOLD = str.maketrans(
    "ÇĞİIÖŞÜçğıöşüâîûÂÎÛČčÍíĢģ\u00a0\u202f：’‘–−",
    "cgiiosucgiosuaiuaiuggiigg  :''--",
)


def fold(text: str) -> str:
    """Türkçe ve OCR kaynaklı harf farklarını uzunluğu bozmadan eşitler."""
    out = text.translate(_FOLD)
    low = out.lower()
    return low if len(low) == len(out) else "".join(c.lower() if len(c.lower()) == 1 else c for c in out)


class MaskError(RuntimeError):
    """Kullanıcıya gösterilecek, ne yapılacağını söyleyen hata."""


@dataclass(slots=True)
class Box:
    start: int
    end: int
    page: int
    row: int
    rect: Rect          # çizim koordinatı
    conf: float = 1.0
    ocr: bool = False
    x0: float = 0.0     # okuma yönündeki yatay konum (sütun eşlemesi için)
    x1: float = 0.0
    line: int = 0       # görsel satır (maske kutusu buna göre çizilir)


@dataclass(slots=True)
class Doc:
    text: str
    boxes: list[Box] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    cells: list[tuple[int, int, str]] = field(default_factory=list)   # (başla, bitir, sütun başlığı)
    ruled: list | None = None                                         # çizgili tabloda aynısı
    database: bool = False                                            # veritabanı tablosu: her hücre cells içinde (tables.py)
    sign: str = ""                                                     # başlık satırının özeti: CSV ve Excel sütun onayı buna bağlıdır
    fixed: set[str] = field(default_factory=set)                       # ENUM ve mantıksal sütunlar: değerleri tablo yapısından gelir
    links: dict[str, str] = field(default_factory=dict)                # FOREIGN KEY: sütun -> gösterdiği sütun
    header: list | None = None                                        # sonraki sayfaya taşınan sütunlar


@dataclass(slots=True)
class Span:
    start: int
    end: int
    kind: str
    conf: float
    why: str
    role: str = ""
    label: str = ""
