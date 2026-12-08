"""API istek/yanıt şemaları (pydantic)."""
from __future__ import annotations
from typing import List, Optional, Any
from pydantic import BaseModel, Field


class BinaGirdi(BaseModel):
    kwp: float = Field(..., ge=0, description="Kurulabilir güç (kWp)")
    bina_tipi: Optional[str] = Field(None, description="konut | ticari | sanayi")
    id: Optional[Any] = Field(None, description="İsteğe bağlı bina kimliği")
    cati: Optional[list] = Field(
        None,
        description="[duz_oran, [[egim,azimut,alan_m2],...]] — 3D BAG çatı düzlemleri "
                    "(bkz. build_3dbag_data.py). Verilmezse düz varsayılan verim kullanılır.",
    )
    kat: Optional[int] = Field(None, description="3D BAG kat sayısı (b3_bouwlagen); yoksa varsayılan_kat_sayisi")


class HesapIstegi(BaseModel):
    binalar: List[BinaGirdi]
    kur: Optional[float] = Field(None, description="USD/TRY override; boşsa canlı kur")
    bina_tipi_varsayilan: Optional[str] = Field(None, description="Tümü için varsayılan tip")


class AnalizIstegi(BaseModel):
    kwp: float = Field(..., ge=0)
    bina_tipi: str = Field("konut")
    kur: Optional[float] = None
    cati: Optional[list] = Field(None, description="bkz. BinaGirdi.cati")
    kat: Optional[int] = Field(None, description="bkz. BinaGirdi.kat")


class Saglik(BaseModel):
    durum: str = "calisiyor"
    surum: str
    parametre_guncelleme: str
