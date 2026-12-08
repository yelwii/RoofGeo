/* ============================================================
   GES Çatı Güneş Potansiyeli — PARAMETRE TABLOSU
   Fiyat/tarife değişince yalnızca bu dosyadaki sayıları güncelle.
   Kodun içinde hardcode değer yok; her şey buradan okunur.
   (Bu dosya <script src> ile yüklenir; yerelde de çalışır.)
   ============================================================ */
window.GES_CONFIG = {
  surum: "1.0",
  guncelleme: "2026-08-21",

  // --- Dolar kuru (USD/TRY) ---
  // Canlı çekilir; çekilemezse 'varsayilan' kullanılır.
  kur: {
    varsayilan: 48.0,
    // NOT: bu deger artik sadece dokumantasyon icin -- gercek istek TARAYICIDAN
    // DEGIL, backend/app/kur.py uzerinden (CORS'suz, onbellekli) yapiliyor, bkz.
    // gunes_harita.html'deki kur-canli IIFE + backend/parametreler.json > kur.kaynak_api
    // (asil kullanilan deger ORADA). frankfurter.app 2026-09'da frankfurter.dev'e
    // tasindi (301 redirect) -- burada guncel adres tutuluyor ki karisiklik olmasin.
    kaynak_api: "https://api.frankfurter.dev/v1/latest?from=USD&to=TRY", // ECB verisi, ücretsiz, anahtarsız
    // TCMB EVDS anahtar ister ve tarayıcıdan CORS'a takılır -> sunucu tarafı aşaması için saklı.
  },

  // --- Kurulum maliyeti kademeleri (ölçek ekonomisi) ---
  // Her kWp için:  toplam_TL = donanim_usd * kur + yerel_tl
  //   donanim_usd = panel + inverter (ithal, dolara bağlı)
  //   yerel_tl    = montaj + işçilik + proje + bağlantı (yerel, TL)
  maliyet_kademeleri: [
    { max_kwp: 10,    donanim_usd: 330, yerel_tl: 12300 },  // ~28.000 TL/kWp @48
    { max_kwp: 50,    donanim_usd: 290, yerel_tl: 10100 },  // ~24.000
    { max_kwp: 250,   donanim_usd: 255, yerel_tl:  8800 },  // ~21.000
    { max_kwp: 1e9,   donanim_usd: 230, yerel_tl:  7900 }   // ~19.000
  ],
  bakim_orani_yillik: 0.01,   // yıllık O&M, capex'in oranı

  // --- Bina tipleri ---
  // tarife: kaçınılan elektrik birim fiyatı (öz tüketim değeri)
  // eszamanlilik: üretim-tüketim zaman örtüşmesi. Mesken aylık mahsuplaşma -> 1.0
  //   (ay içinde netleşir). Ticari/sanayi 2026 saatlik mahsuplaşma -> <1 (gündüz örtüşmesi).
  // tuketim_kwh_m2: yıllık tüketim yoğunluğu (öz yeterlilik/karşılama için)
  bina_tipleri: {
    konut:  { ad: "Konut",  tarife_tl_kwh: 2.90, eszamanlilik: 1.00, tuketim_kwh_m2: 50  },
    ticari: { ad: "Ticari", tarife_tl_kwh: 5.10, eszamanlilik: 0.75, tuketim_kwh_m2: 120 },
    sanayi: { ad: "Sanayi", tarife_tl_kwh: 4.48, eszamanlilik: 0.85, tuketim_kwh_m2: 180 }
  },
  varsayilan_bina_tipi: "konut",

  sebekeye_satis_tl_kwh: 2.00,   // fazla üretimin şebekeye satış fiyatı

  // --- Finansal model (25 yıllık, reel/bugünkü para terimleriyle) ---
  finansal: {
    omur_yil: 25,                 // proje ömrü (panel garanti standardı)
    degradasyon_ilk_yil: 0.02,    // ilk yıl kaybı (LID dahil) -> %2
    degradasyon_yillik: 0.005,    // sonraki yıllar -> %0.5/yıl (doğrusal)
    iskonto_orani_reel: 0.08,     // reel iskonto oranı (enflasyon üstü alternatif getiri)
    elektrik_artis_reel: 0.02,    // elektriğin enflasyon üstü reel yıllık artışı
    om_orani_yillik: 0.01,        // yıllık bakım/işletme = capex'in %1'i
    invertor_degisim_yil: 12,     // invertör bu yılda değişir
    invertor_maliyet_orani: 0.12, // invertör = capex'in ~%12'si
    azami_kwp_mesken: 25          // mesken lisanssız üst sınırı (kW); finansal analizde uygulanır
  },

  // --- Üretim tarafı ---
  uretim: {
    ozgul_verim_kwh_kwp: 1400,   // PVGIS özgül verim (Dragos ~1400; TR 1300-1750)
    performans_orani: 0.80,      // PR (sıcaklık/kablo/kirlilik kayıpları)
    egim_azimut_carpani: 1.00,   // DSM gelene kadar optimal varsayım
    // Aylık üretim dağılımı (yıllık üretimin % payı, Oca..Ara) — Marmara tipik.
    // Konuma özel değer PVGIS ile gelecek; bu tipik eğridir.
    aylik_dagilim: [4.0, 5.0, 7.5, 9.5, 11.0, 11.8, 12.2, 11.5, 9.5, 7.0, 4.5, 3.5]
  },

  // --- Panel/çatı ---
  panel: {
    m2_per_kwp: 6.5,             // 1 kWp ~ 6,5 m2 kullanılabilir alan
    kullanilabilir_oran: 0.70    // taban izinin çatıya yansıyan kullanılabilir oranı
  },

  emisyon_faktoru_kg_kwh: 0.442, // TR şebeke CO2 emisyon faktörü
  varsayilan_kat_sayisi: 3,      // tüketim tahmini için (DSM gelince gerçek yükseklik)

  // --- TKGM MEGSIS (ada/parsel sorgu) ---
  // Kurum kendi iç proxy'sini kullanacaksa yalnızca bu adresleri değiştirin.
  // {ilId},{ilceId},{mahalleId},{ada},{parsel},{lat},{lon} yer tutucularıdır.
  tkgm: {
    aktif: true,
    ilce_api:    "https://cbsapi.tkgm.gov.tr/megsiswebapi.v3.1/api/idariYapi/ilceListe/{ilId}",
    mahalle_api: "https://cbsapi.tkgm.gov.tr/megsiswebapi.v3.1/api/idariYapi/mahalleListe/{ilceId}",
    parsel_no_api:  "https://cbsapi.tkgm.gov.tr/megsiswebapi.v3.1/api/parsel/{mahalleId}/{ada}/{parsel}",
    parsel_koordinat_api: "https://cbsapi.tkgm.gov.tr/megsiswebapi.v3.1/api/parsel/{lat}/{lon}"
  },

  // --- Backend (hesap + TKGM proxy) adresi ---
  // Boş "" -> frontend tek başına (TKGM'ye doğrudan gider, tarayıcıda CORS'a takılır).
  // Backend çalışıyorsa buraya adresini yaz -> parsel/ilçe/mahalle sorguları backend
  // üzerinden gider (CORS derdi biter, TKGM sunucudan çekilir).
  backend: {
    // Hesap motoru artık BURADA (backend/app/hesap.py) — gunes_harita.html'in yerel JS
    // hesabı (uretimHesap/hesaplaBina/detayliHesap) yalnızca backend çalışmıyorsa/
    // erişilemiyorsa devreye giren YEDEK yoldur (bkz. backendTopluHesapla/backendDetayliHesap).
    // Backend'i başlat: cd backend && uvicorn app.main:app --reload
    // Kapatmak (tamamen yerel JS'e dönmek) için url'i "" yap.
    url: "http://localhost:8000"
  },

  // --- Altlık harita (basemap) ---
  // "url" katmanları DOĞRUDAN tarayıcıdan çekilir — kurum ağı dış tile sunucusunu
  // (ör. arcgisonline) bloklarsa harita SİYAH kalır, sadece bina maskeleri görünür.
  // "proxy" katmanları backend üzerinden gelir: backend.url dolu + backend çalışıyorsa
  // tile'ı SUNUCU çeker (kurum ağının erişebildiği resmi kaynak).
  // Gerçek tile adresi + HGM ATLAS apikey'i backend/parametreler.json > basemap içindedir.
  // HGM resmi altlık için: api.harita.gov.tr'den kurum apikey'i alınır, "hgm" upstream'i
  // ve basemap.apikey doldurulur; buradaki proxy:"hgm" seçeneği otomatik çalışır.
  basemap: {
    varsayilan: "pdok",
    katmanlar: {
      // PDOK resmî hava fotoğrafı (NL) — BAG ile PİKSEL-HİZALI, ~8cm. Maske tam oturur.
      // Sadece Hollanda'yı kapsar; TR/dünya için "uydu" (Esri) kullan.
      pdok:       { ad: "Ortofoto (PDOK · NL, hizalı)", url: "https://service.pdok.nl/hwh/luchtfotorgb/wmts/v1_0/Actueel_orthoHR/EPSG:3857/{z}/{x}/{y}.jpeg", maxNativeZoom: 21, attribution: "Ortofoto: PDOK/Beeldmateriaal NL" },
      // Esri bu bölgede z19'a kadar GERÇEK görüntü sunuyor (30 cm); z20+ boş stub tile.
      // maxNativeZoom:19 -> derin zoom'da Leaflet z19'u büyütür (net kalır, stub gelmez).
      // Başka şehir daha derin destekliyorsa tkgm_test.py çözünürlük testi söyler.
      uydu:       { ad: "Uydu (Esri · doğrudan)",  url: "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", maxNativeZoom: 19, attribution: "Uydu: Esri" },
      harita:     { ad: "Harita (OSM · doğrudan)", url: "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", subdomains: "abc", maxNativeZoom: 19, attribution: "© OpenStreetMap" },
      uydu_kurum: { ad: "Uydu (backend proxy)",    proxy: "uydu", maxNativeZoom: 19, attribution: "Uydu: Esri · backend" },
      hgm:        { ad: "HGM ATLAS (kurum · apikey gerekli)", proxy: "hgm", maxNativeZoom: 18, attribution: "HGM ATLAS" }
    }
  }
};
