# Çatı Güneş Potansiyeli — Backend (Hesap & Entegrasyon Servisi)

Çatı bazlı güneş enerjisi
potansiyeli karar destek sistemi. Bu klasör, tek dosyalık HTML prototipinden
**büyütülebilir bir sisteme** geçişin backend temelidir.

FastAPI (Python) ile yazılmıştır — yaygın Python/PostGIS birikimiyle
uyumlu, okunması ve devralınması kolay, otomatik API dokümanı üreten bir çatı.

---

## Neden bu mimari

Sistem dört bağımsız katmana ayrılır. Ayrım, hem bakımı hem de ileride
ölçeklenmeyi mümkün kılar:

1. **Statik önyüz (frontend).** `gunes_harita.html` + `parametreler.js`. Harita,
   arayüz, etkileşim. Sunucu durumu tutmaz; bir CDN'den milyonlarca kullanıcıya
   ucuza dağıtılabilir.
2. **Hesap servisi (bu backend, `/hesapla`).** kWp + bina tipi → üretim,
   tasarruf, CO₂, geri ödeme. **Durumsuz (stateless):** hiçbir oturum/durum
   tutmaz, dolayısıyla arkasına yük dengeleyici koyup istediğin kadar kopya
   çalıştırabilirsin — hepsi aynı sonucu verir. 3M kullanıcının önündeki tek
   gerçek darboğaz budur ve yatay ölçeklenir.
3. **Entegrasyon / proxy katmanı (`/parsel`, `/idari`, `/kur`, `/uretim`).** Dış
   servisler (TKGM MEGSIS, PVGIS, döviz) **sunucudan** çağrılır. Bu kritik:
   tarayıcı bu servislere doğrudan gidince CORS'a takılır ve kurum ağı /
   yetkilendirme yönetilemez. Sunucu-sunucu çağrıda bu sorunlar yoktur; ayrıca
   önbellek buraya konur (dış servisler az yüklenir).
4. **Config (tek doğru kaynak, `parametreler.json`).** Tüm fiyat/tarife/üretim
   parametreleri burada. Fiyat değişince yalnızca bu dosya güncellenir; kod
   değişmez, sunucu yeniden başlatılmaz (dosya değişince otomatik yeniden okunur).
   Frontend de `/config` uç noktasından bunu çekebilir → parametre iki yerde
   tutulmaz.

> Not: Harita önyüzü, akıcılık için hesabı şu an tarayıcıda da yapabiliyor
> (chunked). `/hesapla` uç noktası; toplu/rapor/entegrasyon senaryoları ve
> ileride ağır bölgesel hesaplar için sunucu tarafını sağlar. İkisi de aynı
> `parametreler` kaynağını kullandığından sonuç birebir aynıdır.

---

## Uç noktalar

| Yöntem | Yol | Açıklama |
|---|---|---|
| GET | `/saglik` | Servis durumu |
| GET | `/config` | Parametre tablosu (frontend bunu çeker) |
| GET | `/kur` | Güncel USD/TRY (önbellekli, ECB/Frankfurter) |
| POST | `/hesapla` | Bina listesi → üretim/tasarruf/geri ödeme + toplam |
| GET | `/idari/ilce?ilId=` | TKGM ilçe listesi (proxy) |
| GET | `/idari/mahalle?ilceId=` | TKGM mahalle listesi (proxy) |
| GET | `/parsel/koordinat?lat=&lon=` | TKGM parsel (proxy) |
| GET | `/parsel/adres?mahalleId=&ada=&parsel=` | TKGM parsel (proxy) |
| GET | `/uretim/ozgul?lat=&lon=&egim=&azimut=` | PVGIS özgül verim (proxy) |

Otomatik, interaktif API dokümanı: sunucu açıkken **`/docs`** (sunumda göstermek
için birebir — her uç noktayı tarayıcıdan deneyebilirsin).

---

## Çalıştırma

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate      # (opsiyonel ama önerilir)
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Dene:

```bash
curl localhost:8000/saglik
curl -X POST localhost:8000/hesapla -H "Content-Type: application/json" \
  -d '{"binalar":[{"kwp":10,"bina_tipi":"konut"},{"kwp":250,"bina_tipi":"ticari"}]}'
```

Tarayıcıda: `http://localhost:8000/docs`

---

## Frontend'i backend'e bağlama

`parametreler.js` içine bir `backend` adresi eklendiğinde önyüz; parsel/ilçe/
mahalle sorgularını ve döviz/parametreleri backend üzerinden yapacak şekilde
tasarlandı (adres boşsa mevcut haliyle tek başına da çalışır). Bağlama adımı
küçük ve bir sonraki iş kalemidir.

---

## Ölçek yol haritası (bugün değil — büyütmek isteyen ekip için)

Sıra, ihtiyaç geldikçe:

1. **Statik önyüzü CDN'e koy.** HTML/JS/harita karoları kenar sunuculardan
   dağıtılır; kaynak sunucu yükü ~0.
2. **Hesap servisini yük dengeleyici arkasında çoğalt.** Durumsuz olduğu için
   2 kopya da 200 kopya da sorunsuz. Otomatik ölçekleme (CPU'ya göre) eklenir.
3. **Önbellek katmanı (Redis).** `/kur`, `/idari/*`, `/parsel/*` yanıtları
   önbelleğe alınır — dış servislere trafik sabit kalır.
4. **Bina verisi PostGIS'te.** (Şema hazır: `schema.sql`.) Bölge sorgusu
   `ST_Within` ile veritabanında yapılır; sonuç mekansal indeksle hızlıdır.
5. **Önceden hesaplanmış karo (tile) katmanı.** Ülke ölçeğinde bina poligonları
   + kWp, vektör karo olarak servis edilir; harita yalnızca görünen alanı çeker.
6. **İzleme/kayıt.** Sağlık ucu + istek metrikleri (Prometheus vb.).

Bu adımların hiçbiri prototipi bloklamıyor; sistem bugün tek makinede çalışır,
her adım yalnızca daha çok kullanıcıya hazır hale getirir.

---

## Sonraki teknik adımlar (veri geldikçe)

- **DSM** gelince: `/uretim/ozgul` (PVGIS) aktifleştirilir; her çatının gerçek
  eğim/azimutuyla üretim — ve geri ödeme — binadan binaya farklılaşır.
- **Bina tipi otomatik:** TKGM entegrasyonu ya da modelin kendisi tipi belirler;
  şu an varsayılan "konut". Config'de `bina_tipleri` hazır.
- **Ortofoto + segmentasyon modeli:** çatı poligonları MS Building Footprints
  yerine yüksek çözünürlüklü ortofotodan üretilir (ince ayarlı U-Net).

---

*Parametrelerin gerekçesi ve kaynakları: `../maliyet_modeli.md`*
