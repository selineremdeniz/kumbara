"""Yer tutucu: borsapy içe aktarılırken bu paketi ister, ama paket PyPI'den kaldırıldı.
kumbara hisse tarayıcıyı kullanmaz; derleme sırasında borsapy açılabilsin diye bu boş modül
kullanılır (bkz. src/kumbara/__init__.py)."""


def _yok(*_a, **_k):
    raise ImportError("tradingview-screener kurulu değil; borsapy hisse tarayıcısı kullanılamaz.")


Query = col = _yok
