# Maskingmydata

Kişisel verileri belgelerden bu bilgisayarda kapatır. Tanı ve ilaçlar okunur kalır; kişiler "Hasta 1", "Doktor 1", "Hasta Yakını 1" gibi etiketlenir, böylece metnin anlamı bozulmaz.

Veriler bilgisayardan çıkmaz. İlk kurulumda internet gerekir, sonrasında çevrimdışı çalışır.

## Kurulum

### Mac

`Baslat.command` dosyasına çift tıklayın. İlk açılışta ortamı kurar.

### Windows

`Baslat.bat` dosyasına çift tıklayın. Python 3.10 ile 3.13 arası bir sürüm kurulu olmalı.

### Linux

```bash
./Baslat.sh
```

İlk çalıştırmada `.venv-linux` klasörüne ortamı kurar ve İngilizce modeli indirir. Python 3.10 ile 3.13 arası bir sürüm yoksa [uv](https://docs.astral.sh/uv/) kuruluysa onu kendisi bulur.

## Modeller

Uygulama iki ad tanıma modeli kullanır. Model dosyaları `models/` altında durur ve git'e girmez.

### İngilizce model (indirilir)

```bash
python araclar/modelleri_indir.py
```

Betik `Project-Bastion/english-pii-detector` modelini (Apache-2.0, yaklaşık 87 MB) `models/ner-en/` altına indirir ve SHA-256 özetini doğrular. Tekrar çalıştırırsanız eksik ya da bozuk dosyaları yeniden indirir, sağlam olanlara dokunmaz.

Başka bir klasöre indirmek için: `python araclar/modelleri_indir.py --hedef /yol/klasor`. Uygulama o klasörü `MASKDATA_NER_EN_DIR` ortam değişkeniyle de bulabilir.

### Türkçe model (elle kopyalanır)

Türkçe model `models/ner/` klasöründe durur:

- `config.json`
- `tokenizer.json`
- `*.onnx` (INT8 ONNX; bugünkü dosya `model_int8.onnx`, yaklaşık 111 MB)

Bu dosyalar başka bir bilgisayardan kopyalanmalıdır (ör. proje klasöründeki `models/ner/`). Betik şu an bu modeli indirmez. Model yoksa uygulama açılır, ancak Türkçe serbest metindeki adlar kapatılmaz ve belge "hazır" sayılmaz.

Klasör başka bir yerdeyse `MASKDATA_NER_DIR` ortam değişkeniyle gösterebilirsiniz.

### Kontrol

Uygulamada Ayarlar altında veya komut satırında şu iki klasöre bakın: `models/ner/` ve `models/ner-en/`. Her ikisinde de dosyalar varsa, İngilizce belge de Türkçe belge de tam olarak işlenir.

## Kullanım

Uygulamayı açmak için başlatıcıyı çalıştırın. Ya da komut satırından:

```bash
python -m maskdata                         # uygulama
python -m maskdata rapor.pdf               # rapor-maskeli.pdf üretir (çıkış kodu 2: kontrol edin)
python -m maskdata --sahte uye.csv         # tablolara etiket yerine gerçekçi sahte değer yazar
python -m maskdata dokum.sql               # dokum-maskeli.sql: yüklenebilir sahte kopya
python -m maskdata --kisayol               # panodan maskele ve yapıştır (deneysel)
```

Çıkış kodları: `0` hazır, `2` gözle kontrol gerekli, `1` hata.

### Veritabanı dökümleri

Yapay zekâ aracı gerçek veritabanına bağlanmaz; maskeli dökümün yüklendiği yerel test veritabanını görür.

1. Düz SQL döküm alın: `pg_dump --format=plain`, `mysqldump`, SQLite `.dump`.
2. Sütunlara bakın: `python -m maskdata --sutunlar dokum.sql`
3. Gerekirse karar verin: `--ac musteriler.notlar`, `--kapat siparisler.tutar`, `--ac "sayfalar.*"` (tablonun tamamı), `--onay-sil` kararı geri alır.
4. Maskeleyin: `python -m maskdata dokum.sql` ve `dokum-maskeli.sql` dosyasını test veritabanına yükleyin.

Notlar:

- Aynı değer bütün dosyalarda aynı sahte değere gider. Geçerli TCKN, VKN, IBAN ve kart numaraları geçerli kalır.
- Sahte değerler `~/.maskdata/sahte.anahtar` ile üretilir. Anahtar bu bilgisayarda kalır; kaybolursa yeni kopyalar eskileriyle eşleşmez.
- Anlaşılamayan ve serbest metin sütunları, siz açık onaylamadıkça kapalı çıkar. Kararlar kimin verdiğiyle birlikte `~/.maskdata/ayarlar.json` içinde durur.
- `id` gibi anahtar sütunlar, tutarlar ve tarihler kural gereği açıktır.
- Sahte TCKN ya da telefon rastlantıyla gerçek birine ait olabilir; test ortamından SMS ya da arama göndermeyin. E-postalar `example.com` adresidir.
- Kopya anonim değil, takma adlı veridir.
- Kaynak kod ve `.env` dosyaları taranmaz. İkili (`pg_dump -Fc`) döküm ve CSV biçimli COPY açılmaz.

### Sağ tık menüsü (macOS ve Windows)

Uygulamada Ayarlar > "Sağ tık menüsünü kur" ya da `python -m maskdata --sagtik-kur`. Dosyaya sağ tıklayıp "Maskingmydata ile filtrele" dediğinizde maskeli kopya aynı klasöre yazılır. Emin olunamayan yer varsa dosya adı `-kontrol-edin` ile biter. Var olan dosyanın üstüne yazılmaz.

### Toplu maskeleme

Toplu sekmesine dosya ya da klasör bırakın. Dosyalar sırayla maskelenir ve tek zip olarak iner; klasör düzeni korunur. Maskelenemeyen dosya diğerlerini durdurmaz.

### Kayıtlar

Her maskeli çıktı `~/.maskdata/kayitlar.jsonl` dosyasına bir satır yazar: zaman, kapatılan yer sayısı, kaynak ve çıktının SHA-256 özeti. Belgedeki değerler ve dosya adı yazılmaz (dosya adı Ayarlar'dan açılabilir). Kayıtlar sekmesinden belge başına PDF rapor ve Excel dökümü alınır.

## Kısayollar (uygulama)

| Tuş | İş |
| --- | --- |
| K / B | Sorulan yeri kapat / açık bırak |
| V | Bulunanlar ve Sonuç arasında geç |
| Ctrl+Z, ⌘Z | Geri al |
| Ctrl+S, ⌘S | Maskeli kopyayı indir |
| Ctrl+V, ⌘V | Kopyalanan görüntüyü ya da dosyayı aç |

## Elle stüdyo

PDF ve görüntülerde OCR, kural ve model çalışmaz; yalnızca çizilen kutular kapanır.

## Nasıl çalışır?

```
dosya -> okuyucu (pages.py, office.py, ocr.py, sql.py) -> ortak belge modeli (model.py)
      -> kesin kurallar (rules.py) + etiket ve sütun (labels.py, tables.py)
      -> dil ayırma (english.py): Türkçe satırda Türkçe model, İngilizcede İngilizce model ve kurallar
      -> birleştir, numarala (detect.py) -> kaydet ve doğrula (engine.py)
```

- Çakışan bulgular atılmaz; birleşimi kapatılır.
- Klinik koruma (`clinical.py`) yalnızca model sonucuna uygulanır.
- Model ya da OCR açılamazsa belge "hazır" sayılmaz.
- Barkod, maske çizilmeden önce aranır.
- Çıktı yazılmadan önce yeniden okunur; kapatılması gereken bir değer duruyorsa dosya oluşturulmaz.

## Ölçüm

```bash
python olcum/olc.py                        # Türkçe, sentetik set: yakalama %95 altı ya da klinik zarar %2 üstü ise hata verir
python olcum/olc.py olcum/ingilizce.json   # İngilizce set
python olcum/olc.py olcum/ingilizce-ayri.json
python -m unittest discover -s tests       # testler
```

- `olcum/sentetik.json`: 90 yapay Türkçe belge, 1.494 kişisel veri, 1.829 klinik ifade.
- `olcum/ingilizce.json` ve `olcum/ingilizce-ayri.json`: `olcum/ingilizce_uret.py` ile üretilen yapay İngilizce belgeler. İkinci set ilk ölçümde %93,5 yakaladı; sonra bir etiket eklendiği için artık bağımsız sayılmaz.
- Kurallar yapay setlere bakılarak ayarlandı. Gerçek belgelerle bağımsız ölçüm yapılmadı.

## Bilinen eksikler

- Kurum logoları ile siyah ya da silik kaşeler kapanmaz; elle kutu çizin.
- Hastane dışı belgelerde (sözleşme gibi) daha çok hata çıkar.
- Serbest metinde etiketsiz ve unvansız geçen adların bir kısmı kaçabilir.
- El yazısı denenmedi.
- Sağ tık menüsü Windows'ta ve macOS'te gerçek makinede denenmedi; Linux'ta yok.
- `.xls` çıktısında görüntüler ve yatay sayfa yapısı korunmaz.
- Döndürülmüş PDF sayfalarında kutular siyah kalır, üzerine etiket yazılmaz.
- Yaş ve cinsiyet kapatılmaz.
- İngilizce tıbbi notlar, gerçek hastane belgeleriyle denenmedi.

## Proje yapısı

- `src/maskdata/`: uygulama kodu
- `src/maskdata/ui/`: arayüz (HTML, CSS, JS)
- `tests/`: testler
- `olcum/`: ölçüm setleri ve betikler
- `araclar/`: yardımcı betikler (model indirme, ilaç listesi)
- `models/`: model dosyaları (git'e girmez)
