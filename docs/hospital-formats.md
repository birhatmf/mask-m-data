# Hastane raporu kuralları

Son inceleme: 30 Eylül 2026. Yerel e-Nabız örneği incelendi; gerçek kişi bilgileri
testlere veya kaynak koda alınmadı. İnternet araştırmasında kullanıcı belgesi
paylaşılmadı. Aşağıdaki resmi kaynaklar alan sözlüğünü destekler; her HBYS'nin aynı
PDF düzenini kullandığı anlamına gelmez.

| Rapor ailesi | Kural kapsamı | Doğrulama |
| --- | --- | --- |
| e-Nabız tahlil çıktısı | Adı/Soyadı, doğum tarihi, cinsiyet, telefon, QR | Kullanıcının üç sayfalık yerel örneği; klinik tablo metinleri aynı kaldı |
| Laboratuvar / HBYS | Hasta adı, TCKN, protokol/dosya/işlem, numune/örnek/rapor no, doğum/cinsiyet/yaş | Yapay verilerle yan yana ve alt alta etiketler, sütun başlıkları |
| Patoloji | Biyopsi/sitoloji, hasta/dosya/barkod no, ad ve doğum bilgileri | Resmi alan listesi + yapay kural örnekleri; gerçek patoloji belgesi doğrulanmadı |
| Radyoloji | Hasta adı, erişim numarası, accession number, istem/rapor no | Resmi entegrasyon alanları + yapay kural örnekleri; gerçek radyoloji belgesi doğrulanmadı |
| Doku tipleme | Alıcı/verici/hasta adı, kimlik, protokol, hücre/serum numune no | Bakanlığın boş rapor şablonları + yapay etiket örnekleri |
| Epikriz / başvuru formları | Etiketli hasta adı, dosya, iletişim, anne/baba/yakın bilgileri | Ortak alan kuralları; serbest metnin bütünü için bir NER doğrulaması değildir |

## Teknik davranış

- Desteklenen biçimler: metin katmanlı PDF, XLSX, DOCX, görüntü (JPG/PNG/TIFF/BMP/WebP)
  ve metin belgeleri (TXT/MD/CSV/TSV/JSON/HTML/RTF). DOCX paragraf/tablo/üstbilgi
  run'ları, CSV/JSON yapı korunarak, görüntü ve taranmış PDF sayfaları OCR kelime
  kutuları düzeyinde maskelenir.
- `Adı/Soyadı`, `Adı, Soyadı`, `Adı-Soyadı`, `ADI SOYADI`, `Patient Name` gibi
  yazımlar aynı kategoriye gider. Nokta, eğik çizgi, iki nokta, boşluk ve satır
  ayrımları desteklenir. Türkçe karakter dönüşümü özgün karakter konumlarını korur.
- Etiketli TCKN alanları kontrol basamağı hatalı veya kısmen yıldızlı olsa da
  kaldırılır. Etiketsiz 11 haneli sayıların TCKN sayılması için kontrol basamağı aranır.
- Etiket ve değer ayrı PDF metin nesnelerinde olsa da görsel satırlar yeniden
  kurulur. Birden çok sütun başlığı ve hemen altındaki değerler x konumuyla eşlenir.
- Sayfalar arası aynı tam ad ve uzun kayıt numaraları da kaldırılır. Her sayı veya
  her büyük harfli sözcük kişisel veri sayılmaz.
- Maskeler karakter ve satır konumlarına uygulanır. Bir kelimenin içinde
  `Cinsiyet:Erkek` gibi bitişik yazılmış etiket korunur, yalnızca değer kaldırılır.
- PDF QR/barkodları ZXing ile yerel olarak aranır ve bulunabilen alanlar kaldırılır.
  Kod içeriği loglanmaz, içindeki URL açılmaz. Çıktı yeniden kod taramasından geçer.
- PDF metadata, yer imleri, dosya ekleri, form alanları, açıklamalar ve bağlantılar
  kaldırılır; çıktı yeni dosyaya tam kayıt yapılır. Tespit edilen alanların boşaldığı
  ve bilinen ad/numaraların kalmadığı tekrar kontrol edilir.
- Genel telefon/e-posta eşleşmeleri kurumsal alt bilgileri de maskeleyebilir.
- PDF QR/barkod işlemi XLSX içindeki gömülü görsellere uygulanmaz.

## Korunan içerik ve sınırlar

Tahlil değerleri, referans aralıkları, bulgular/tanı ve rapor/tetkik tarihleri korunur.
Doktor/personel adı, sağlık kurumu ve açık adres kaldırılır; yaş ve cinsiyet varsayılan
olarak kaldırılır. `MASK_DATA_MASK_ALL_DATES=1` ile işlem/rapor tarihleri dahil tüm
tarihler maskelenir. Etiketsiz `HOSP...`/`DR...` kayıt numaraları ve `46-year-old` gibi
öykü yaşı ifadeleri de yakalanır.
Etiketli adresler sonraki bilinen alan veya boş satıra kadar, en çok üç satır alınır.
Serbest metinde Türkiye adres formatları (Mah./Sok./Cad./Bulv./No:/Ada/Parsel/P.K./OSB/
AVM/kampüs/marina/havalimanı/P.K./postrestant/pasaj vb.) tam kapsanır; ABD/Kanada/
Avustralya-Yeni Zelanda, Birleşik Krallık-İrlanda ve Kıta Avrupası formatları ayırt edici
posta kodu veya cadde türü + numara birlikte bulunduğunda maskelenir. Tahlil değerleri,
dozlar ve yalnızca tarih içeren satırlar adres sayılmaz.

Regex tüm olası belgelerde eksiksiz kişisel veri tespiti sağlayamaz. İlk kez serbest
metinde geçen etiketsiz kişi/adresler, alışılmadık alan adları, el yazısı, fotoğraf
içindeki bilgiler, bozuk metin katmanı ve okunamayan kodlar kaçabilir. Satır/sütun
eşleştirmesi yatay, yakın hizalı alanlar içindir; düzensiz/üst üste gelen yerleşimler
ayrı şablon veya inceleme gerektirir. Tam görüntü sayfaları ve görüntü dosyaları
yerel Tesseract OCR ile işlenir; OCR hataları, düşük DPI ve el yazısı kaçabilir. Metin
ve taranmış içeriğin karışık olduğu sayfalarda görüntüdeki yazılar OCR'a dahil edilir.
Sonuç tam anonimleştirme veya otomatik KVKK uygunluğu beyanı değildir.

## İncelenen birincil kaynaklar

- [e-Nabız veri kategorileri](https://enabiz.gov.tr/AydinlatmaMetni/AydinlatmaMetniTr): kimlik, iletişim ve YUPASS alanları.
- [Sağlık Bakanlığı doku tipleme rapor şablonları](https://dosyamerkez.saglik.gov.tr/Eklenti/55384/0/doku-tipleme-laboratuvarlari-sonuc-rapor-formatlaripdf.pdf): hasta/alıcı/verici, protokol ve numune alanları; kurumun sayfa düzenini değiştirebildiği belirtilir.
- [Vakfıkebir Devlet Hastanesi patoloji hizmetleri](https://vakfikebirdh.saglik.gov.tr/TR-622447/patoloji-laboratuvar-hizmetleri.html): hasta adı, doğum tarihi, dosya/barkod ve sorumlu doktor alanları.
- [Sağlık Bakanlığı Teleradyoloji entegrasyon kılavuzu](https://teleradyoloji.saglik.gov.tr/docs/TeletipVeTeleradyolojiSistemiEntegrasyonKilavuzu_3.60.pdf): PatientName ve AccessionNumber/erişim numarası ile rapor içerikleri.
- [ZXing Python resmi belgeleri](https://github.com/zxing-cpp/zxing-cpp/tree/master/wrappers/python): barkod konumu ve format tespiti.

## Tekrarlanabilir kontrol

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Testler yalnızca yapay kimlikler kullanır. PDF sütun sırası, bitişik etiket/değer,
tekrarlanan adlar, klinik değerlerin korunması, döndürülmüş sayfalar, QR ve Code128,
XLSX ortak etiketleri ve web yüklemesi kapsanır. Gerçek kullanıcı PDF'si depoya test
verisi olarak eklenmez.
