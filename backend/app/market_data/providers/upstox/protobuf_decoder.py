"""Zero-dependency Protobuf wire-format decoder for Upstox Market Data Feed V3."""

from decimal import Decimal
import struct
from typing import Any

from app.market_data.providers.upstox.constants import UPSTOX_POLICY_URL
from app.market_data.providers.upstox.schemas import (
    UpstoxDepthLevel,
    UpstoxFeedMessage,
    UpstoxFeedTick,
    UpstoxOptionGreeks,
)
from app.market_data.providers.upstox.validators import normalize_upstox_timestamp

_TYPE_NAMES = {
    0: "initial_feed",
    1: "live_feed",
    2: "market_info",
}

_REQUEST_MODE_NAMES = {
    0: "ltpc",
    1: "full",
    2: "option_greeks",
    3: "full_d30",
}

_MARKET_STATUS_NAMES = {
    0: "PRE_OPEN_START",
    1: "PRE_OPEN_END",
    2: "NORMAL_OPEN",
    3: "NORMAL_CLOSE",
    4: "CLOSING_START",
    5: "CLOSING_END",
}


def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise ValueError("Truncated varint in protobuf payload.")
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, pos
        shift += 7
        if shift >= 70:
            raise ValueError("Varint overflow in protobuf payload.")


def _iter_fields(buf: bytes) -> list[tuple[int, int, Any]]:
    """Decode raw protobuf fields into (field_number, wire_type, raw_value)."""
    pos = 0
    fields: list[tuple[int, int, Any]] = []
    while pos < len(buf):
        tag, pos = _read_varint(buf, pos)
        field_num = tag >> 3
        wire_type = tag & 0x07
        if wire_type == 0:  # varint
            val, pos = _read_varint(buf, pos)
            fields.append((field_num, wire_type, val))
        elif wire_type == 1:  # 64-bit double / fixed64
            if pos + 8 > len(buf):
                raise ValueError("Truncated 64-bit field in protobuf payload.")
            fields.append((field_num, wire_type, buf[pos : pos + 8]))
            pos += 8
        elif wire_type == 2:  # length-delimited
            length, pos = _read_varint(buf, pos)
            if pos + length > len(buf):
                raise ValueError("Truncated length-delimited field in protobuf payload.")
            fields.append((field_num, wire_type, buf[pos : pos + length]))
            pos += length
        elif wire_type == 5:  # 32-bit float / fixed32
            if pos + 4 > len(buf):
                raise ValueError("Truncated 32-bit field in protobuf payload.")
            fields.append((field_num, wire_type, buf[pos : pos + 4]))
            pos += 4
        else:
            raise ValueError(f"Unsupported protobuf wire type: {wire_type}")
    return fields


def _to_double(raw: bytes) -> Decimal:
    val = struct.unpack("<d", raw)[0]
    return Decimal(str(val))


def _decode_ltpc(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for num, wt, val in _iter_fields(buf):
        if num == 1 and wt == 1:
            out["ltp"] = _to_double(val)
        elif num == 2 and wt == 0:
            out["ltt"] = val
        elif num == 3 and wt == 0:
            out["ltq"] = val
        elif num == 4 and wt == 1:
            out["cp"] = _to_double(val)
    return out


def _decode_quote(buf: bytes) -> UpstoxDepthLevel:
    bid_q = 0
    bid_p = Decimal("0")
    ask_q = 0
    ask_p = Decimal("0")
    for num, wt, val in _iter_fields(buf):
        if num == 1 and wt == 0:
            bid_q = int(val)
        elif num == 2 and wt == 1:
            bid_p = _to_double(val)
        elif num == 3 and wt == 0:
            ask_q = int(val)
        elif num == 4 and wt == 1:
            ask_p = _to_double(val)
    return UpstoxDepthLevel(
        bid_price=bid_p,
        bid_quantity=bid_q,
        ask_price=ask_p,
        ask_quantity=ask_q,
    )


def _decode_option_greeks(buf: bytes) -> UpstoxOptionGreeks:
    kwargs: dict[str, Decimal] = {}
    for num, wt, val in _iter_fields(buf):
        if wt != 1:
            continue
        if num == 1:
            kwargs["delta"] = _to_double(val)
        elif num == 2:
            kwargs["theta"] = _to_double(val)
        elif num == 3:
            kwargs["gamma"] = _to_double(val)
        elif num == 4:
            kwargs["vega"] = _to_double(val)
        elif num == 5:
            kwargs["rho"] = _to_double(val)
    return UpstoxOptionGreeks(**kwargs)


def _decode_market_level(buf: bytes) -> list[UpstoxDepthLevel]:
    levels: list[UpstoxDepthLevel] = []
    for num, wt, val in _iter_fields(buf):
        if num == 1 and wt == 2:
            levels.append(_decode_quote(val))
    return levels


def _decode_market_full_feed(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {"depth": []}
    for num, wt, val in _iter_fields(buf):
        if num == 1 and wt == 2:
            out["ltpc"] = _decode_ltpc(val)
        elif num == 2 and wt == 2:
            out["depth"] = _decode_market_level(val)
        elif num == 3 and wt == 2:
            out["option_greeks"] = _decode_option_greeks(val)
        elif num == 5 and wt == 1:
            out["atp"] = _to_double(val)
        elif num == 6 and wt == 0:
            out["vtt"] = int(val)
        elif num == 7 and wt == 1:
            out["oi"] = _to_double(val)
        elif num == 8 and wt == 1:
            out["iv"] = _to_double(val)
        elif num == 9 and wt == 1:
            out["tbq"] = _to_double(val)
        elif num == 10 and wt == 1:
            out["tsq"] = _to_double(val)
    return out


def _decode_first_level_greeks(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {"depth": []}
    for num, wt, val in _iter_fields(buf):
        if num == 1 and wt == 2:
            out["ltpc"] = _decode_ltpc(val)
        elif num == 2 and wt == 2:
            out["depth"] = [_decode_quote(val)]
        elif num == 3 and wt == 2:
            out["option_greeks"] = _decode_option_greeks(val)
        elif num == 4 and wt == 0:
            out["vtt"] = int(val)
        elif num == 5 and wt == 1:
            out["oi"] = _to_double(val)
        elif num == 6 and wt == 1:
            out["iv"] = _to_double(val)
    return out


def _decode_feed_entry(buf: bytes, current_ts_utc: Any, current_ts_ist: str) -> UpstoxFeedTick:
    ltpc: dict[str, Any] = {}
    depth: list[UpstoxDepthLevel] = []
    greeks: UpstoxOptionGreeks | None = None
    extra: dict[str, Any] = {}
    request_mode = "unknown"

    for num, wt, val in _iter_fields(buf):
        if num == 1 and wt == 2:
            ltpc = _decode_ltpc(val)
        elif num == 2 and wt == 2:
            # FullFeed: 1=MarketFullFeed, 2=IndexFullFeed
            for fnum, fwt, fval in _iter_fields(val):
                if fnum == 1 and fwt == 2:
                    full = _decode_market_full_feed(fval)
                    ltpc = full.get("ltpc", {})
                    depth = full.get("depth", [])
                    greeks = full.get("option_greeks")
                    extra = full
                elif fnum == 2 and fwt == 2:
                    for inum, iwt, ival in _iter_fields(fval):
                        if inum == 1 and iwt == 2:
                            ltpc = _decode_ltpc(ival)
        elif num == 3 and wt == 2:
            flg = _decode_first_level_greeks(val)
            ltpc = flg.get("ltpc", {})
            depth = flg.get("depth", [])
            greeks = flg.get("option_greeks")
            extra = flg
        elif num == 4 and wt == 0:
            request_mode = _REQUEST_MODE_NAMES.get(int(val), "unknown")

    if request_mode == "unknown":
        if len(depth) > 5:
            request_mode = "full_d30"
        elif depth:
            request_mode = "full"
        elif greeks is not None:
            request_mode = "option_greeks"
        elif ltpc:
            request_mode = "ltpc"

    ltt_utc = None
    if "ltt" in ltpc and ltpc["ltt"]:
        ltt_utc, _ = normalize_upstox_timestamp(int(ltpc["ltt"]))

    return UpstoxFeedTick(
        instrument_key="",
        feed_mode=request_mode,  # type: ignore[arg-type]
        ltp=ltpc.get("ltp"),
        ltt_utc=ltt_utc,
        ltq=ltpc.get("ltq"),
        close_price=ltpc.get("cp"),
        atp=extra.get("atp"),
        volume_traded_today=extra.get("vtt"),
        open_interest=extra.get("oi"),
        implied_volatility=extra.get("iv"),
        total_buy_quantity=extra.get("tbq"),
        total_sell_quantity=extra.get("tsq"),
        depth=depth,
        option_greeks=greeks,
        source_timestamp_utc=current_ts_utc,
        exchange_timestamp_ist=current_ts_ist,
        entitlement_reference=UPSTOX_POLICY_URL,
    )


def decode_feed_response(payload: bytes) -> UpstoxFeedMessage:
    """Decode a binary Upstox V3 FeedResponse protobuf payload into normalized models."""
    msg_type = "live_feed"
    current_ts_ms = 0
    raw_feeds: list[tuple[str, bytes]] = []
    market_status: dict[str, str] = {}

    for num, wt, val in _iter_fields(payload):
        if num == 1 and wt == 0:
            msg_type = _TYPE_NAMES.get(int(val), "live_feed")
        elif num == 2 and wt == 2:
            key = ""
            feed_bytes = b""
            for mnum, mwt, mval in _iter_fields(val):
                if mnum == 1 and mwt == 2:
                    key = mval.decode("utf-8")
                elif mnum == 2 and mwt == 2:
                    feed_bytes = mval
            if key:
                raw_feeds.append((key, feed_bytes))
        elif num == 3 and wt == 0:
            current_ts_ms = int(val)
        elif num == 4 and wt == 2:
            for minfo_num, minfo_wt, minfo_val in _iter_fields(val):
                if minfo_num == 1 and minfo_wt == 2:
                    seg = ""
                    st_val = 0
                    for snum, swt, sval in _iter_fields(minfo_val):
                        if snum == 1 and swt == 2:
                            seg = sval.decode("utf-8")
                        elif snum == 2 and swt == 0:
                            st_val = int(sval)
                    if seg:
                        market_status[seg] = _MARKET_STATUS_NAMES.get(st_val, str(st_val))

    if current_ts_ms > 0:
        ts_utc, ts_ist = normalize_upstox_timestamp(current_ts_ms)
    else:
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        ts_utc, ts_ist = normalize_upstox_timestamp(int(now.timestamp() * 1000))

    ticks = []
    for key, feed_bytes in raw_feeds:
        tick = _decode_feed_entry(feed_bytes, ts_utc, ts_ist)
        ticks.append(tick.model_copy(update={"instrument_key": key}))

    return UpstoxFeedMessage(
        message_type=msg_type,
        current_ts_utc=ts_utc,
        ticks=ticks,
        market_status=market_status,
    )


# --- Minimal Protobuf wire helpers for testing & synthetic fixtures ---


def _encode_varint(value: int) -> bytes:
    out = bytearray()
    v = value
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _field_varint(num: int, val: int) -> bytes:
    return _encode_varint((num << 3) | 0) + _encode_varint(val)


def _field_double(num: int, val: float) -> bytes:
    return _encode_varint((num << 3) | 1) + struct.pack("<d", val)


def _field_bytes(num: int, data: bytes) -> bytes:
    return _encode_varint((num << 3) | 2) + _encode_varint(len(data)) + data


def encode_test_feed_response(
    *,
    instrument_key: str,
    ltp: float,
    ltt_ms: int,
    ltq: int,
    cp: float,
    current_ts_ms: int,
    depth_levels: list[tuple[int, float, int, float]] | None = None,
    request_mode: int = 1,
) -> bytes:
    """Encode a synthetic V3 FeedResponse protobuf payload for unit tests."""
    ltpc_bytes = (
        _field_double(1, ltp)
        + _field_varint(2, ltt_ms)
        + _field_varint(3, ltq)
        + _field_double(4, cp)
    )
    if depth_levels:
        quotes = b"".join(
            _field_bytes(
                1,
                _field_varint(1, bq)
                + _field_double(2, bp)
                + _field_varint(3, aq)
                + _field_double(4, ap),
            )
            for bq, bp, aq, ap in depth_levels
        )
        mff = _field_bytes(1, ltpc_bytes) + _field_bytes(2, quotes)
        full_feed = _field_bytes(1, mff)
        feed_msg = _field_bytes(2, full_feed) + _field_varint(4, request_mode)
    else:
        feed_msg = _field_bytes(1, ltpc_bytes) + _field_varint(4, 0)

    map_entry = _field_bytes(1, instrument_key.encode("utf-8")) + _field_bytes(2, feed_msg)
    return _field_varint(1, 1) + _field_bytes(2, map_entry) + _field_varint(3, current_ts_ms)
