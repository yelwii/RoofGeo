// solar_map.html'in JS hesap motorunun BİREBİR AYNI kodu (kopya-yapıştır, satırlar
// solar_map.html'den alındı) — Python portunun (backend/app/hesap.py) sonuçlarıyla
// karşılaştırmak için. Bu dosya kalıcı değil, sadece parite testi.
const fs = require('fs');
const yol = (p) => require('path').join(__dirname, p);
global.window = {};
eval(fs.readFileSync(yol('../frontend/parameters.js'), 'utf8'));
eval(fs.readFileSync(yol('../frontend/pvgis_table.js'), 'utf8'));
const CFG = window.GES_CONFIG;

function tabloOku(T,tilt,az){var ts=T.tilt_step||10,zs=T.az_step||30;
  var t=Math.max(0,Math.min(T.tilt_max||60,Math.round(tilt/ts)*ts));
  var z=((Math.round(az/zs)*zs)%360+360)%360;
  var v=T.grid[t+'_'+z]; if(v==null)v=T.grid[t+'_0']; return v!=null?v:(T.opt||0);}
function netVerim(){var U=CFG.uretim;return (U._net_override!=null)?U._net_override:(U.ozgul_verim_kwh_kwp*U.performans_orani);}
function netVerimBina(cati){var N=netVerim();var T=window.GES_PVGIS_TABLO;
  if(!T||!cati)return N;
  var flat=cati[0],sl=cati[1]||[],Yopt=T.opt||N,sa=0,acc=0;
  for(var i=0;i<sl.length;i++){sa+=sl[i][2];acc+=sl[i][2]*tabloOku(T,sl[i][0],sl[i][1]);}
  var Ysl=sa>0?acc/sa:Yopt;
  return flat*Yopt+(1-flat)*Ysl;}
function uretimHesap(kwp,cati){return kwp*netVerimBina(cati)*(CFG.uretim.egim_azimut_carpani||1);}
function maliyetKwp(kwp,KUR){for(const k of CFG.maliyet_kademeleri){if(kwp<=k.max_kwp)return k.donanim_usd*KUR+k.yerel_tl;}const s=CFG.maliyet_kademeleri,l=s[s.length-1];return l.donanim_usd*KUR+l.yerel_tl;}
function esz(T){return T.eszamanlilik!=null?T.eszamanlilik:1;}
function tuketimHesap(kwp,T,kat){const P=CFG.panel;const alan=kwp*P.m2_per_kwp,taban=alan/P.kullanilabilir_oran;return taban*(kat||CFG.varsayilan_kat_sayisi)*T.tuketim_kwh_m2;}

function hesaplaBina(kwp,tip,cati,kat,KUR){
  const T=CFG.bina_tipleri[tip];
  const uretim=uretimHesap(kwp,cati);
  const tuketim=tuketimHesap(kwp,T,kat);
  const oz=Math.min(uretim,tuketim*esz(T)), fazla=Math.max(0,uretim-oz);
  const tasarruf=oz*T.tarife_tl_kwh+fazla*CFG.sebekeye_satis_tl_kwh;
  const capex=kwp*maliyetKwp(kwp,KUR), bakim=capex*(CFG.finansal.om_orani_yillik||0.01);
  const pay=(tasarruf>bakim)?capex/(tasarruf-bakim):99;
  return {kwh:uretim, tl:tasarruf, co2:uretim*CFG.emisyon_faktoru_kg_kwh/1000, capex, pay, tuketim};
}

function irrBul(cfs){const f=r=>cfs.reduce((s,cf,t)=>s+cf/Math.pow(1+r,t),0);let lo=-0.9,hi=2.0,flo=f(lo),fhi=f(hi);if(flo*fhi>0)return null;for(let i=0;i<100;i++){const m=(lo+hi)/2,fm=f(m);if(Math.abs(fm)<1)return m;if(flo*fm<0){hi=m;}else{lo=m;flo=fm;}}return (lo+hi)/2;}

function detayliHesap(kwp,tip,cati,kat,KUR){
  const TK=tip; const T=CFG.bina_tipleri[TK]; const FIN=CFG.finansal;
  const lisansUyari=(TK==='konut'&&FIN.azami_kwp_mesken&&kwp>FIN.azami_kwp_mesken)?FIN.azami_kwp_mesken:null;
  const uretim1=uretimHesap(kwp,cati), tuketim=tuketimHesap(kwp,T,kat);
  const capex=kwp*maliyetKwp(kwp,KUR), d=FIN.iskonto_orani_reel, g=FIN.elektrik_artis_reel, N=FIN.omur_yil;
  const cfs=[-capex]; let npv=-capex, disc_cum=-capex, geri=null, basit=null, lcoeN=capex, lcoeD=0;
  for(let t=1;t<=N;t++){
    const degr = t===1 ? (1-FIN.degradasyon_ilk_yil) : (1-FIN.degradasyon_ilk_yil - FIN.degradasyon_yillik*(t-1));
    const uret=uretim1*Math.max(0,degr);
    const oz=Math.min(uret,tuketim*esz(T)), fazla=Math.max(0,uret-oz);
    const fayda=(oz*T.tarife_tl_kwh+fazla*CFG.sebekeye_satis_tl_kwh)*Math.pow(1+g,t-1);
    let gider=capex*FIN.om_orani_yillik; if(t===FIN.invertor_degisim_yil)gider+=capex*FIN.invertor_maliyet_orani;
    const cf=fayda-gider; cfs.push(cf);
    const disc=cf/Math.pow(1+d,t); npv+=disc;
    if(t===1)basit=(fayda-gider)>0?capex/(fayda-gider):99;
    if(geri===null){disc_cum+=disc; if(disc_cum>=0)geri=t;}
    lcoeN+=gider/Math.pow(1+d,t); lcoeD+=uret/Math.pow(1+d,t);
  }
  return {kwp,lisansUyari,uretim1,tuketim,capex,npv,irr:irrBul(cfs),lcoe:lcoeD>0?lcoeN/lcoeD:null,basit,geri:geri||('>'+N)};
}

// --- test verisi: gercek cati ornekleri (bag3d_data.json'dan) + birkac kwp/tip kombinasyonu ---
const bag3d = JSON.parse(fs.readFileSync(yol('bag3d_data.json'), 'utf8'));
const KUR = 48.0;
const testler = [];
let n=0;
for (const [id, v] of Object.entries(bag3d)) {
  if (!v.cati) continue;
  testler.push({id, kwp: 8.5, tip:'konut', cati:v.cati, kat:v.kat});
  n++;
  if (n>=8) break;
}
// cati=null (fallback) durumu da test et. Uretimde pvgis.aktif=true oldugu icin
// backend her zaman tablo "opt"'unu kullanir (bkz. hesap.py:_uretim) — JS tarafinda
// bu, updateOzgul()'un basarili canlı PVGIS cagrisiyla ayni degere (_net_override)
// yakinsayan "kararli durum". Adil kiyas icin burada da simule ediyoruz.
CFG.uretim._net_override = window.GES_PVGIS_TABLO.opt;
testler.push({id:'FALLBACK_TEST', kwp: 12.3, tip:'ticari', cati:null, kat:3});
// lisans siniri uyarisi (>25 kW konut) yalnizca uyari, hesaba katilmamali
testler.push({id:'LISANS_SINIRI_TEST', kwp: 30.0, tip:'konut', cati:null, kat:2});

const out = testler.map(t => ({id:t.id, kwp:t.kwp, tip:t.tip, cati:t.cati, kat:t.kat,
  ...hesaplaBina(t.kwp,t.tip,t.cati,t.kat,KUR),
  detay: detayliHesap(t.kwp,t.tip,t.cati,t.kat,KUR)}));
process.stdout.write(JSON.stringify(out));
