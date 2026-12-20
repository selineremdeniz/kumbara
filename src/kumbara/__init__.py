"""kumbara: kişisel finans asistanı."""

import importlib.util
import sys
import types

__version__ = "0.1.0"

UYARI = (
    "Bu araç yatırım danışmanlığı değildir. Üretilen dağılımlar genel varsayımlara dayanan "
    "eğitim amaçlı örneklerdir; kararlarınızı lisanslı bir yatırım danışmanıyla verin."
)


def _tradingview_screener_yer_tutucu() -> None:
    """borsapy, içe aktarılırken 'tradingview-screener' paketini ister; bu paket PyPI'den
    kaldırıldığı için kurulamıyor. kumbara onun sağladığı hisse tarayıcıyı kullanmaz: paket yoksa
    borsapy'nin açılabilmesi için boş bir yer tutucu konur (kullanılırsa anlaşılır bir hata verir)."""
    if "tradingview_screener" in sys.modules or importlib.util.find_spec("tradingview_screener"):
        return
    modul = types.ModuleType("tradingview_screener")

    def _yok(*_a, **_k):
        raise ImportError("tradingview-screener kurulu değil; borsapy hisse tarayıcısı kullanılamaz.")
    modul.Query = modul.col = _yok
    modul.__kumbara_yer_tutucu__ = True
    sys.modules["tradingview_screener"] = modul


_tradingview_screener_yer_tutucu()
