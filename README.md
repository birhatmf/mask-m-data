# Mask Data — Türkiye'ye özel, tamamen çevrimdışı KVKK / PHI belge maskeleme

[![Tests](https://github.com/birhatmf/mask-m-data/actions/workflows/test.yml/badge.svg)](https://github.com/birhatmf/mask-m-data/actions/workflows/test.yml)
[![Lisans: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](#lisans)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)](#i̇ndirme)

> **Proje deposu:** <https://github.com/birhatmf/mask-m-data> · **Tanıtım & indirme:** <https://maskingmydata.com>

PDF, Excel, Word, görüntü ve metin belgelerindeki kişisel verileri (KVKK / PHI) **tamamen çevrimdışı**, **buluta çıkmadan** ve **kalıcı** olarak maskeleyen kurumsal belge güvenliği uygulaması.

PyTorch veya GPU gerektirmez. CPU üzerinde yerel **ModernBERT-TR-PII-NER (INT8 ONNX)**, **RapidOCR (PP-OCRv5 Latin)** ve deterministik kurumsal kural + checksum motorunu birleştirir.

---

## Neden Mask Data?

Hastane epikrizleri, e-Nabız tahlil çıktıları, sigorta hasar dosyaları ve İK belgeleri dış paylaşım için kişisel verilerden arındırılmalı. Bulut tabanlı maskeleme araçları belgeyi dışarıya gönderir; Mask Data **hiçbir ağ çağrısı yapmaz** — dosyalar yalnızca kendi bilgisayarınızda (veya kendi sunucunuzda) işlenir.

| | Bulut araçları | **Mask Data** |
|---|---|---|
| Belge nerede işlenir | Üçüncü taraf sunucu | **Sizin cihazınız** |
| Ağ erişimi | Zorunlu | **Sıfır (çevrimdışı)** |
| Türkçe KVKK alanları | Genelde zayıf | **25 sınıf NER + checksum** |
| Klinik içerik koruması | Genelde yok | **Veto + bağlam kalibrasyonu** |
| Maliyet / eklenti | Abonelik | **Ücretsiz, açık kaynak** |

---

## Öne çıkanlar

- **5 kurumsal politika profili:** `medical`, `medical_provizyon`, `insurance_auto`, `strict_kvkk`, `pseudonymize`.
- **8 belge ailesi:** PDF (dijital + taranmış), XLSX/XLSM/XLS, DOCX, JPG/PNG/TIFF/BMP/WebP, TXT/MD/CSV/TSV/JSON/HTML/XML/RTF.
- **Doğrulanmış çıktı:** Her maskeleme sonrası çıktı yeniden taranır; kalan PII ya da barkod varsa **dosya silinir** ve hata döner (güvenli olmayan çıktı asla yazılmaz).
- **Klinik koruma:** Tanı, ilaç, doz, tahlil, eponimler ("Behçet", "Parkinson") ve ICD-10 kodları yanlışlıkla maskelenmez.
- **KVKK denetim günlüğü:** Ham PII içermez; yalnızca SHA-256 özet, tarih, profil ve kategori sayıları (`~/.mask-data/audit/audit.jsonl`).
- **3 giriş yolu:** Masaüstü uygulaması (kısayol + sağ tık), web arayüzü (yerel), CLI.

---

## Hızlı başlangıç

### Son kullanıcı (terminal gerekmez)
1. İşletim sisteminize uygun paketi [maskingmydata.com](https://maskingmydata.com) adresinden indirin.
2. Kurun ve **Mask Data** simgesine tıklayın — özel bir pencerede açılır (tarayıcı adresi gerekmez).
3. Belgenizi bırakın; **Kurulum & Sağ Tık** sekmesinden sağ tık menüsünü de tek tıkla kurun.

### Geliştirici / IT kurulumu

```bash
git clone https://github.com/birhatmf/mask-m-data.git
cd mask-m-data
python -m venv .venv
.venv/bin/pip install -e '.[ocr,ai,office,dev]'

# Yerel Türkçe PII NER ONNX modelini indir (SHA-256 doğrulamalı, ~144 MB, Apache-2.0)
.venv/bin/python scripts/prepare_models.py --ner modernbert

# Raporda "anlaşılır" bir başlangıç için OCR ağırlıkları (ilk çalıştırmada indirilir)
.venv/bin/python scripts/prepare_models.py --ocr

.venv/bin/mask-data-app          # terminalsiz masaüstü pencere
# veya
.venv/bin/mask-data rapor.pdf --preset medical --report rapor.report.json
```

---

## Üç çalışma modu

1. **Otomatik & Toplu Filtrele** — Tekli/çoklu (50 dosyaya kadar) PDF, Office, görüntü ve metin; `rapor.json` ile ZIP indirimi. İsteğe bağlı Allowlist/Denylist, parola korumalı PDF, etiket damgalama ve **Ön İncele & Onayla** ekranı.
2. **Manuel Stüdyo & Etiketle** — Yapay zekâdan %100 bağımsız; yalnızca çizdiğiniz bölgeler karartılır (`Ctrl+Z`, yakınlaştırma, özel etiket, JSON dışa aktarma).
3. **Kurulum & Sağ Tık + KVKK Denetim Günlüğü** — İşletim sistemine özel sağ tık ve kısayol yönetimi; tek tıkla **Denetim CSV** raporu.

---

## Komut satırı (CLI)

```bash
.venv/bin/mask-data rapor.pdf --preset medical --report rapor.report.json
.venv/bin/mask-data hasar.pdf --preset insurance_auto --stamp-labels -o hasar.masked.pdf
.venv/bin/mask-data liste.xlsx -o liste.masked.xlsx
```

| Profil | Amaç |
|---|---|
| `medical` *(varsayılan)* | Klinik/hastane raporu — tanı ve tahlil korunur |
| `medical_provizyon` | Sağlık provizyonu — kurum ve hekim korunur, hasta kimliği kalkar |
| `insurance_auto` | Kasko/trafik hasar — plaka, VIN, poliçe/hasar no, kart, VKN dahil |
| `strict_kvkk` | Tam dış paylaşım — tüm tarihler dahil azami gizlilik |
| `pseudonymize` | Tutarlı HMAC takma ad (`[PERSON_9f2a1c]`) |

---

## Projeyi denemek (kaynaktan)

Depo herkese açık. Tarayıcıdan denemek isterseniz:

```bash
git clone https://github.com/birhatmf/mask-m-data.git
cd mask-m-data
python -m venv .venv && .venv/bin/pip install -e '.[ocr,ai,office]'
.venv/bin/python scripts/prepare_models.py --ner modernbert
.venv/bin/mask-data-web        # http://127.0.0.1:8000
```

Katkı sağlamak için `main`'e PR açın; testler `.venv/bin/python -m unittest discover -s tests -v` ile koşar (CI: `test.yml`).

> **Not:** Genel amaçlı public bir maskeleme servisi sunulmuyor; ürün yerel/çevrimdışı çalışacak şekilde tasarlandı. [maskingmydata.com](https://maskingmydata.com) yalnızca tanıtım ve kurulum paketlerini barındırır.

---

## Taşınabilir Paket Üretme

```bash
.venv/bin/pip install -e '.[build]'
.venv/bin/python scripts/prepare_models.py --ner modernbert --out models
.venv/bin/python scripts/prepare_models.py --ocr --out models
.venv/bin/python scripts/build_portable.py      # dist/MaskData (veya dist/Mask Data.app)
```

Çıktı `dist/` altında; içinde `MaskData-Baslat` ve `MaskData-SagTik-Kur` yardımcı kısayolları hazır gelir. Modeller `models/` dizininden otomatik gömülür.

---

## Güvenlik & Gizlilik Sınırları

- Çalışma zamanında **sıfır dış ağ erişimi**; yerel web arayüzü sıkı `Content-Security-Policy: default-src 'self'` ve `same-origin` korumasıyla yalnızca `127.0.0.1` üzerinde çalışır.
- **DNS-rebinding savunması:** Host başlığı yerel adlarla sınırlandırılır (`MASK_DATA_ALLOWED_HOSTS`).
- **Model tedarik zinciri:** `scripts/prepare_models.py` indirilen ONNX ağırlığını bilinen SHA-256 özetiyle doğrular (`MASK_DATA_MODEL_PINS` ile sabitlenebilir).
- **Taranmış/bozuk PDF'ler:** Hizasız gizli OCR katmanları (`3 Tr` sandwich PDF) kalıcı olarak temizlenir; redaksiyon sonrası çıktı doğrulanır.
- Denetim ve hata günlükleri **hiçbir zaman belge içeriğini, hasta adını veya ham kişisel verileri yazmaz**.

---

## Test

```bash
.venv/bin/python -m unittest discover -s tests -v
```

CI `.github/workflows/test.yml` üzerinde Python 3.10 & 3.12 matrisiyle, Tesseract (tur/eng) ve NER modeliyle koşar.

---

## Lisans

Kaynak kod Apache-2.0 altında lisanslanmıştır. Kullanılan modeller:
- **ModernBERT-TR-PII-NER** — `ytu-ce-cosmos/modernbert-tr-pii-ner`, Apache-2.0.
- **RapidOCR** (PP-OCRv5 Latin) — Apache-2.0.

> **KVKK uyarısı:** Bu araç, veri minimizasyonuna yardımcı olur. Kişisel veri işleyen kuruluşlar olarak aydınlatma, açık rıza, saklama-imha ve VERBİS yükümlülükleri kullanıcıya aittir.
