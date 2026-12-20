"""Kart dönemleri (kesim günü), taksitlerin ayı, gelen transfer / para çekme ve aylık akış."""

from datetime import date

import pandas as pd
import pytest

from kumbara.donem import ay_ekle, donem, donem_bitisi, etkin_tarihler, kart_durumu
from kumbara.gelir import SabitGelir
from kumbara.harcama import aylik_akis, gunluk, hazirla, kategori_dagilimi
from kumbara.kategori import GELEN_TRANSFER, PARA_CEKME, Kategorilendirici, hesap_akislari


def test_donem_ve_kesim():
    assert donem(date(2026, 12, 20), 5) == (date(2026, 12, 6), date(2027, 1, 5))
    assert donem(date(2026, 12, 5), 5) == (date(2026, 11, 6), date(2026, 12, 5))   # kesim günü dahil
    assert donem(date(2026, 2, 10), 31) == (date(2026, 2, 1), date(2026, 2, 28))    # ayda yoksa son gün
    assert donem_bitisi(date(2026, 1, 31), 30) == date(2026, 2, 28)
    assert ay_ekle(date(2026, 1, 31), 1) == date(2026, 2, 28)


def _islem(tarih, aciklama, tutar, hesap="YK Kart", kaynak="ekim.pdf", no=None, toplam=None,
           kategori=None, tur="kart", donem_ici=False):
    return {"islem_id": f"{aciklama}{tarih}{tutar}", "tarih": tarih, "aciklama": aciklama,
            "tutar": tutar, "hesap": hesap, "kaynak": kaynak, "taksit_no": no,
            "taksit_toplam": toplam, "kategori": kategori, "kaynak_turu": tur,
            "donem_ici": donem_ici, "elle": 0}


def test_taksit_ekstrenin_ayina_yazilir():
    df = pd.DataFrame([
        _islem(date(2026, 11, 20), "MIGROS", -500.0),                          # dönem: 6 Kas–5 Ara
        _islem(date(2026, 9, 18), "TEKNOSA TAKSİT 3/6", -1000.0, no=3, toplam=6),
        _islem(date(2026, 11, 25), "TEKNOSA2 TAKSİT 1/3", -300.0, no=1, toplam=3)])
    et = etkin_tarihler(df, {"YK Kart": 5})
    assert list(et) == [date(2026, 11, 20), date(2026, 11, 18), date(2026, 11, 25)]
    # kesim günü bilinmiyorsa taksit sırası kadar ay (ekstre tarihini aşmadan)
    assert etkin_tarihler(df, {})[1] == date(2026, 11, 18)


def test_hesap_hareketleri_gelen_transfer_ve_para_cekme():
    df = pd.DataFrame([
        _islem(date(2026, 12, 1), "MAAS ODEMESI", 85_000.0, hesap="YK Vadesiz", tur="hesap"),
        _islem(date(2026, 12, 3), "FAST GELEN AHMET YILMAZ", 2_500.0, hesap="YK Vadesiz", tur="hesap"),
        _islem(date(2026, 12, 4), "ATM PARA CEKME", -1_000.0, hesap="YK Vadesiz", tur="hesap"),
        _islem(date(2026, 12, 5), "EFT GIDEN AYSE DEMIR", -700.0, hesap="YK Vadesiz", tur="hesap"),
        _islem(date(2026, 12, 6), "KREDI KARTI ODEME", -30_000.0, hesap="YK Vadesiz", tur="hesap"),
        _islem(date(2026, 12, 7), "KIRA HAVALE", -20_000.0, hesap="YK Vadesiz", tur="hesap")])
    df = hesap_akislari(Kategorilendirici.varsayilan().uygula(df))
    kat = dict(zip(df["aciklama"], df["kategori"], strict=True))
    assert kat["MAAS ODEMESI"] == "Maaş" and kat["FAST GELEN AHMET YILMAZ"] == GELEN_TRANSFER
    assert kat["ATM PARA CEKME"] == PARA_CEKME and kat["EFT GIDEN AYSE DEMIR"] == PARA_CEKME
    assert kat["KREDI KARTI ODEME"] == "Transfer" and kat["KIRA HAVALE"] == "Kira"


def test_aylik_akis_ve_dagilim():
    df = pd.DataFrame([
        _islem(date(2026, 12, 2), "MIGROS", -1_000.0, kategori="Market"),
        _islem(date(2026, 12, 2), "IADE MIGROS", 200.0, kategori="İade"),
        _islem(date(2026, 12, 9), "SHELL", -1_500.0, kategori="Yakıt", donem_ici=True),
        _islem(date(2026, 12, 3), "FAST GELEN", 2_500.0, hesap="Banka", tur="hesap",
               kategori=GELEN_TRANSFER),
        _islem(date(2026, 12, 4), "ATM", -1_000.0, hesap="Banka", tur="hesap", kategori=PARA_CEKME),
        _islem(date(2026, 12, 6), "KART ODEME", -30_000.0, hesap="Banka", tur="hesap",
               kategori="Transfer"),
        _islem(date(2026, 11, 10), "MIGROS", -400.0, kategori="Market")])
    h = hazirla(df, {"YK Kart": 5})
    maas = [SabitGelir("Maaş", 60_000), SabitGelir("Maaş", 66_000, date(2026, 12, 1))]
    akis = aylik_akis(h, maas, bugun=date(2026, 12, 20)).set_index("ay")
    ara = akis.loc[pd.Period("2026-12", "M")]
    assert (ara.maas, ara.maas_kaynagi, ara.gelen) == (66_000, "tanımlı", 2_500)
    assert ara.harcama == 2_300 and ara.cekme == 1_000              # transfer sayılmadı, iade düştü
    assert ara.net == pytest.approx(66_000 + 2_500 - 2_300 - 1_000)
    assert akis.loc[pd.Period("2026-11", "M")].maas == 60_000
    dag = kategori_dagilimi(h, pd.Period("2026-12", "M"))
    assert dict(dag) == {"Yakıt": 1_500.0, PARA_CEKME: 1_000.0, "Market": 800.0}
    gun = gunluk(h, pd.Period("2026-12", "M"))
    assert len(gun) == 31 and gun.loc[2, "harcama"] == 800 and gun.loc[4, "cekme"] == 1_000
    durum = kart_durumu(h, "YK Kart", 5, bugun=date(2026, 12, 20))
    assert durum.bu_donem == (date(2026, 12, 6), date(2027, 1, 5)) and durum.bu_donem_harcama == 1_500
    assert durum.son_donem_harcama == 1_200 and durum.kesime_kalan_gun == 16


def test_depo_kart_ve_elle_islem(tmp_path):
    from kumbara.depo import Depo
    d = Depo(tmp_path / "k.db")
    d.kart_kaydet("YK Kart", 5)
    i = d.islem_elle(date(2026, 12, 9), "SHELL", -1_500, "YK Kart", "kart", "Yakıt", donem_ici=True)
    d.islem_elle(date(2026, 12, 3), "Annemden", 2_500, "Banka hesabım", "hesap", GELEN_TRANSFER)
    assert d.kartlar() == {"YK Kart": 5}
    df = d.islemler()
    assert set(df["kategori"]) == {"Yakıt", GELEN_TRANSFER} and df["elle"].eq(1).all()
    # ekstre gelince dönem içi elle girilen kayıt ekstredekiyle yer değiştirir, kategori taşınır
    ekstre = pd.DataFrame([_islem(date(2026, 12, 10), "SHELL ATASEHIR", -1_500.0, kaynak="ocak.pdf",
                                  kategori="Diğer")])
    d.islem_ekle(ekstre)
    kart = d.islemler().query("kaynak_turu == 'kart'")
    assert len(kart) == 1 and kart["kaynak"].iat[0] == "ocak.pdf" and kart["kategori"].iat[0] == "Yakıt"
    assert d.islem_sil(i) == 0 and d.kartlar() == {"YK Kart": 5}
