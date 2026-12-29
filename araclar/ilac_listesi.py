"""TİTCK'nin ruhsatlı ilaç Excel'inden koruma listesi çıkarır.

python araclar/ilac_listesi.py liste.xlsx
Çıktı: ~/.maskdata/ilaclar.txt (uygulama yeniden açılınca kullanılır)
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from openpyxl import load_workbook

from maskdata.model import fold

HEADERS = ("ilac adi", "urun adi", "etkin madde", "ticari adi")
SKIP = set("film kapli tablet kapsul surup ampul flakon enjeksiyonluk cozelti krem merhem jel damla sprey toz oral icin iceren hazir gibi forte plus retard bebek cocuk".split())
# İlaç adı olup kişi adı da olabilen kelimeler listeye alınmaz; kişi adı sızmasından iyidir.
NAMES = set("ali aysu deniz defne derya ela eda ece ege esra inci ilgin mira melis nil nisa sena selin sera serra tuna vera yasemin lara dila mina asya ada can cem efe kaan arda".split())


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 1
    words: set[str] = set()
    for ws in load_workbook(sys.argv[1], read_only=True, data_only=True).worksheets:
        cols: list[int] = []
        for row in ws.iter_rows(values_only=True):
            if not cols:
                cols = [i for i, v in enumerate(row) if v and any(h in fold(str(v)) for h in HEADERS)]
                continue
            for i in cols:
                if i < len(row) and row[i]:
                    first = re.split(r"[\s,/(+]+", fold(str(row[i])).strip())
                    words |= {w for w in first[:2] if len(w) >= 4 and w.isalpha() and w not in SKIP and w not in NAMES}
    if not words:
        print("Bu dosyada 'İlaç Adı' ya da 'Etkin Madde' sütunu bulunamadı.")
        return 1
    out = Path.home() / ".maskdata" / "ilaclar.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(sorted(words)) + "\n", encoding="utf-8")
    print(f"{len(words)} kelime yazıldı: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
