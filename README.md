# mask-data

PDF ve XLSX hastane belgelerindeki kişisel verileri yerel olarak maskeleyen masaüstü
uygulaması, web arayüzü ve komut satırı aracı. Bulut servisi veya üretken yapay zekâ
kullanmaz.

## Desteklenenler

- Biçimler: metin katmanlı PDF, XLSX/XLSM/XLS, DOCX, görüntü (JPG/PNG/TIFF/BMP/WebP) ve metin belgeleri (TXT/MD/CSV/TSV/JSON/HTML/RTF); görüntü ve taranmış PDF sayfaları Tesseract ile yerel OCR kullanır
- Doktor/personel adı, sağlık kurumu/kuruluşu ve adres de kaldırılır; İngilizce alan adları (Patient Name, Doctor, Hospital, MRN, SSN) ve etiketsiz `HOSP...`/`DR...` numaraları, öykü yaşı (`46-year-old`) tanınır
- TCKN: etiketsiz numaralarda kontrol basamakları; etiketli alanlarda hatalı veya yıldızlı numaralar da kaldırılır
- E-posta, Türkiye cep/sabit hat ve 0850 telefonları (kurumsal numaralar da dahil)
- `Adı/Soyadı`, `Hastanın Adı, Soyadı`, Türkçe/ASCII yazımlar, anne/baba/refakatçi/alıcı/verici adı
- Doğum tarihi/yeri, yaş, cinsiyet, uyruk, medeni durum ve adres; birleşik doğum/cinsiyet/yaş alanları
- Hasta, protokol/dosya/işlem, rapor, biyopsi/sitoloji, numune, erişim, pasaport ve sigorta numaraları
- Metin katmanlı PDF: görsel satır/sütun düzenini dikkate alan, karakter koordinatlı kalıcı redaksiyon
- PDF'de saptanabilen QR ve barkodların yerel tespiti ve kaldırılması; kod içeriğine bağlantı isteği yapılmaz
- Aynı PDF'de bulunan tam adların ve yeterince uzun kayıt numaralarının etiketsiz tekrarları
- XLSX: görünür/gizli sayfalardaki hücreler, yorumlar, bağlantılar ve özellikler
- Ham değer veya dosya adı içermeyen SHA-256 tabanlı işlem raporu

Tahlil sonuçları, referans aralıkları, tanı/bulgular ve işlem/rapor tarihleri
korunur; doktor/personel adı, kurum ve açık adres bilgisi kaldırılır. İşlem/rapor
tarihleri de dahil **tüm tarihleri** maskelemek için `MASK_DATA_MASK_ALL_DATES=1`
ayarlayın. Klinik yorumda kullanılacak yaş ve cinsiyet alanlarının da maskelendiğini
dikkate alın.

Araştırılan rapor aileleri, alan eşleştirmeleri ve sınırlar:
[Hastane formatları](docs/hospital-formats.md).

## Kurulum

```bash
python -m venv .venv
.venv/bin/pip install -e .
```

Görüntü ve taranmış PDF maskelemesi için OCR, DOCX için Office eki gerekir; ayrıca
sistemde Tesseract kurulu olmalıdır (`brew install tesseract tesseract-lang`,
`apt install tesseract-ocr tesseract-ocr-tur`):

```bash
.venv/bin/pip install -e '.[ocr,office]'
```

## Masaüstü uygulaması

macOS'ta Finder'dan [Mask Data.app](dist/Mask%20Data.app) dosyasına çift tıklayın.
Uygulama paketi bu proje klasöründeki `.venv` ortamını kullanır; proje taşınırsa uygulama
paketini de `dist` klasörüyle birlikte taşıyın. Terminalden başlatmak için:

```bash
.venv/bin/mask-data-desktop
```

Uygulama bir web sunucusu başlatmaz ve ağ bağlantısı kullanmaz. Dosya seçiciyle aynı
anda birden çok PDF/XLSX eklenebilir. Kaynak belgeler değiştirilmez; sonuçlar seçilen
klasöre `maskelenmis-rapor-001.pdf` veya `maskelenmis-veri-001.xlsx` gibi hasta adı
içermeyen adlarla yazılır. Bir dosya işlenemezse diğer belgeler devam eder ve hata
ilgili satırda gösterilir.

Sağ tık entegrasyonu arayüz açmadan seçili bir veya birden çok PDF'yi işler. Çıktı
kaynak dosyanın yanına `masked-dosya-ismi.pdf` adıyla yazılır; aynı ad zaten varsa
`masked-dosya-ismi-2.pdf` biçiminde yeni bir dosya oluşturulur. Kaynak değiştirilmez.

### İşletim sistemi entegrasyonu

macOS Finder Hızlı Eylemi (uygulama yolunu kendi kurulumunuza göre verin):

```bash
./integrations/macos/install-context-menu.sh "$(pwd)/dist/Mask Data.app"
```

Sonrasında PDF'lere sağ tıklayıp **Hızlı Eylemler > Mask Data ile filtrele** seçin.
Görünmüyorsa Sistem Ayarları > Gizlilik ve Güvenlik > Uzantılar > Finder bölümünden
eylemi açın.

Windows 10/11 PDF bağlam menüsü, yönetici yetkisi gerektirmeyen kullanıcı kaydıyla:

```powershell
powershell -ExecutionPolicy Bypass -File .\integrations\windows\install-context-menu.ps1 `
  -ExecutablePath "C:\Program Files\Mask Data\MaskData.exe"
```

Windows 11 sade menüsünde görünmezse **Daha fazla seçenek göster** bölümündedir.

Linux'ta Dolphin ve GNOME Files entegrasyonu:

```bash
./integrations/linux/install-context-menu.sh "$HOME/Applications/MaskData/MaskData"
```

Dolphin'de seçenek doğrudan sağ tık menüsünde; GNOME Files'ta **Betikler/Scripts**
altında görünür. Üç platformdaki kaldırma betikleri aynı klasörlerde `uninstall-...`
adıyla bulunur.

### Windows, macOS ve Linux paketi üretme

PyInstaller uygulamayı üzerinde çalıştığı işletim sistemi için paketler. Yerel paket:

```bash
.venv/bin/pip install -e '.[build]'
.venv/bin/pyinstaller --noconfirm --clean packaging/MaskData.spec
```

macOS çıktısı `dist/Mask Data.app`, Windows ve Linux çıktısı `dist/MaskData/`
klasörüdür. [GitHub Actions iş akışı](.github/workflows/build-desktop.yml) üç işletim
sisteminin kendi çalıştırıcısında paketleri ayrı ayrı üretir.

CI çıktıları geliştirme paketleridir. Kurum dışı dağıtımda macOS paketi Developer ID
ile imzalanıp notarize edilmeli; Windows paketi Authenticode sertifikasıyla
imzalanmalıdır. Böylece Gatekeeper ve SmartScreen uyarıları yönetilebilir.

## Web arayüzü

```bash
.venv/bin/mask-data-web
```

Ardından [http://127.0.0.1:8000](http://127.0.0.1:8000) adresini açın. Uygulama
yalnızca yerel ağ arayüzüne bağlanır. Yüklenen dosya geçici dizinde işlenir ve
yanıt tamamlandıktan sonra silinir.

## Komut satırı

```bash
.venv/bin/mask-data rapor.pdf --report rapor.report.json
.venv/bin/mask-data liste.xlsx -o liste.masked.xlsx
.venv/bin/mask-data tarama.jpg -o tarama.masked.jpg
.venv/bin/mask-data rapor.docx -o rapor.masked.docx
.venv/bin/mask-data notlar.md -o notlar.masked.md
```

Çıktı yolu verilmezse kaynak dosyanın yanına `.masked.<uzantı>` oluşturulur. Kaynak
dosyanın üzerine yazılmaz.

## Loglama ve sorun giderme

İşlem sırasında beklenmeyen bir hata oluşursa ayrıntı (istisna tipi ve tam yığın izi)
yerel bir günlük dosyasına yazılır. Varsayılan konum `~/.mask-data/logs/mask-data.log`
olup 1 MB'ta döndürülür. Günlük **hiçbir zaman belge içeriğini veya alan değerlerini
yazmaz**; yalnızca dosya yolları, istisna tipi ve yığın izi tutulur.

| Ortam değişkeni | Etki |
| --- | --- |
| `MASK_DATA_LOG_FILE` | Günlük dosyasının yolu |
| `MASK_DATA_LOG_DIR` | Varsayılan `mask-data.log` için klasör |
| `MASK_DATA_LOG_LEVEL` | Dosyaya yazılan en düşük seviye (varsayılan `INFO`) |
| `MASK_DATA_LOG_STDERR=1` | Kayıtları canlı olarak stderr'e de yaz |

Masaüstü uygulamasında satır durumu `Hata` olduğunda detayda artık istisna tipi
görünür; uçbirimde `--context-filter` hataları da istisna tipiyle yazılır. Komut
satırında tam yığın izini ekrana almak için `--debug`, canlı günlük için
`MASK_DATA_LOG_STDERR=1` kullanın.

## Güvenlik sınırı

Taranmış PDF ve görüntüler yerel Tesseract OCR ile işlenir; düşük çözünürlük, el
yazısı ve bozuk metin kaçabilir. Kural tabanlı tespit kusursuz değildir ve çıktı
paylaşılmadan önce insan kontrolünden geçirilmelidir. Sonraki teknik adım Türkçe
kişi/adres NER'idir.

## Test

```bash
.venv/bin/python -m unittest discover -s tests -v
```
