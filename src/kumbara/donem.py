"""Kredi kartı hesap dönemleri: kesim günü, dönem aralıkları ve taksitlerin hangi aya düştüğü.

Bir kartın kesim günü K ise dönem, bir önceki ayın K'sinden sonraki gün başlar ve bu ayın K'sinde
biter. Ekstre bir önceki dönemi, dönem içi işlemler ise içinde bulunulan dönemi gösterir. Ay ve gün
kırılımı işlemin kendi tarihine göre yapılır; taksitler ise ekstreye girdikleri aya yazılır.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd


def ay_ekle(t: date, n: int) -> date:
    """t'ye n ay ekler; gün o ayda yoksa ayın son gününe çeker (31 Ocak + 1 ay = 28/29 Şubat)."""
    ay0 = t.year * 12 + t.month - 1 + n
    yil, ay = divmod(ay0, 12)
    return date(yil, ay + 1, min(t.day, calendar.monthrange(yil, ay + 1)[1]))


def kesim_tarihi(yil: int, ay: int, kesim_gunu: int) -> date:
    """O ayın kesim tarihi; kesim günü ayda yoksa (ör. 31) ayın son günü."""
    return date(yil, ay, min(int(kesim_gunu), calendar.monthrange(yil, ay)[1]))


def donem_bitisi(t: date, kesim_gunu: int) -> date:
    """t tarihli işlemin gireceği ekstrenin kesim tarihi."""
    bu_ay = kesim_tarihi(t.year, t.month, kesim_gunu)
    if t <= bu_ay:
        return bu_ay
    sonraki = ay_ekle(date(t.year, t.month, 1), 1)
    return kesim_tarihi(sonraki.year, sonraki.month, kesim_gunu)


def donem(t: date, kesim_gunu: int) -> tuple[date, date]:
    """t'nin içinde olduğu hesap döneminin (başlangıç, bitiş) tarihleri."""
    bitis = donem_bitisi(t, kesim_gunu)
    onceki = ay_ekle(date(bitis.year, bitis.month, 1), -1)
    return kesim_tarihi(onceki.year, onceki.month, kesim_gunu) + timedelta(days=1), bitis


def _ay_farki(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month)


def etkin_tarihler(df: pd.DataFrame, kesim_gunleri: dict[str, int]) -> pd.Series:
    """Harcamanın ay/gün kırılımında kullanılacak tarih.

    Ekstrede taksitli bir alışverişin 3/6. taksidi ilk alışveriş tarihiyle yazılır; bu taksit
    o ekstrenin dönemine aittir. Taksit satırları, aynı dosyadaki taksitsiz işlemlerin dönemine
    kaydırılır (kesim günü biliniyorsa dönem dönem, bilinmiyorsa taksit sırası kadar ay). Diğer
    işlemler kendi tarihinde kalır.
    """
    sonuc = pd.Series(list(df["tarih"]), index=df.index, dtype=object)
    if df.empty or "taksit_no" not in df.columns:
        return sonuc
    no = pd.to_numeric(df["taksit_no"], errors="coerce").fillna(1)
    toplam = pd.to_numeric(df["taksit_toplam"], errors="coerce").fillna(1)
    taksitli = (toplam > 1) & (no > 1)
    if not taksitli.any():
        return sonuc
    for (kaynak, hesap), grup in df[taksitli].groupby(["kaynak", "hesap"], dropna=False):
        dosya = df[(df["kaynak"] == kaynak) & (df["hesap"] == hesap)]
        normal = dosya[~taksitli.loc[dosya.index]]
        ref = max(normal["tarih"]) if len(normal) else max(dosya["tarih"])
        k = kesim_gunleri.get(hesap)
        for i, r in grup.iterrows():
            if k:
                n = _ay_farki(donem_bitisi(r["tarih"], k), donem_bitisi(ref, k))
            else:
                n = int(no.loc[i]) - 1
                while n > 0 and ay_ekle(r["tarih"], n) > ref + timedelta(days=31):
                    n -= 1
            sonuc.loc[i] = ay_ekle(r["tarih"], max(0, n))
    return sonuc


@dataclass
class KartDurumu:
    kart: str
    kesim_gunu: int
    bu_donem: tuple[date, date]       # içinde bulunulan dönem (dönem içi)
    son_donem: tuple[date, date]      # son ekstrenin dönemi
    bu_donem_harcama: float           # bugüne kadar (iadeler düşülmüş)
    son_donem_harcama: float
    kesime_kalan_gun: int


def kart_durumu(harcamalar: pd.DataFrame, kart: str, kesim_gunu: int,
                bugun: date | None = None) -> KartDurumu:
    """harcamalar: etkin_tarih, hesap, harcama (artı = harcama, eksi = iade) sütunları."""
    bugun = bugun or date.today()
    bu = donem(bugun, kesim_gunu)
    son = donem(bu[0] - timedelta(days=1), kesim_gunu)
    h = harcamalar[harcamalar["hesap"] == kart]

    def toplam(aralik):
        m = (h["etkin_tarih"] >= aralik[0]) & (h["etkin_tarih"] <= aralik[1])
        return round(float(h.loc[m, "harcama"].sum()), 2)
    return KartDurumu(kart, kesim_gunu, bu, son, toplam(bu), toplam(son), (bu[1] - bugun).days)
