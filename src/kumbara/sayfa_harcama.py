"""Sayfa: Harcamalarım — kart ekstreleri + dönem içi işlemler + banka hesabı, kalıcı olarak.

Her kartın hesap kesim günü sorulur; dönemler ve taksitlerin hangi aya düştüğü buna göre ayrılır.
Gelir = maaş + başkalarından gelen transferler; çıkış = harcamalar + para çekme. İşlemler yalnızca
bu bilgisayardaki veritabanında (~/.kumbara) saklanır.
"""

from __future__ import annotations

import tempfile
from datetime import date
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from .depo import veri_dizini, yerel_depo
from .dil import ay_adi
from .donem import kart_durumu
from .ekstre import EkstreHatasi, oku
from .gelir import SabitGelir, tanimli_gelir
from .harcama import aylik_akis, gunluk, hazirla, kategori_dagilimi
from .kategori import (
    DIGER_GELIR,
    DIGER_GIDER,
    GELEN_TRANSFER,
    PARA_CEKME,
    Kategorilendirici,
    hesap_akislari,
    kural_ekle,
)
from .ortak import PALET, Baglam, baglam

YENI, BANKA, OTOMATIK = "__yeni__", "__banka__", "__otomatik__"
KURAL_DOSYASI = "kategoriler.yaml"


def kategorilendirici() -> Kategorilendirici:
    return Kategorilendirici.varsayilan(veri_dizini() / KURAL_DOSYASI)


def kategori_listesi(kat: Kategorilendirici, ek: set[str] = frozenset()) -> list[str]:
    tum = [k.kategori for k in kat.kurallar] + [DIGER_GIDER, DIGER_GELIR, GELEN_TRANSFER,
                                                PARA_CEKME, *sorted(ek)]
    return list(dict.fromkeys(x for x in tum if x))


def yeniden_kategorile(depo) -> None:
    """Elle değiştirilmemiş işlemleri güncel kurallarla yeniden kategorile."""
    df = depo.islemler()
    if len(df):
        depo.kategorileri_guncelle(hesap_akislari(kategorilendirici().uygula(df, uzerine_yaz=True)))


def dosya_yukle(depo, ad: str, icerik: bytes, hesap: str, banka: bool, donem_ici: bool | None,
                sifre: str | None) -> tuple[dict, date | None]:
    """Dosyayı okur, kategoriler, kaydeder. (rapor, PDF'te bulunan kesim tarihi)"""
    from .pdf_ekstre import hesap_kesim_tarihi
    kesim = None
    with tempfile.TemporaryDirectory() as d:  # dosya yalnızca okunurken geçici klasörde durur
        yol = Path(d) / ad
        yol.write_bytes(icerik)
        df = oku(yol, hesap=hesap, tur="hesap" if banka else "kart", sifre=sifre,
                 donem_ici=None if banka else donem_ici)
        if not banka and yol.suffix.lower() == ".pdf" and not depo.kartlar().get(hesap):
            kesim = hesap_kesim_tarihi(yol, sifre)
    df = kategorilendirici().uygula(df)
    if banka:
        df = hesap_akislari(df)
    depo.islem_ekle(df)
    if kesim:
        depo.kart_kaydet(hesap, kesim.day)
    return dict(depo.son_rapor), kesim


def _mesaj(tur: str, metin: str) -> None:
    st.session_state.setdefault("h_mesajlar", []).append((tur, metin))


def kartlar_bolumu(b: Baglam, depo, kartlar: dict) -> None:
    st.subheader(b.t("h_kartlar"))
    st.caption(b.t("h_kartlar_aciklama"))
    tablo = pd.DataFrame([{"kart": k, "kesim": v} for k, v in kartlar.items()],
                         columns=["kart", "kesim"]).astype({"kesim": "Int64"})
    duzen = st.data_editor(tablo, num_rows="dynamic", hide_index=True, width="stretch",
                           key="h_kart_tablo", column_config={
                               "kart": st.column_config.TextColumn(b.t("h_kart"), required=True),
                               "kesim": st.column_config.NumberColumn(
                                   b.t("c_kesim"), min_value=1, max_value=31, step=1, format="%d")})
    if st.button(b.t("h_kart_kaydet")):
        yeni = {}
        for r in duzen.to_dict("records"):
            ad = str(r.get("kart") or "").strip()
            if ad:
                k = r.get("kesim")
                yeni[ad] = None if k is None or pd.isna(k) else int(k)
        for ad in set(kartlar) - set(yeni):
            depo.kart_sil(ad)
        for ad, k in yeni.items():
            depo.kart_kaydet(ad, k)
        st.rerun()
    eksik = [k for k, v in kartlar.items() if not v]
    if eksik:
        st.warning(b.t("h_kesim_eksik", x=", ".join(eksik)))


def yukleme_bolumu(b: Baglam, depo, kartlar: dict) -> None:
    from .gorsel import GORSEL_UZANTILARI
    st.subheader(b.t("h_yukle"))
    c1, c2, c3 = st.columns([2, 2, 1])
    hedef = c1.selectbox(b.t("h_hesap_sec"), [*kartlar, YENI, BANKA], format_func=lambda x: (
        b.t("h_yeni_kart") if x == YENI else b.t("h_banka_hesabi") if x == BANKA else x))
    hesap, yeni_kesim = hedef, None
    if hedef == YENI:
        hesap = c2.text_input(b.t("h_yeni_kart_adi")).strip()
        yeni_kesim = c3.number_input(b.t("c_kesim"), 1, 31, value=None, step=1)
    elif hedef == BANKA:
        hesap = b.t("h_banka_ad")
    sayac = st.session_state.setdefault("h_yukle_sayac", 0)
    dosyalar = st.file_uploader(b.t("h_dosyalar"), accept_multiple_files=True,
                                key=f"h_yukleyici_{sayac}",
                                type=["pdf", "jpg", "jpeg", "png", "webp", "heic", "csv", "xlsx",
                                      "xls"])
    donem_ici = None
    if hedef == BANKA:
        st.caption(b.t("h_hesap_notu"))
    else:
        gorsel = bool(dosyalar) and all(Path(f.name).suffix.lower() in GORSEL_UZANTILARI
                                        for f in dosyalar)
        donem_ici = st.radio(b.t("h_dosya_turu"), [False, True], index=1 if gorsel else 0,
                             horizontal=True, key=f"h_tur_{sayac}",
                             format_func=lambda x: b.t("h_donem_ici" if x else "h_ekstre"))
    sifre = st.text_input(b.t("sifre"), type="password", key="h_sifre")
    if dosyalar and st.button(b.t("h_kaydet_yukle"), type="primary"):
        if not hesap:
            st.error(b.t("h_yeni_kart_adi"))
            return
        if hedef == YENI:
            depo.kart_kaydet(hesap, yeni_kesim)
        for f in dosyalar:
            try:
                rapor, kesim = dosya_yukle(depo, f.name, f.getvalue(), hesap, hedef == BANKA,
                                           donem_ici, sifre or None)
            except EkstreHatasi as e:
                _mesaj("hata", b.t("hata", ad=f.name, e=e))
                continue
            metin = b.t("h_rapor", dosya=f.name, n=rapor.get("eklenen", 0))
            if rapor.get("kesinlesen"):
                metin += b.t("h_rapor_kesin", n=rapor["kesinlesen"])
            if rapor.get("zaten_ekstrede"):
                metin += b.t("h_rapor_zaten", n=rapor["zaten_ekstrede"])
            _mesaj("tamam", metin)
            if kesim:
                _mesaj("bilgi", b.t("h_kesim_bulundu", t=kesim.strftime("%d.%m.%Y"), kart=hesap,
                                    g=kesim.day))
        st.session_state["h_yukle_sayac"] = sayac + 1
        st.rerun()


def elle_bolumu(b: Baglam, depo, kartlar: dict, kat: Kategorilendirici) -> None:
    st.subheader(b.t("h_elle"))
    with st.form("h_elle_form", clear_on_submit=True):
        tur = st.radio(b.t("h_elle_tur"), ["kart", "gelen", "cekme", "maas"], horizontal=True,
                       format_func=lambda x: b.t(f"h_t_{x}"))
        c1, c2, c3 = st.columns([1, 1, 2])
        tarih = c1.date_input(b.t("h_tarih"), value=date.today(), format="DD.MM.YYYY")
        tutar = c2.number_input(b.t("h_tutar", s=b.ulke.sembol), min_value=0.0, step=10.0)
        aciklama = c3.text_input(b.t("h_aciklama_alan"))
        c4, c5 = st.columns(2)
        kart = c4.selectbox(b.t("h_kart"), list(kartlar) or ["-"])
        kategori = c5.selectbox(b.t("h_kategori"), [OTOMATIK, *kategori_listesi(kat)],
                                format_func=lambda x: b.t("h_otomatik") if x == OTOMATIK
                                else b.kategori(x))
        st.caption(b.t("h_elle_notu"))
        if st.form_submit_button(b.t("h_ekle"), type="primary"):
            if tutar <= 0:
                st.error(b.t("h_tutar_gir"))
                return
            banka = b.t("h_banka_ad")
            if tur == "kart":
                if not kartlar:
                    st.error(b.t("h_kart_yok"))
                    return
                secilen = kategori != OTOMATIK
                k = kategori if secilen else kat.bul(aciklama, -tutar)
                depo.islem_elle(tarih, aciklama or b.t("h_t_kart"), -tutar, kart, "kart", k,
                                donem_ici=True, elle=secilen)
            elif tur == "gelen":
                depo.islem_elle(tarih, aciklama or b.t("h_t_gelen"), tutar, banka, "hesap",
                                GELEN_TRANSFER)
            elif tur == "cekme":
                depo.islem_elle(tarih, aciklama or b.t("h_t_cekme"), -tutar, banka, "hesap",
                                PARA_CEKME)
            else:
                depo.islem_elle(tarih, aciklama or b.t("h_t_maas"), tutar, banka, "hesap", "Maaş")
            _mesaj("tamam", b.t("h_eklendi", x=f"{b.t(f'h_t_{tur}')} · {b.P(tutar)}"))
            st.rerun()


def maas_bolumu(b: Baglam, depo) -> None:
    gelirler = depo.gelirler()
    with st.expander(b.t("h_maas")):
        st.caption(b.t("h_maas_aciklama"))
        maas = [g for g in gelirler if g.ad == "Maaş"]
        if maas:
            simdi = tanimli_gelir(maas, pd.Period(date.today(), "M"))
            st.markdown(b.t("h_maas_simdi", x=b.P(simdi)))
            st.caption(" · ".join(
                b.t("h_maas_tarihce", ay=ay_adi(b.dil, g.baslangic.year, g.baslangic.month),
                    x=b.P(g.tutar)) if g.baslangic else b.t("h_maas_hep", x=b.P(g.tutar))
                for g in maas))
        else:
            st.caption(b.t("h_maas_yok"))
        with st.form("h_maas_form"):
            c1, c2 = st.columns(2)
            tutar = c1.number_input(b.t("h_maas_tutar", s=b.ulke.sembol), min_value=0.0,
                                    value=float(maas[-1].tutar) if maas else 0.0, step=1000.0)
            bas = c2.date_input(b.t("h_maas_bas"), value=date.today().replace(day=1),
                                format="DD.MM.YYYY")
            if st.form_submit_button(b.t("h_maas_kaydet")) and tutar > 0:
                # ilk tanım geçmiş aylar için de geçerli olsun; sonrakiler zam olarak o aydan başlar
                depo.gelir_kaydet(SabitGelir("Maaş", tutar, bas.replace(day=1) if maas else None))
                st.rerun()


def durum_bolumu(b: Baglam, h: pd.DataFrame, kartlar: dict) -> None:
    st.subheader(b.t("h_durum"))
    kesimli = {k: v for k, v in kartlar.items() if v}
    if not kesimli:
        st.caption(b.t("h_durum_bos"))
        return
    kart_h = h[(h["kaynak_turu"] == "kart") & (h["tur"] == "harcama")] if len(h) else h
    kolonlar = st.columns(min(3, len(kesimli)))
    for i, (kart, k) in enumerate(kesimli.items()):
        d = kart_durumu(kart_h, kart, k) if len(kart_h) else kart_durumu(
            pd.DataFrame(columns=["etkin_tarih", "hesap", "harcama"]), kart, k)

        def gg(t):
            return t.strftime("%d.%m")
        with kolonlar[i % len(kolonlar)]:
            st.markdown(f"**{kart}**")
            st.metric(b.t("h_bu_donem", a=gg(d.bu_donem[0]), b=gg(d.bu_donem[1])),
                      b.P(d.bu_donem_harcama), help=b.t("h_kesime", n=d.kesime_kalan_gun))
            st.caption(b.t("h_son_ekstre", a=gg(d.son_donem[0]), b=gg(d.son_donem[1])) + ": "
                       + b.P(d.son_donem_harcama) + " · " + b.t("h_kesime", n=d.kesime_kalan_gun))


def _cubuk(etiketler, degerler, renk, yukseklik=None) -> go.Figure:
    fig = go.Figure(go.Bar(x=list(degerler), y=list(etiketler), orientation="h", marker_color=renk,
                           hovertemplate="%{x:,.0f}<extra></extra>"))
    fig.update_layout(height=yukseklik or 60 + 30 * len(degerler), margin=dict(l=8, r=8, t=8, b=8),
                      barcornerradius=4, yaxis=dict(autorange="reversed"))
    return fig


def ozet_bolumu(b: Baglam, depo, h: pd.DataFrame, kat: Kategorilendirici) -> None:
    st.subheader(b.t("h_ozet"))
    akis = aylik_akis(h, depo.gelirler())
    aylar = list(akis["ay"])[::-1]
    bu_ay = pd.Period(date.today(), "M")
    ay = st.selectbox(b.t("h_ay"), aylar, index=aylar.index(bu_ay) if bu_ay in aylar else 0,
                      format_func=lambda p: ay_adi(b.dil, p.year, p.month))
    s = akis.set_index("ay").loc[ay]
    m = st.columns(5)
    m[0].metric(b.t("m_maas"), b.P(s.maas))
    m[1].metric(b.t("m_gelen"), b.P(s.gelen))
    m[2].metric(b.t("m_harcama"), b.P(s.harcama))
    m[3].metric(b.t("m_cekme"), b.P(s.cekme))
    m[4].metric(b.t("m_net"), b.P(s.net))
    if s.maas_kaynagi == "tanımlı":
        st.caption(b.t("h_maas_tanimli"))
    st.caption(b.t("h_taksit_notu"))

    sol, sag = st.columns(2)
    with sol:
        st.markdown(f"**{b.t('h_dagilim')}**")
        dag = kategori_dagilimi(h, ay) if len(h) else pd.Series(dtype=float)
        if len(dag):
            st.plotly_chart(_cubuk([b.kategori(k) for k in dag.index], dag.values, PALET[0]),
                            width="stretch")
        else:
            st.caption(b.t("h_ay_bos"))
    with sag:
        st.markdown(f"**{b.t('h_gunluk')}**")
        gun = gunluk(h, ay) if len(h) else None
        if gun is not None and gun.values.sum():
            fig = go.Figure([
                go.Bar(x=gun.index, y=gun["harcama"], name=b.t("s_harcama"), marker_color=PALET[0],
                       hovertemplate="%{x}: %{y:,.0f}<extra></extra>"),
                go.Bar(x=gun.index, y=gun["cekme"], name=b.t("s_cekme"), marker_color=PALET[1],
                       hovertemplate="%{x}: %{y:,.0f}<extra></extra>")])
            fig.update_layout(barmode="stack", height=320, margin=dict(l=8, r=8, t=8, b=8),
                              legend=dict(orientation="h", y=-0.15), xaxis=dict(dtick=2))
            st.plotly_chart(fig, width="stretch")
        else:
            st.caption(b.t("h_ay_bos"))

    son = akis.tail(12)
    if len(son) > 1:
        st.markdown(f"**{b.t('h_trend')}**")
        x = [ay_adi(b.dil, p.year, p.month) for p in son["ay"]]
        fig = go.Figure([
            go.Bar(x=x, y=son["gelir"], name=b.t("s_gelir"), marker_color=PALET[2],
                   hovertemplate="%{y:,.0f}<extra></extra>"),
            go.Bar(x=x, y=son["harcama"] + son["cekme"], name=b.t("s_cikis"),
                   marker_color=PALET[1], hovertemplate="%{y:,.0f}<extra></extra>")])
        fig.update_layout(barmode="group", height=300, margin=dict(l=8, r=8, t=8, b=8),
                          legend=dict(orientation="h", y=-0.2), barcornerradius=3)
        st.plotly_chart(fig, width="stretch")
    islemler_bolumu(b, depo, h, ay, kat)


def islemler_bolumu(b: Baglam, depo, h: pd.DataFrame, ay: pd.Period,
                    kat: Kategorilendirici) -> None:
    from .metin import isyeri_anahtari
    st.subheader(b.t("h_islemler"))
    g = h[h["ay"] == ay].sort_values("etkin_tarih", ascending=False) if len(h) else h
    if g.empty:
        st.caption(b.t("h_ay_bos"))
        return
    tablo = pd.DataFrame({
        "islem_id": g["islem_id"], "tarih": g["tarih"], "etkin": g["etkin_tarih"],
        "hesap": g["hesap"], "aciklama": g["aciklama"], "tutar": g["tutar"],
        "kategori": g["kategori"], "donem_ici": g["donem_ici"], "sil": False})
    farkli = (tablo["tarih"] != tablo["etkin"]).any()
    duzen = st.data_editor(
        tablo, hide_index=True, width="stretch", key=f"h_islem_{ay}",
        disabled=["tarih", "etkin", "hesap", "aciklama", "tutar", "donem_ici"],
        column_config={
            "islem_id": None, "etkin": st.column_config.DateColumn(b.t("c_etkin"),
                                                                   format="DD.MM.YYYY")
            if farkli else None,
            "tarih": st.column_config.DateColumn(b.t("c_tarih_islem"), format="DD.MM.YYYY"),
            "hesap": b.t("c_hesap"), "aciklama": b.t("c_aciklama"),
            "tutar": st.column_config.NumberColumn(b.t("h_tutar", s=b.ulke.sembol),
                                                   format="%.2f"),
            "kategori": st.column_config.SelectboxColumn(
                b.t("h_kategori").split(" (")[0], options=kategori_listesi(kat, set(g["kategori"])),
                format_func=b.kategori),
            "donem_ici": st.column_config.CheckboxColumn(b.t("c_donem_ici")),
            "sil": st.column_config.CheckboxColumn(b.t("c_sil"))})
    ogren = st.checkbox(b.t("h_ogren"), value=True)
    if st.button(b.t("h_degisiklik_kaydet")):
        eski = tablo.set_index("islem_id")
        kural = False
        for r in duzen.itertuples():
            if r.sil:
                depo.islem_sil(r.islem_id)
                continue
            if r.kategori and r.kategori != eski.at[r.islem_id, "kategori"]:
                depo.kategori_ata(r.islem_id, r.kategori)
                kaynak = h.loc[h["islem_id"] == r.islem_id].iloc[0]
                if ogren and kaynak["kaynak"] != "elle":
                    kural_ekle(veri_dizini() / KURAL_DOSYASI, r.kategori,
                               isyeri_anahtari(str(r.aciklama)),
                               "gelir" if r.tutar > 0 else "gider")
                    kural = True
        if kural:
            yeniden_kategorile(depo)
        st.rerun()


def goster() -> None:
    b = baglam()
    depo = yerel_depo()
    st.title(b.t("sayfa_harcama"))
    st.caption(b.t("h_aciklama"))
    for tur, metin in st.session_state.pop("h_mesajlar", []):
        {"hata": st.error, "bilgi": st.info}.get(tur, st.success)(metin)
    kat = kategorilendirici()
    kartlar = depo.kartlar()
    kartlar_bolumu(b, depo, kartlar)
    yukleme_bolumu(b, depo, kartlar)
    elle_bolumu(b, depo, kartlar, kat)
    maas_bolumu(b, depo)
    islemler = depo.islemler()
    if islemler.empty and not depo.gelirler():
        st.info(b.t("h_bos"))
        return
    h = hazirla(islemler, kartlar)
    durum_bolumu(b, h, kartlar)
    ozet_bolumu(b, depo, h, kat)
