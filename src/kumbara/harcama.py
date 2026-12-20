"""Harcamalarım: kart + banka hesabı işlemlerinden aylık nakit akışı ve harcama dağılımı.

Ay ve gün kırılımı işlemin tarihine göre yapılır (taksitler ekstreye girdikleri aya, bkz. donem.py).
Gelir = maaş (hesap hareketlerinde varsa o, yoksa tanımlı maaş) + başkalarından gelen transferler
(+ faiz vb.). Çıkış = harcamalar (kart ve hesap) + para çekme. Kart ödemeleri ve kendi hesaplar
arası aktarımlar (Transfer) ile BES katkısı sayılmaz.
"""

from __future__ import annotations

import re
from datetime import date

import pandas as pd

from .donem import etkin_tarihler
from .gelir import SabitGelir, tanimli_gelir
from .kategori import GELEN_TRANSFER, NOTR_KATEGORILER, PARA_CEKME
from .metin import isyeri_anahtari, sade

_IADE_SOZCUK = re.compile(r"\b(IADE|IPTAL|REFUND|CHARGEBACK)\b")

TURLER = ("harcama", "cekme", "maas", "gelen", "diger_gelir", "notr")


def hazirla(islemler: pd.DataFrame, kesim_gunleri: dict[str, int | None]) -> pd.DataFrame:
    """İşlemlere etkin_tarih, ay, tur ve harcama (artı = para çıkışı) sütunlarını ekler."""
    df = islemler.copy()
    if df.empty:
        for k in ("etkin_tarih", "ay", "tur", "harcama", "dagilim_kategori"):
            df[k] = pd.Series(dtype=object)
        return df
    df["kategori"] = df["kategori"].fillna("Diğer")
    df["etkin_tarih"] = etkin_tarihler(df, {k: v for k, v in kesim_gunleri.items() if v})
    df["ay"] = pd.PeriodIndex(pd.to_datetime(df["etkin_tarih"]), freq="M")

    def tur(r) -> str:
        if r.kategori in NOTR_KATEGORILER:
            return "notr"
        if r.kategori == PARA_CEKME:
            return "cekme"
        if r.tutar > 0:
            if r.kategori == "Maaş":
                return "maas"
            if r.kategori == GELEN_TRANSFER:
                return "gelen"
            if r.kategori == "İade":
                return "harcama"  # iade harcamayı azaltır
            return "diger_gelir"
        return "harcama"
    df["tur"] = [tur(r) for r in df.itertuples()]
    df["harcama"] = (-df["tutar"]).where(df["tur"].isin(["harcama", "cekme"]), 0.0).round(2)
    df["dagilim_kategori"] = _iade_kategorileri(df)
    return df


def _iade_kategorileri(df: pd.DataFrame) -> pd.Series:
    """Dağılımda iade, aynı işyerinden yapılan harcamanın kategorisinden düşülür (ör. MIGROS iadesi
    Market'ten); eşleşen harcama yoksa 'İade' olarak kalır."""
    kategori = df["kategori"].copy()
    iade = df.index[(df["tutar"] > 0) & (df["kategori"] == "İade")]
    if not len(iade):
        return kategori
    gider = df[(df["tutar"] < 0) & (df["tur"] == "harcama")]
    anahtar = gider["aciklama"].map(lambda a: isyeri_anahtari(str(a)))
    for i in iade:
        k = isyeri_anahtari(_IADE_SOZCUK.sub(" ", sade(str(df.at[i, "aciklama"]))))
        aday = gider[(anahtar == k) & (gider["hesap"] == df.at[i, "hesap"])]
        if len(aday):
            kategori.at[i] = aday.sort_values("tarih")["kategori"].iat[-1]
    return kategori


def aylik_akis(h: pd.DataFrame, gelirler: list[SabitGelir], bugun: date | None = None,
               aylar: list[pd.Period] | None = None) -> pd.DataFrame:
    """Ay ay: maaş, gelen transfer, diğer gelir, harcama, para çekme, net.

    Hesap hareketlerinde maaş yoksa tanımlı maaş (zamlarıyla) yazılır; gelecek aylar boş kalır.
    """
    bu_ay = pd.Period(bugun or date.today(), "M")
    if aylar is None:
        aylar = sorted(set(h["ay"].dropna()) | {bu_ay}) if len(h) else [bu_ay]
    satirlar = []
    for ay in aylar:
        g = h[h["ay"] == ay] if len(h) else h

        def topla(t, sutun="tutar", g=g):
            return round(float(g.loc[g["tur"] == t, sutun].sum()), 2) if len(g) else 0.0
        maas = topla("maas")
        kaynak = "hesap"
        if not maas and gelirler and ay <= bu_ay:
            maas, kaynak = tanimli_gelir(gelirler, ay), "tanımlı"
        satir = {"ay": ay, "maas": maas, "maas_kaynagi": kaynak if maas else "",
                 "gelen": topla("gelen"), "diger_gelir": topla("diger_gelir"),
                 "harcama": topla("harcama", "harcama"), "cekme": topla("cekme", "harcama")}
        satir["gelir"] = round(satir["maas"] + satir["gelen"] + satir["diger_gelir"], 2)
        satir["net"] = round(satir["gelir"] - satir["harcama"] - satir["cekme"], 2)
        satirlar.append(satir)
    return pd.DataFrame(satirlar)


def kategori_dagilimi(h: pd.DataFrame, ay: pd.Period) -> pd.Series:
    """Ayın harcamaları kategoriye göre (para çekme dahil), büyükten küçüğe."""
    g = h[(h["ay"] == ay) & h["tur"].isin(["harcama", "cekme"])]
    return g.groupby("dagilim_kategori")["harcama"].sum().round(2).loc[lambda s: s.abs() >= 0.005] \
        .sort_values(ascending=False)


def gunluk(h: pd.DataFrame, ay: pd.Period) -> pd.DataFrame:
    """Ayın her günü: harcama ve para çekme (gün kırılımı)."""
    gunler = pd.period_range(ay.start_time, ay.end_time, freq="D")
    g = h[(h["ay"] == ay) & h["tur"].isin(["harcama", "cekme"])]
    tablo = g.pivot_table(index=pd.to_datetime(g["etkin_tarih"]).dt.day, columns="tur",
                          values="harcama", aggfunc="sum") if len(g) else pd.DataFrame()
    tablo = tablo.reindex(range(1, len(gunler) + 1)).fillna(0.0)
    for k in ("harcama", "cekme"):
        if k not in tablo.columns:
            tablo[k] = 0.0
    tablo.index.name = "gun"
    return tablo[["harcama", "cekme"]].round(2)
