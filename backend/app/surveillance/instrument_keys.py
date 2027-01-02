"""Matches watchlist keys ("BINANCE:BTCUSDT") with the keys the trade pipeline uses ("BTCUSDT")."""

_GROUPS: dict[str, str] = {
    "NASDAQ": "UNITED_STATES",
    "NYSE": "UNITED_STATES",
    "AMEX": "UNITED_STATES",
    "ARCA": "UNITED_STATES",
    "BINANCE": "CRYPTO",
    "NSE": "INDIA",
    "BSE": "INDIA",
}


def split_key(key: str) -> tuple[str | None, str]:
    """Return (exchange, symbol). The exchange is None when the key is a bare symbol."""
    left, sep, right = key.strip().upper().partition(":")
    return (left.strip(), right.strip()) if sep else (None, left)


def key_matches(watch_key: str, provider_key: str, *, exchange: str | None = None, market: str | None = None) -> bool:
    """True when a pipeline result belongs to a watchlist instrument.

    US listings match across NASDAQ/NYSE because feeds identify US stocks by ticker alone. NSE and BSE
    are separate order books, so they never match each other.
    """
    if watch_key.strip().upper() == provider_key.strip().upper():
        return True
    watch_ex, watch_sym = split_key(watch_key)
    prov_ex, prov_sym = split_key(provider_key)
    if watch_sym != prov_sym:
        return False
    found_ex = prov_ex or (exchange.strip().upper() if exchange else None)
    if watch_ex is None:
        return True
    if found_ex is not None:
        if found_ex == watch_ex:
            return True
        return _GROUPS.get(found_ex) == _GROUPS.get(watch_ex) == "UNITED_STATES"
    return market is not None and _GROUPS.get(watch_ex) == market.strip().upper()
