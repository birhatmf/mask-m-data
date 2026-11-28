# Mask Data (v1.0.0)

PDF, Excel, Word, görüntü ve metin belgelerindeki kişisel verileri (KVKK / PHI) **tamamen çevrimdışı** ve **buluta çıkmadan** kalıcı olarak maskeleyen kurumsal belge güvenliği uygulaması.

PyTorch veya GPU gerektirmez; CPU üzerinde yerel **ModernBERT-TR-PII-NER (INT8 ONNX)**, **RapidOCR (ONNX)** ve deterministik kurumsal kural motorunu birleştirir.

---

## Yazılımcı Olmayanlar İçin 2 Adımda Kullanım

### 1. Uygulamayı Başlatma (Terminal Gerekmez)
Kurulum yapıldıktan sonra **Masaüstü** veya **Uygulamalar / Başlat Menüsü** üzerinden **Mask Data** simgesine çift tıklayın.
Uygulama arka planda yerel sunucuyu otomatik açar ve adres çubuksuz bağımsız bir masaüstü penceresinde başlar.

*(İlk kez kurulum yapıyorsanız tek seferlik komut:)*
```bash
.venv/bin/mask-data-app --install-integration
```

### 2. Web Arayüzünden Tek Tıkla Sağ Tık Kurulumu
Uygulama içindeki **Kurulum & Sağ Tık** sekmesine geçin:
- İşletim sisteminiz (**Linux / Windows / macOS**) otomatik algılanır.
- **Sağ Tık Menüsünü Otomatik Kur** düğmesine tıklayın — herhangi bir PDF, Excel, Word veya görsele sağ tıklayıp **"Mask Data ile filtrele"** seçtiğinizde arayüz açılmadan dosyanın yanına `masked-...` kopyası üretilir.
- **Uygulama Kısayolunu Oluştur** düğmesiyle Masaüstü & Uygulamalar Menüsü kısayolunu tek tıkla kurup kaldırabilirsiniz.

---

## 3 Çalışma Modu (Calcite Arayüzü)

1. **Otomatik & Toplu Filtrele**
   - Tekli veya **çoklu PDF / Office / görüntü (50 dosyaya kadar)** paralel maskeleme ve `rapor.json` içeren tek ZIP indirimi.
   - **5 Kurumsal Politika Profili:**
     - `medical` — Klinik / Hastane Raporu (tanı ve tahlil korunur)
     - `medical_provizyon` — Sağlık Sigortası Provizyon (hastane/hekim ve tanı korunur, hasta kimliği kalkar)
     - `insurance_auto` — Kasko / Trafik Hasar (plaka, şasi/VIN, poliçe/hasar no, kredi kartı, VKN dahil)
     - `strict_kvkk` — Tam KVKK Anonimleştirme (tüm tarihler dahil azami gizlilik)
     - `pseudonymize` — Takma Adlandırma (`[PERSON_1]`, `[TCKN_1]` deterministik eşleme)
   - İsteğe bağlı **Allowlist / Denylist**, **parola korumalı PDF** açma, siyah kutuya **`[TCKN]` / `[PERSON]` etiket damgalama** ve etkileşimli **Ön İncele & Onayla** ekranı.
2. **Manuel Stüdyo & Etiketle (Tamamen Bağımsız)**
   - Otomatik yapay zekâ ve OCR motorundan **%100 bağımsız** çalışır.
   - Belgeniz anında temiz tuvalde açılır; yalnızca sizin çizdiğiniz ve etiketlediğiniz bölgeler kalıcı olarak karartılır (`Ctrl+Z` geri al, yakınlaştırma, özel kutu damgası, `manuel-etiketler.json` dışa aktarma).
3. **Kurulum & Sağ Tık + KVKK Denetim Günlüğü**
   - İşletim sistemine özel tek tıkla sağ tık & kısayol yönetimi.
   - **Ham PII içermeyen KVKK Denetim Günlüğü** (`~/.mask-data/audit/audit.jsonl`): yalnızca SHA-256 belge özeti, tarih, kanal, profil ve kategori sayıları tutulur; tek tıkla **Denetim CSV** raporu indirilebilir.

---

## Geliştirici & IT Kurulumu

```bash
python -m venv .venv
.venv/bin/pip install -e '.[ocr,ai,office,dev]'

# Yerel Türkçe PII NER ONNX modelini indir (~144 MB, Apache-2.0)
.venv/bin/python scripts/prepare_models.py --ner modernbert

# Uygulamayı terminalsiz pencere olarak aç
.venv/bin/mask-data-app
```

### Taşınabilir Paket Üretme (Windows / Linux / macOS)

```bash
.venv/bin/pip install -e '.[build]'

# ModernBERT ONNX modeli dahil %100 çevrimdışı taşınabilir paket:
.venv/bin/python scripts/build_portable.py --with-models
```

Çıktı `dist/MaskData/` klasöründe (macOS'ta `dist/Mask Data.app`) oluşur ve içinde `MaskData-Baslat` ile `MaskData-SagTik-Kur` yardımcı kısayolları hazır gelir.

### Komut Satırı (CLI)

```bash
.venv/bin/mask-data rapor.pdf --preset medical --report rapor.report.json
.venv/bin/mask-data hasar.pdf --preset insurance_auto --stamp-labels -o hasar.masked.pdf
.venv/bin/mask-data liste.xlsx -o liste.masked.xlsx
```

---

## Güvenlik & Gizlilik Sınırları

- Çalışma zamanında **sıfır dış ağ erişimi**; web arayüzü sıkı `Content-Security-Policy: default-src 'self'` ve `same-origin` korumasıyla yalnızca `127.0.0.1` üzerinde çalışır.
- Taranmış PDF'lerdeki hizasız gizli OCR metin katmanları (`3 Tr` sandwich PDF) kalıcı olarak temizlenir ve redaksiyon sonrası çıktı doğrulanır.
- Denetim günlüğü (`~/.mask-data/audit/audit.jsonl`) ve hata günlüğü (`~/.mask-data/logs/mask-data.log`) **hiçbir zaman belge içeriğini, hasta adını veya ham kişisel verileri yazmaz**.

## Test

```bash
.venv/bin/python -m unittest discover -s tests -v
```
