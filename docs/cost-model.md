# Güneş Enerjisi Maliyet ve Geri Ödeme Modeli

> **Summary (the document below is in Turkish).** This is the first version (August 2026) of the cost and payback model for grid-connected rooftop PV.
> It covers tiered installation cost, electricity tariffs by building type, self-consumption versus export, and the payback formula.
> It is an early specification, and some figures have since changed in the code.
> The values the application actually uses are in `backend/parameters.json`.
### Çatı Bazlı GES Potansiyel Haritası — hesap altyapısı

**Sürüm:** v1 · **Tarih:** Ağustos 2026 · **Kapsam:** On-grid (şebeke bağlantılı) çatı GES ana model; off-grid/akü opsiyonel senaryo.
**Kur referansı:** 1 USD ≈ 48 TL (Ağu 2026).

> Bu dosya hem araştırma çıktısıdır hem de `solar_map.html` içindeki hesap motorunun
> yazılacağı spesifikasyondur. Sayılar aralık olarak verilmiş kaynaklardan orta değer seçilerek
> parametreleştirilmiştir; hepsi tek yerden (aşağıdaki tablo) değiştirilebilir.

---

## 1. Neden şu anki hesap her binada 8,9 yıl veriyor

Mevcut model: `maliyet = kWp × 25000`, `üretim = kWp × 1400 × 0,80`, `tasarruf = üretim × 2,5`.
Geri ödeme = maliyet / tasarruf = **(kWp×25000) / (kWp×2800) = 8,93** — kWp sadeleşiyor, sabit çıkıyor.

Payback'in binadan binaya değişmesi için üç terimin de kWp ile **aynı** oranda ölçeklenmemesi gerekir.
Aşağıdaki model bunu üç kaldıraçla kırar: **(a)** kademeli maliyet, **(b)** bina tipine göre öz tüketim
+ tarife, **(c)** konuma/eğime göre üretim farkı.

---

## 2. Kademeli kurulum maliyeti (anahtar teslim, KDV dahil)

Piyasa verisi (2026) sistem büyüdükçe kWp başına maliyetin düştüğünü gösteriyor:

| Sistem boyutu | Piyasa aralığı | Orta kWp maliyeti (model) |
|---|---|---|
| 5 kWp | 120–180 bin TL | **28.000 TL/kWp** |
| 10 kWp | 220–320 bin TL | 27.000 TL/kWp |
| 15–20 kWp | 350–550 bin TL | 25.500 TL/kWp |
| 50–100 kWp (büyük çatı) | — | **22.000 TL/kWp** |
| 100–1000 kWp | — | **20.000 TL/kWp** |
| >1 MWp (arazi/çatı, ölçek) | ~500–600 USD/kWp | **18.000 TL/kWp** |

**Model kademeleri (kod için):**

```
kWp ≤ 10      → 28.000 TL/kWp
10 < kWp ≤ 50 → 24.000 TL/kWp
50 < kWp ≤ 250→ 21.000 TL/kWp
kWp > 250     → 19.000 TL/kWp
```

### Maliyet bileşen dağılımı (anahtar teslim içinde)
- Paneller: **%35–40**
- İnverter: **%15–20** (hibrit/akülü daha pahalı)
- Montaj + kablolama: **%15–20** (çatı tipi ve erişim zorluğuna göre)
- Proje + sayaç + bağlantı (EDAŞ başvuru): **%10–15**

### Off-grid / yedek senaryo (opsiyonel katman)
On-grid maliyetin üstüne eklenir, **ana modele dahil değil**:
- Akü (lityum): sistemi yaklaşık **+%25–40** pahalılaştırır (10 kWp hibrit ≈ 400 bin TL vs 320 bin TL on-grid).
- Jeneratör / trafo: yalnızca gerçekten bağımsız veya OG tesis senaryolarında; genel çatı modeline girmez.

---

## 3. Elektrik tarifeleri (Ocak 2026, tüm vergiler dahil, TL/kWh)

| Abone grubu | Fiyat (TL/kWh) |
|---|---|
| Mesken — düşük kademe (≤ ~150 kWh/ay) | 2,07 |
| Mesken — yüksek kademe | 3,11 |
| Ticarethane | 4,78 – 5,54 |
| Sanayi | 4,48 |

**Model varsayılanları:** mesken 2,90 · ticari 5,10 · sanayi 4,48 TL/kWh.

Bu, payback'in en güçlü kaldıracı: **ticari bir çatı, kaçındığı her kWh için meskenin ~1,8 katı tasarruf eder.**

---

## 4. Öz tüketim vs şebekeye satış (mahsuplaşma)

En kritik ayrım: kendi tükettiğin elektrik **kaçınılan tarife** kadar değerli; şebekeye verdiğin fazla
üretim çok daha ucuza satılır.

- Öz tüketim değeri ≈ abone tarifesi (yukarıdaki tablo).
- Şebekeye satış ≈ öz tüketimin **~%50–55'i** (kaynak: 0,09 USD öz tüketim vs 0,05 USD satış).
- **Model:** şebekeye satış = 2,00 TL/kWh (sabit, YEK/piyasa yaklaşık).

**2026 kuralı — saatlik mahsuplaşma:** Üretim yalnızca *aynı saatteki* tüketimle mahsuplaşır; fazlası
düşük fiyattan satılır. Aylıktan saatliğe geçiş geliri ~%19 azaltıp geri ödemeyi ~1 yıl uzatıyor.
Bu yüzden **öz tüketim oranı** bina tipine göre modellenmeli.

### Bina tipine göre öz tüketim oranı (aküsüz, saatlik varsayım)
| Bina tipi | Gündüz kullanım profili | Öz tüketim oranı |
|---|---|---|
| Konut | Gündüz düşük doluluk | **%35** |
| Ticari | Gündüz mesai | **%70** |
| Sanayi / üretim | Sürekli/vardiya | **%85** |

Sanayi/ticari, ürettiğinin çoğunu kendi kullandığı için her kWh yüksek tarifeden değerlenir → payback kısa.
Konut, ürettiğinin çoğunu ucuza şebekeye verdiği için payback uzar.

---

## 5. Bina tipine göre yıllık tüketim (madde 5 — "ihtiyacın ne kadarını karşılar")

Tüketim, bina tipi ve alanına göre m² başına tipik katsayılarla tahmin edilir (ekstra veri istemez):

| Bina tipi | Tipik yıllık tüketim |
|---|---|
| Konut | **50 kWh/m²·yıl** |
| Ticari | **120 kWh/m²·yıl** |
| Sanayi / üretim | **180 kWh/m²·yıl** (proses yüküne göre çok değişken) |

`Karşılama oranı = yıllık_üretim / yıllık_tüketim` → "%X'ini güneşten karşılar" çıktısı buradan gelir
(%100 üstü = fazla üretim, şebekeye verilir).

> Not: `solar_map.html` şu an sadece çatı **alanını** biliyor, kat sayısını değil. Tüketim tahmini
> için taban alanı × tahmini kat (varsayılan 3) × katsayı kullanılır; DSM gelince kat/yükseklik gerçek
> veriyle değişir.

---

## 6. Üretim tarafı (konuma/eğime göre değişken)

```
yıllık_üretim (kWh) = kWp × özgül_verim(konum, eğim, azimut) × PR
```
- **özgül_verim (kWh/kWp·yıl):** PVGIS'ten. Türkiye kabaca 1.300 (kuzey/Karadeniz) – 1.750 (güney/Akdeniz).
  Dragos pilotu için ~1.400 kullanılıyor.
- **PR (performans oranı):** 0,80 (kayıplar: sıcaklık, kablo, kirlilik, inverter).
- **Eğim/azimut düzeltmesi:** DSM gelene kadar "optimal eğim" varsayılır (çarpan 1,0). DSM sonrası her
  çatı için gerçek eğim/bakı çarpanı (güneye bakan optimal ≈ 1,0; doğu/batı ≈ 0,85; kuzey ≈ 0,6) uygulanır.
  Bu, üretimi kWp başına binadan binaya farklılaştıran üçüncü kaldıraçtır.

---

## 7. Birleşik geri ödeme formülü (kod spesifikasyonu)

```
kWp            = kullanılabilir_alan_m2 / 6,5
üretim         = kWp × özgül_verim × PR
öz_tüketilen   = üretim × öz_tüketim_oranı[bina_tipi]
şebekeye       = üretim × (1 − öz_tüketim_oranı[bina_tipi])
yıllık_tasarruf= öz_tüketilen × tarife[bina_tipi] + şebekeye × 2,00
capex          = kWp × maliyet_kademesi(kWp)
yıllık_bakım   = capex × 0,01
geri_ödeme     = capex / (yıllık_tasarruf − yıllık_bakım)
karşılama_oranı= üretim / (taban_alanı × kat × tüketim_katsayısı[bina_tipi])
co2_azaltım    = üretim × 0,442 / 1000   (ton/yıl; TR şebeke emisyon faktörü ~0,442 kgCO2/kWh)
```

**Sonuç:** payback artık tek bir sabit değil — küçük konut çatısı ~9–11 yıl, orta ölçekli ticari/sanayi
çatı ~4–6 yıl bandında çıkar; bu da piyasadaki gerçek 4–9 yıl aralığıyla örtüşür.

---

## 8. Bilinmeyenler / DSM ile gelecek iyileşmeler
- Gerçek çatı **eğim/azimut** → DSM (üretim çarpanı gerçek olur).
- Gerçek **kat sayısı/yükseklik** → tüketim tahmini ve 2.5D görünüm gerçek olur.
- Çatı **engelleri** (baca, klima) → yüksek çözünürlük gelirse kullanılabilir oran ölçülür (şu an sabit 0,70).

---

## 9. Kaynaklar
- Türkiye Solar Market — Çatı GES Kurulum Maliyeti 2026: https://www.turkiyesolarmarket.com.tr/Icerik/Goster/cati-ges-kurulum-maliyeti-2026-gercekci-hesap
- My Enerji Solar — GES Kurulum Maliyeti 2026: https://www.myenerjisolar.com/ges-kurulum-maliyeti-2026-cati-ve-arazi-ges-icin-yatirim-butcesini-belirleyen-kalemler/
- Enerji Ajansı — GES Kurulum Maliyeti: https://enerjiajansi.com.tr/ges-kurulum-maliyeti-ne-kadar/
- Mars Enerji — Lisanssız GES Mahsuplaşma 2026: https://marsenerji.com/lisanssiz-ges-mahsuplasma/
- ForElektrik — 1 kWh kaç TL (2026 tarifeler): https://forelektrik.com/1-kwh-kac-tl/
- Exchange-Rates.org — USD/TRY 2026: https://www.exchange-rates.org/exchange-rate-history/usd-try-2026
