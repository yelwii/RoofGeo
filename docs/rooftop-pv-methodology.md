# Çatı Üstü GES: Üretim ve Maliyet/Getiri Hesaplama Metodolojisi

> **Summary (the document below is in Turkish).** This is the design reference for estimating rooftop PV output and economics, from usable roof area to system size, energy yield, self-consumption, payback, NPV, IRR and LCOE.
> It also summarises the Turkish netting and licensing rules as understood in 2026 and lists its sources.
> It describes the intended method, and not every step is implemented: for example, the code has no PostGIS stage, no YOLOv8 model and no hourly netting simulation.
> The values the application actually uses are in `backend/parameters.json`.

**Amaç:** Segmentasyon + PostGIS ile bulunan kullanılabilir çatı alanından başlayarak; sistem boyutu, günlük/aylık/yıllık üretim, öz tüketim/şebeke satışı, geri ödeme süresi, NPV, IRR ve LCOE'ye kadar mülk sahibinin soracağı tüm soruları cevaplayacak uçtan uca, kaynaklı bir hesap zinciri.

**Kaynaklar:** Bu belge, yüklenen 5 akademik/teknik kaynak (bkz. §11) ile PVGIS (JRC) resmi metodolojisi ve Türkiye'nin güncel (2026) mevzuat/tarife verilerinin sentezidir. Sayısal varsayılanlar (§6) kaynaklıdır; parasal/mevzuat değerleri zamanla değiştiği için kod tarafında **sabit yazılmamalı**, güncellenebilir parametre olarak tutulmalıdır.

---

## 0. Genel Hesap Akışı (Pipeline)

```
[1] Segmentasyon (U-Net/YOLOv8-seg) ──▶ Çatı poligonu
[2] PostGIS ──▶ Kullanılabilir alan A_usable (m²), eğim, azimut
[3] Sistem boyutlandırma ──▶ Kurulu güç P_kWp, panel adedi n
[4] PVGIS API (grid-connected) ──▶ H_POA (kWh/m²/yıl, aylık kırılım),
                                    Y_spec (kWh/kWp/yıl), PR
[5] Üretim modeli ──▶ E_yıl, E_ay, E_gün (+ n yıl için degradasyonlu seri)
[6] Tüketim eşleştirme ──▶ Öz tüketim, şebekeye satış, mahsuplaşma
[7] Finansal model ──▶ Basit geri ödeme, NPV, IRR, LCOE, yıllık nakit akışı
[8] Rapor katmanı ──▶ Mülk sahibine yönelik soru-cevap çıktı seti (§9)
```

Adım [4] proje zaten PVGIS API'sini kullanıyor; bu belgedeki formüller PVGIS çıktısını (`H(i)_m`, `E_m`, opsiyonel `PR`) doğrudan tüketecek şekilde tasarlandı — PVGIS'in kendi güneşlenme modelini yeniden icat etmiyoruz, üstüne finansal katman ekliyoruz.

---

## 1. Sistem Boyutlandırma

### 1.1 Kullanılabilir alandan kurulu güç tahmini

```
n_panel = floor( A_usable × f_paketleme / A_panel )
P_kWp   = n_panel × P_panel_Wp / 1000
```

- `A_usable`: PostGIS'ten gelen kullanılabilir çatı alanı (m²)
- `A_panel`: tek panel alanı (tipik 2026 panel ~1.75–2.35 m², 550–630 Wp)
- `f_paketleme`: paketleme/yerleşim katsayısı — çekme payı, bakım koridoru, sıra-arası gölgeleme mesafesi, baca/havalandırma engelleri için düşülen pay.
  - Eğimli çatı, panel çatı eğimiyle aynı açıda monte → **0.85–0.92**
  - Düz çatı, optimum eğime rack ile kaldırılmış (sıra arası öz-gölgeleme mesafesi gerekir) → **0.55–0.70**
  - *(Bu katsayı akademik kaynaklardan değil, sektör pratiğinden gelen bir kaba tahmindir; nihai projede gölgeleme simülasyonuyla doğrulanmalı.)*

Pratik kısayol (ön-fizibilite / hızlı tahmin için): **150–200 Wp/m²** kullanılabilir çatı alanı başına — düz çatıda alt sınıra, eğimli/güney cepheli çatıda üst sınıra yakın.

### 1.2 Yasal üst sınır (Türkiye)

Lisanssız üretim yönetmeliğine göre mesken abonelerinde kurulu güç üst sınırı **25 kW**'a kadar; işyerlerinde bağlantı sözleşme gücünü aşamaz. Hesaplanan `P_kWp` bu sınırı aşıyorsa, sistem bu sınıra göre kırpılmalı ve kullanıcıya bilgi verilmelidir.

---

## 2. Üretim Tahmini (kWh/gün, kWh/ay, kWh/yıl)

### 2.1 Temel (klasik) formül

Güneş enerjisi literatüründe yaygın kısayol:

```
E = A × r × H × PR      [kWh]
```

- `A`: panel alanı (m²)
- `r`: panel verimi (%) — panelin nominal gücü / (panel alanı × 1000 W/m²)
- `H`: yıllık/aylık düzlem-üstü (plane-of-array) ışınım (kWh/m²)
- `PR`: Performans Oranı (aşağıda §2.3)

Bu formül `A × r = P_kWp` olduğundan aşağıdaki, PVGIS ile doğrudan uyumlu forma indirgenir — **projede önerilen ana formül budur**:

### 2.2 PVGIS-uyumlu spesifik verim formülü (önerilen)

```
Y_spec = PR × (H_POA / G_STC)        [kWh/kWp/yıl]   G_STC = 1 kW/m²
E_yıl  = P_kWp × Y_spec               [kWh/yıl]
```

- `H_POA`: PVGIS'in verdiği yıllık düzlem-üstü ışınım (kWh/m²/yıl), seçilen eğim/azimutla
- PVGIS API zaten `Y_spec`'i (kWh/kWp) ve aylık `E_m` değerlerini doğrudan döndürür (`outputformat=json`, `pvcalculation=1`) — bu durumda adım atlanıp PVGIS çıktısı doğrudan kullanılabilir; formül, PVGIS'in "kara kutu" değil, doğrulanabilir bir hesap olduğunu göstermek ve gerektiğinde offline/yedek hesap için verilmiştir.

### 2.3 Performans Oranı (PR), Kullanılabilirlik (Availability), Enerji Oranı (Energy Ratio)

Üç farklı ve birbirini tamamlayan metrik (NREL/FEMP 75 sistemlik federal PV filosu çalışmasına dayanır):

| Metrik | Tanım | Formül | Gerçek dünya tipik aralığı |
|---|---|---|---|
| **Availability (A)** | Sistemin çalışır durumda olduğu zaman oranı | (toplam süre − arıza süresi) / toplam süre | ~%89–98 |
| **Performance Ratio (PR)** | Sistem çalışırken, gerçek üretim / model (beklenen) üretim | ölçülen / modellenen (yalnızca "available" zaman dilimlerinde) | Almanya 100 sistem: %70–90 (medyan %84); ABD federal filo ortalaması ~%78.6; yeni/iyi bakımlı sistemlerde %90+ |
| **Energy Ratio (ER)** | Toplam ölçülen / toplam modellenen (Availability × PR etkisini birlikte içerir) | ER = A × PR (yaklaşık) | ~%58–98, ortalama ~%79 |

**Pratik öneri:** Ön-fizibilite hesaplarında `PR = 0.80–0.85` kullanılması, literatürdeki "gerçekçi beklenti" aralığıyla (Availability %95 × PR %85 ≈ Energy Ratio %79–80) uyumludur. PVGIS arayüzünde varsayılan "sistem kaybı" parametresi de benzer bir toplam kayıp (~%14 dolayında) varsayar; bu iki yaklaşım birbirini teyit eder ve karışık kullanılmamalıdır (PVGIS'in kendi kayıp parametresini kullanıyorsanız üstüne ayrıca PR çarpmayın — çift sayım olur).

PR'yi düşüren kayıp bileşenleri (tipik pay, referans amaçlı):

| Kayıp bileşeni | Tipik pay |
|---|---|
| Kablo/bağlantı kaybı | ~%1–2 |
| Mismatch (panel uyumsuzluğu) | ~%2 |
| İnvertör verimi | ~%2–3 |
| Kirlenme/toz (soiling) | %0–5 (bölgeye, temizlik sıklığına göre) |
| Gölgeleme | proje bazlı, 3B modelle ayrı hesaplanmalı |
| İlk yıl ışık kaynaklı bozunma (LID) | ~%1.5 |
| Nameplate toleransı | ~%1 |

### 2.4 Sıcaklık ve ışınım temelli detaylı model (opsiyonel, hassas hesap için)

PVGIS zaten sıcaklık etkisini modeline dahil eder; ancak offline/hızlı simülasyon veya duyarlılık analizi için HOMER'da da kullanılan klasik fiziksel model:

```
P_out = P_STC × f_PV × (G_T / G_STC) × [1 + K_P × (T_c − T_STC)]
```

- `P_STC`: panelin STC (1000 W/m², 25°C) altındaki nominal gücü (kWp)
- `f_PV`: derating (türetme) faktörü — kirlenme, kablo, DC/AC dönüşüm vb. birleşik kayıp katsayısı
- `G_T`: panele düşen anlık ışınım (kW/m²)
- `K_P`: güç sıcaklık katsayısı (tipik **−0.35% ile −0.45% / °C**, panel datasheet'inden alınmalı)
- `T_c`: panel hücre sıcaklığı (°C) — ortam sıcaklığı + ışınıma bağlı ısınma ile tahmin edilir
- `T_STC = 25°C`

Bu model, PVGIS'in saatlik/aylık serisiyle çapraz doğrulama veya PVGIS'siz senaryo (örn. offline batch hesap) için kullanılabilir; günlük kullanımda PVGIS API'sinin kendi çıktısı tercih edilmelidir.

### 2.5 Eğim (tilt) ve azimut düzeltmesi

Çatı eğimi optimum değilden farklıysa, yatay ışınım değeri panel düzlemine dönüştürülmelidir:

```
S_module = S_horizontal × sin(α + β) / sin(α)
α = 90° − φ + δ                         (güneş yükseklik açısı)
δ = 23.45° × sin(360° × (284 + d) / 365) (deklinasyon açısı, d = yılın günü)
```

- `φ`: enlem, `β`: panel eğim açısı
- Bu, PVGIS API'ye doğrudan `angle` (eğim) ve `aspect` (azimut) parametresi olarak geçilerek **PVGIS'e devredilebilir** — kendi kodunuzda yeniden hesaplamak yerine PVGIS'in `angle`/`aspect`/`optimalangles=1` seçeneğini kullanmak, hata payını azaltır. Formül burada, projenin PVGIS dışı bir "sanity check" katmanına ihtiyaç duyması ihtimaline karşı verilmiştir.

### 2.6 Yıllara göre degradasyon (25 yıllık ömür boyu üretim serisi)

```
E_t = E_1 × [1 − (D/100) × (t − 1)]      t = 1, 2, ..., N
```

- `D`: yıllık degradasyon oranı (%/yıl)
  - **Önerilen varsayılan:** ilk yıl −%2 (ilk ışık kaynaklı bozunma dahil), sonrasında yıllık **−%0.5** (doğrusal) — literatürde %0.5–1.0/yıl aralığı raporlanıyor; panel üreticileri genelde 25 yılda ≥%80 çıkış garantisi verir (bu da ortalama ~%0.7–0.8/yıl bileşik degradasyona denk gelir).
- `N`: proje ömrü, tipik **25 yıl** (panel performans garantisi ile hizalı); invertör ömrü genelde 10–15 yıl olduğundan finansal modelde ayrı bir "invertör değişim" gider kalemi eklenmelidir (§5.2).

### 2.7 Günlük/Aylık kırılım

```
E_ay(m)  = PVGIS'in verdiği aylık E_m [kWh]           (birebir kullan)
E_gün(m) = E_ay(m) / gün_sayısı(m)                     (ayın günlerine böl)
E_gün_ort_yıl = E_yıl / 365
```

Mülk sahibine "günde kaç kWh üretir" sorusunun cevabı **tek bir sayı değil**, mevsimsel bir aralık olarak verilmelidir (örn. "Ocak'ta günlük ort. X kWh, Temmuz'da günlük ort. Y kWh"), çünkü PVGIS'in aylık dağılımı yıl boyunca 2–4 kat değişebiliyor.

---

## 3. Tüketim Eşleştirme: Öz Tüketim, Şebekeye Satış, Mahsuplaşma

### 3.1 Türkiye 2026 mevzuat çerçevesi (özet — hesap mantığını belirler)

| Konu | Durum (Ağustos 2026 itibarıyla) |
|---|---|
| Lisans muafiyeti eşiği | Mesken: 25 kW'a kadar; işyeri: bağlantı sözleşme gücüne kadar |
| Mahsuplaşma dönemi — **mesken** aboneleri | **Aylık** mahsuplaşma korunuyor (üretim/tüketim ay içinde net­leştirilir, gün/saat bazında birebir örtüşme gerekmez) |
| Mahsuplaşma dönemi — **mesken dışı** (ticari/sanayi) | 1 Mayıs 2026'dan itibaren **saatlik** mahsuplaşmaya geçildi (2 Nisan 2026 tarihli yönetmelik değişikliği + 30.04.2026 tarih 14531 sayılı EPDK Kurul Kararı). Aynı saat diliminde tüketimi aşan üretim mahsuplaşma kapsamı dışında kalır, doğrudan şebekeye satışa konu olur. |
| Fazla üretimin satın alınması | Mesken aboneleri için ihtiyaç fazlası enerji, görevli tedarik şirketi tarafından **10 yıl** süreyle "aktif enerji bedeli" üzerinden satın alınır. |
| Yıllık tüketim eşiği (SKTT) | 2026 itibarıyla mesken abonesi için **4.000 kWh/yıl** üzeri tüketim Son Kaynak Tedarik Tarifesi'ne (daha yüksek birim fiyat) tabi olur. GES ile şebekeden çekimi azaltmak, bu eşiğin altında kalmayı kolaylaştırabilir — **bu, standart "kWh başına tasarruf" hesabının ötesinde ek bir finansal fayda kalemidir** ve modele opsiyonel bir "eşik altı kalma bonusu" olarak eklenmelidir. |

> ⚠️ Bu tablo yazım tarihi itibarıyla günceldir; mevzuat ve tarifeler EPDK kararlarıyla üç ayda bir değişebilir. Kod tarafında bu değerler **hardcode edilmemeli**, güncellenebilir bir konfigürasyon/parametre kaynağından (idealde EPDK'nın güncel tarife sayfasından periyodik çekilen) okunmalıdır.

### 3.2 Öz tüketim oranı (self-consumption ratio)

```
SC_ay(m) = min( E_ay(m), Tüketim_ay(m) ) / E_ay(m)     (üretimin ne kadarı yerinde tüketiliyor)
SS_ay(m) = min( E_ay(m), Tüketim_ay(m) ) / Tüketim_ay(m) (tüketimin ne kadarı GES'ten karşılanıyor = "öz yeterlilik")
```

Aylık ışınım dağılımı bilinen bir çatı için (PVGIS'in `H(i)_m` sütunundan), her ay için üretim ve girilen aylık tüketim profili karşılaştırılarak `SC` ve `SS` hesaplanır. Basit (profil verisi olmayan) senaryoda, ay içi üretim-tüketim örtüşmesi bilinmediğinden, **mesken için aylık net bakiye yeterlidir**; mesken-dışı 2026 sonrası saatlik mahsuplaşma senaryosunda ise saatlik yük profili (yoksa tipik gündüz/gece tüketim dağılımı varsayımı) gerekir — aksi halde öz tüketim oranı **fazla iyimser** tahmin edilir.

### 3.3 Aylık enerji dengesi ve gelir/tasarruf

Mesken (aylık mahsuplaşma) senaryosu için:

```
Fazla_ay(m)   = max(0, E_ay(m) − Tüketim_ay(m))
Eksik_ay(m)   = max(0, Tüketim_ay(m) − E_ay(m))
Tasarruf_ay(m)= min(E_ay(m), Tüketim_ay(m)) × Fiyat_alım(m)
Gelir_ay(m)   = Fazla_ay(m) × Fiyat_satış(m)
Fayda_ay(m)   = Tasarruf_ay(m) + Gelir_ay(m)
```

`Fiyat_satış` genelde `Fiyat_alım`'dan belirgin şekilde düşüktür (dağıtım bedeli, vergi ve marjlar satış bedeline yansımaz) — bu yüzden **öz tüketim oranı yüksek olan sistemler her zaman daha kısa geri ödeme süresine sahiptir**; sistem boyutlandırılırken çatı doluluk oranı kadar, "tüketim profiline göre aşırı büyütmemek" de bir optimizasyon parametresi olarak sunulmalıdır.

Mesken-dışı + saatlik mahsuplaşma senaryosunda formül aynıdır, ancak `Fazla_ay` ve `Eksik_ay` ay değil **saat** bazında hesaplanmalı ve toplanmalıdır — aksi halde gerçek dışı (şişirilmiş) öz tüketim ortaya çıkar.

---

## 4. Finansal Analiz

### 4.1 Basit Geri Ödeme Süresi (Simple Payback)

En temel, mülk sahibinin ilk sorduğu metrik:

```
Basit_Geri_Ödeme = Toplam_Sistem_Maliyeti / Yıl_1_Net_Yıllık_Fayda
```

Bu, degradasyon ve elektrik fiyat artışını yok sayan kaba bir tahmindir; literatürdeki karşılaştırmalı çalışmalarda farklı varsayım setleriyle **aynı sistem için 16–22 yıl arasında değişen sonuçlar** üretebildiği gösterilmiştir — bu yüzden tek başına **yeterli değildir**, aşağıdaki §4.2 kümülatif model ile birlikte sunulmalıdır.

### 4.2 Degradasyon + elektrik fiyat artışı dahil kümülatif geri ödeme (önerilen ana yöntem)

```
E_t = E_1 × [1 − (D/100)(t−1)]                    (§2.6'dan devam)
C_t = C_1 × (1 + R/100)^(t−1) × E_t                (t. yılda GES ile offset edilen elektriğin,
                                                      elektrik zam oranı R ile güncellenmiş nominal değeri)
V_t = C_t / (1 + I/100)^(t−1)                      (enflasyon I ile bugünkü paraya indirgenmiş değeri)

Geri Ödeme Süresi = Σ(t=1..n) V_t ≥ P olacak en küçük n
```

- `C_1`: 1. yıl birim elektrik fiyatı (₺/kWh)
- `R`: yıllık elektrik fiyat artış oranı (%/yıl) — enflasyondan bağımsız, geçmiş EPDK zam sıklığı/oranıyla kalibre edilmeli
- `I`: yıllık enflasyon oranı (%/yıl) — nakit akışını bugünkü satın alma gücüne indirger
- `P`: toplam ilk yatırım (₺)

Bu yaklaşım, tek bir "ortalama %" varsayımı yerine yıl-yıl değişen üretim (degradasyon) ve fiyat (zam) dinamiğini birlikte modelleyerek literatürdeki en gerçekçi manuel yöntemdir.

### 4.3 Net Bugünkü Değer (NPV)

```
NPV = −C0 + Σ(t=1..n) CF_t / (1+k)^t
```

- `C0`: ilk yatırım (₺, negatif nakit akışı)
- `CF_t`: t. yılın net nakit akışı = Fayda_yıl(t) − İşletme/Bakım_gideri(t) − (varsa) invertör değişim gideri(t)
- `k`: iskonto oranı (%/yıl) — konut ölçeğinde basitçe "alternatif getiri oranı" (örn. mevduat/tahvil faizi) olarak alınabilir; ticari ölçekte §4.6'daki WACC ile hesaplanabilir
- `n`: analiz ufku (tipik 20–25 yıl)

**Uygulama:** Yıl 0'dan n'e kadar bir nakit akışı tablosu (yıl, nakit akışı, iskonto faktörü `1/(1+k)^t`, iskontolanmış nakit akışı) oluşturulup toplanır. `NPV > 0` ⇒ yatırım ekonomik olarak karlı.

### 4.4 İç Verim Oranı (IRR)

```
0 = −C0 + Σ(t=1..n) CF_t / (1+r)^t     →  r için çöz (IRR)
```

Kapalı form çözümü yoktur; kodda **Newton-Raphson veya ikili arama (bisection)** ile ya da hazır kütüphane fonksiyonu (`numpy_financial.irr`, Excel `IRR()` eşdeğeri) ile bulunur. `IRR > k` (iskonto oranı/alternatif getiri) ⇒ yatırım cazip.

### 4.5 LCOE — Enerjinin Seviyelendirilmiş Maliyeti

```
LCOE = [ C0 + Σ(t=1..n) OM_t/(1+d)^t ] / [ Σ(t=1..n) E_t/(1+d)^t ]     [₺/kWh]
```

- `OM_t`: t. yıl işletme-bakım + invertör değişim gideri
- `E_t`: t. yıl üretim (§2.6'daki degradasyonlu seri)
- `d`: iskonto oranı

LCOE, "GES'ten gelen 1 kWh'in gerçek maliyeti" olarak hesaplanır ve doğrudan `Fiyat_alım` (şebeke elektrik fiyatı) ile karşılaştırılır: **LCOE < mevcut elektrik fiyatı** ise yatırım fiyat avantajlıdır — bu, mülk sahibine "GES'ten gelen elektrik şebekeden kaç kat/₺ daha ucuz" şeklinde sunulabilecek çok anlaşılır bir çıktıdır.

### 4.6 (Opsiyonel/ileri düzey) İskonto oranının WACC ile belirlenmesi

Büyük ticari/kurumsal çatı GES yatırımlarında (bireysel konut ölçeğinde genelde gerekmez), iskonto oranı `k` sabit bir varsayım yerine şirketin sermaye maliyetinden türetilebilir:

```
WACC = [k_e × E + k_d × D × (1 − t)] / (E + D)
k_e (CAPM) = R_f + β × (R_m − R_f)
```

- `E`, `D`: özkaynak ve borç tutarları; `k_e`, `k_d`: özkaynak/borç maliyeti; `t`: vergi oranı
- `R_f`: risksiz getiri (örn. devlet tahvili), `β`: sektör betası, `R_m − R_f`: piyasa risk primi

Bu katman, projede kurumsal/büyük ölçekli bir GES modülü açılırsa devreye alınabilecek bir uzantı olarak not edilmiştir; konut/küçük ticari çatı hesaplarında `k` için sabit bir makul aralık (örn. %20–35 nominal, Türkiye'nin yüksek enflasyon/faiz ortamına göre güncellenmeli) kullanmak yeterlidir.

---

## 5. Sistem Maliyeti (girdi parametresi)

Türkiye'de 2026 itibarıyla çatı tipi konut GES kurulum maliyeti kaynaklar arası **geniş bir aralıkta** raporlanıyor (ekipman sınıfı, marka, KDV dahil/hariç oluşuna göre):

| Ölçek | Yaklaşık aralık (2026) |
|---|---|
| Konut, 3–10 kWp, anahtar teslim | ~12.000–25.000 ₺/kWp (veya ~$1.000–2.000/kWp) |
| Ticari/sanayi, büyük ölçek | ~$400–500/kWp'ye kadar iner (ölçek ekonomisi) |
| Batarya (varsa, opsiyonel) | ~$250–300/kWh depolama kapasitesi |

> ⚠️ Bu aralık yalnızca **ilk parametre tahmini** içindir; piyasa fiyatları döviz kuruna ve tedarikçiye göre hızla değiştiğinden, gerçek hesaplamada mutlaka **güncel teklif/parametre girişi** ile ezilmelidir (kod tarafında sabit değer olarak gömülmemeli, kullanıcı girdisi veya güncellenebilir fiyat tablosu olmalı).

Maliyet kalemleri: panel + invertör + montaj iskeleti + kablolama/elektrik malzemesi (~%5–8) + işçilik + proje/başvuru/keşif giderleri + (varsa) batarya. İşletme dönemi giderleri: yıllık bakım (~sistem maliyetinin %0.5–1'i), invertör değişimi (10–15 yılda bir, invertör maliyetinin güncel fiyatla).

---

## 6. Varsayılan Parametre Değerleri — Kaynaklı Özet Tablo

| Parametre | Önerilen varsayılan | Kaynak/gerekçe |
|---|---|---|
| Performans Oranı (PR) | 0.80–0.85 | NREL/FEMP 75 sistem analizi (ortalama ER ~%79, "gerçekçi" PR ~%85); Almanya 100 sistem medyan %84 |
| Yıllık degradasyon (D) | İlk yıl −%2, sonra −%0.5/yıl | Kurtz et al. 2016 (%0.5–1/yıl); İspanya vaka çalışması (%0.5/yıl); üretici 25 yıl ≥%80 garantisi |
| Sistem ömrü (n) | 25 yıl | Panel performans garantisi standardı; İspanya/Polonya vaka çalışmaları |
| İnvertör ömrü | 10–15 yıl | Sektör pratiği; ayrı gider kalemi olarak modellenmeli |
| Sıcaklık katsayısı (K_P) | −%0.35 ile −%0.45/°C | Panel datasheet'i esas; kristalin silikon tipik aralık |
| Sıcaklık referansı (T_STC) | 25°C | STC standardı |
| Öz tüketim oranı (profil yoksa kaba varsayım) | %20–30 (konut, gündüz düşük tüketim) | Polonya tek aile evi vaka çalışması ("tipik %10–20", muhafazakâr %20 alınmış) — **gerçek yük profiliyle değiştirilmeli** |
| Mesken mahsuplaşma dönemi | Aylık | EPDK 2026 mevzuatı |
| Mesken-dışı mahsuplaşma dönemi | Saatlik (1 Mayıs 2026'dan itibaren) | 2 Nisan 2026 yönetmelik değişikliği + 14531 sayılı Kurul Kararı |
| SKTT yıllık eşik (mesken) | 4.000 kWh/yıl | EPDK 2026 kararı |
| Lisans muafiyeti üst sınırı (mesken) | 25 kW | Lisanssız Elektrik Üretimi Yönetmeliği |
| Fazla enerji alım garanti süresi (mesken) | 10 yıl | EPDK mevzuatı |

---

## 7. Duyarlılık Analizi — Hangi Parametre Sonucu En Çok Etkiler?

Sendy (2024) tez çalışmasındaki yöntem karşılaştırmasından çıkarılan sıralama, model tasarımı için önceliklendirme sağlar:

| Parametre | Etki yönü | Göreli önem |
|---|---|---|
| Degradasyon dahil edilmesi/edilmemesi | Geri ödeme süresini uzatır (üretimi azalttığı için) | **Yüksek** — dahil edilmezse sonuç sistematik iyimser |
| Elektrik fiyatı zam oranı (R) | Geri ödeme süresini kısaltır (nominal tasarruf büyür) | **Yüksek** — Türkiye'nin yüksek enflasyon ortamında kritik |
| Sıcaklık + ışınım modelinin detay seviyesi | Üretim tahminini ±%25'e varan farkla değiştirebilir | **Orta-Yüksek** — PVGIS kullanımı bu riski büyük ölçüde azaltır |
| Eğim/azimut/gölgeleme doğruluğu | Üretim tahminini doğrudan etkiler | **Yüksek** — segmentasyon+PostGIS'in en kritik girdisi burada devreye giriyor |
| Bakım/işletme gideri varsayımı | Geri ödeme süresini uzatır | Düşük-Orta |
| İskonto oranı (k) | NPV/IRR büyüklüğünü değiştirir, işaretini nadiren | Orta (özellikle Türkiye'deki yüksek faiz ortamında NPV'yi önemli ölçüde küçültebilir) |

**Sonuç:** Modelin en fazla özen gösterilmesi gereken iki noktası (a) **ışınım/gölgeleme girdisinin doğruluğu** (PVGIS + doğru eğim/azimut) ve (b) **elektrik fiyatı artış oranı varsayımı**dır — ikisi de tek başına sonucu yıllar mertebesinde değiştirebiliyor.

---

## 8. Uçtan Uca Örnek Hesaplama (temsilî sayılarla)

> Aşağıdaki sayılar yalnızca **yöntemi göstermek** içindir; `H_POA` gerçek uygulamada PVGIS API'sinden konuma özel çekilmelidir.

**Girdiler:**
- Kullanılabilir çatı alanı: 40 m², eğimli çatı (f_paketleme = 0.85)
- Panel: 550 Wp, 2.3 m² → n_panel = floor(40×0.85/2.3) = 14 panel → **P_kWp = 7.7 kWp**
- PVGIS'ten (temsilî) yıllık spesifik verim: Y_spec = 1.550 kWh/kWp/yıl, PR dahil
- Yıllık tüketim: 4.200 kWh (mesken, aylık mahsuplaşma)
- Fiyat_alım = 3.0 ₺/kWh (kademeli tarifenin ağırlıklı ortalaması), Fiyat_satış = 2.0 ₺/kWh
- Sistem maliyeti: 7.7 kWp × 18.000 ₺/kWp ≈ **138.600 ₺**
- R (elektrik zammı) = %25/yıl (nominal), I (enflasyon) = %25/yıl, D = %0.5/yıl

**Hesap:**
```
E_yıl(1) = 7.7 × 1.550 = 11.935 kWh/yıl   →  günlük ort. ≈ 32.7 kWh/gün
Öz tüketim varsayımı %65 (4.200 kWh'lik ihtiyacın tamamı + fazlası üretiliyor)
  → Tasarruf_yıl1 = 4.200 × 3.0 = 12.600 ₺
  → Fazla = 11.935 − 4.200 = 7.735 kWh  → Gelir_yıl1 = 7.735 × 2.0 = 15.470 ₺
  → Toplam Fayda_yıl1 = 28.070 ₺

Basit Geri Ödeme ≈ 138.600 / 28.070 ≈ 4.9 yıl  (kaba, degradasyon/zam hariç)
```

Kümülatif model (§4.2) ile V_t serisi toplanarak gerçek geri ödeme yılı bulunur; R=I varsayıldığında (yaklaşık) nominal ve reel etkiler birbirini büyük ölçüde götürür, bu yüzden basit hesaba yakın bir sonuç çıkması beklenir — R ile I birbirinden ayrıştıkça (örn. elektrik zammı enflasyonun üzerinde seyrederse) kümülatif geri ödeme **kısalır**.

`Öz yeterlilik (SS) = min(11.935, 4.200)/4.200 = %100` (üretim ihtiyacın tamamını karşılıyor, fazlası şebekeye satılıyor) — mülk sahibine "elektrik ihtiyacınızın tamamı + fazlası" şeklinde raporlanabilir.

---

## 9. Mülk Sahibinin Soracağı Sorular → Hangi Hesap?

| Soru | Bölüm |
|---|---|
| "Çatıma kaç kW'lık sistem sığar?" | §1.1 |
| "Günde/ayda/yılda kaç kWh üretir?" | §2.7 (mevsimsel aralıkla birlikte) |
| "Elektrik ihtiyacımın yüzde kaçını karşılar?" | §3.2 (Öz Yeterlilik — SS) |
| "Elektrik faturam ne kadar azalır?" | §3.3 (Tasarruf_ay) |
| "Fazla ürettiğim enerjiyi satabilir miyim, ne kadar kazanırım?" | §3.1, §3.3 (Gelir_ay), §3.1 mevzuat notu |
| "Kaç yılda kendini öder (amorti)?" | §4.1 (kaba) + §4.2 (gerçekçi, önerilen) |
| "25 yıl boyunca net kârım ne olur?" | §4.3 (NPV) |
| "Bu yatırımın getiri oranı nedir, bankaya koysam mı GES mi kursam?" | §4.4 (IRR), §4.6 (karşılaştırma iskonto oranıyla) |
| "GES'ten gelen elektrik gerçekte kaça mal oluyor, şebekeden ucuz mu?" | §4.5 (LCOE vs. Fiyat_alım) |
| "Tahminler ne kadar güvenilir, neye göre değişir?" | §7 (duyarlılık analizi) |
| "Sistem yasal sınırları aşıyor mu, satış/mahsuplaşma kuralları nasıl işler?" | §3.1 |

---

## 10. Implementasyon Notları

- **PVGIS API çağrısı:** `PVcalc` endpoint'i; girdi: enlem/boylam (PostGIS'ten), `peakpower=P_kWp`, `loss` (PR'ye karşılık gelen toplam kayıp, örn. 14), `angle` (çatı eğimi), `aspect` (azimut, güney=0 referanslı), `outputformat=json`. Çıktıdan `E_y` (yıllık), `E_m` (aylık dizi), `H(i)_y`/`H(i)_m` doğrudan alınır — §2'deki formüller esasen bu API çağrısının **doğrulaması ve dokümantasyonudur**, günlük işte API çıktısı esas alınmalı.
- **Nakit akışı motoru:** Yıl 0'dan n'e (25) kadar bir dizi/tablo halinde `E_t`, `Tüketim_t` (sabit veya büyüme oranıyla), `Fayda_t`, `Gider_t`, `CF_t`, iskonto faktörü kolonlarını üreten tek bir fonksiyon → NPV, IRR, LCOE, kümülatif geri ödeme hepsi bu tek tablodan türetilir (kod tekrarını önler).
- **IRR çözümü:** `numpy_financial.irr` (Python) veya elle bisection (r ∈ [-0.99, 1.0] aralığında NPV(r)=0 kökü).
- **Parametre kaynağı ayrımı:** (a) fiziksel/istatistiksel varsayılanlar (§6 — nadiren değişir, koda sabit yakın gömülebilir ama override edilebilir olmalı), (b) mevzuat/tarife değerleri (§3.1, §5 — sık değişir, **config/DB'den okunmalı**, hardcode edilmemeli) olarak ayrı tutulmalı.
- **Birim tutarlılığı:** Tüm enerji hesapları kWh, tüm güç hesapları kWp, tüm para hesapları ₺ (veya seçilebilir para birimi) olarak sabitlenmeli; PVGIS'in bazı çıktıları Wh/W olabilir, dönüşüm katmanında tek noktadan yönetilmeli.

---

## 11. Kaynakça

1. **Kańdzioł, P.** — *Profitability analysis for installations using solar energy in a single-family house* (Polonya/Finlandiya vaka çalışması: PV üretim formülü, SPBT, NPV, öz tüketim/mahsuplaşma modeli).
2. **Sendy, D.** — *Evaluating Payback Period Calculation Methods* (araştırma tezi: manuel geri ödeme formülleri, degradasyon/enflasyon dahil kümülatif model, HOMER/SAM/RETScreen karşılaştırması, eğim-deklinasyon formülleri, duyarlılık analizi).
3. **[İspanya vaka çalışması]** — *Analyzing Profitability and Discount Rates for Solar PV Plants* (Sustainability, 2020) (NPV/IRR/WACC/CAPM metodolojisi, 25 yıllık ömür ve %0.5/yıl degradasyon varsayımı, PVGIS kullanımı).
4. **NREL/FEMP** — *Understanding Solar Photovoltaic System Performance: An Assessment of 75 Federal Photovoltaic Systems* (Availability/PR/Energy Ratio tanımları ve gerçek dünya istatistikleri, kayıp bileşenleri tablosu).
5. **Pure Energy Centre / e-harbours** — *Examples On How To Calculate Your Photovoltaic Financial Return* (öz tüketim oranı – geri ödeme süresi ilişkisinin pratik örneklendirmesi).
6. **PVGIS (Joint Research Centre, Avrupa Komisyonu)** — resmi hesaplama metodolojisi dokümantasyonu (`joint-research-centre.ec.europa.eu`, `pvgis.com`): `E = A×r×H×PR` ve spesifik verim (`Y_spec = PR × H_POA/G_STC`) formülleri.
7. **EPDK** — Lisanssız Elektrik Üretim Yönetmeliği, mahsuplaşma usul ve esasları, 2 Nisan 2026 ve 30 Nisan 2026 (Karar No. 14531) tarihli düzenlemeler, Son Kaynak Tedarik Tarifesi (SKTT) 2026 güncellemesi — (`epdk.gov.tr`, ilgili Resmî Gazete yayınları).
8. **NREL** — LCOE hesaplama metodolojisi (`LCOE = Yaşam döngüsü maliyeti / Yaşam döngüsü üretimi`, iskonto edilmiş).

---

*Not: Bu belge bir mühendislik/finans danışmanlığı değil, projede kodlanacak hesap mantığının teknik özetidir. Nihai yatırım kararları için güncel EPDK tarifeleri, yerel dağıtım şirketi başvuru koşulları ve sertifikalı bir GES firmasından alınacak keşif/teklif esas alınmalıdır.*
