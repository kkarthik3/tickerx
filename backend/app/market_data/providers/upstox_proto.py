"""Minimal protobuf decoder for Upstox Market Data Feed V3 (``MarketDataFeedV3.proto``).

tredye-noti decoded the feed with protobufjs. Rather than add the ``protobuf`` package (and its
native extension, which Windows Smart App Control may block) this module decodes the wire format
directly against the subset of the schema the platform uses. Unknown fields are skipped, so new
fields Upstox adds do not break decoding. ``encode`` exists for tests.
"""
from __future__ import annotations

import struct
from typing import Any

# message → {field_number: (name, kind, sub_message_or_None, repeated)}
# kinds: double, int64, string, enum, bool, msg, map_str_msg, map_str_enum
SCHEMA: dict[str, dict[int, tuple[str, str, str | None, bool]]] = {
    "FeedResponse": {1: ("type", "enum", None, False), 2: ("feeds", "map_str_msg", "Feed", False),
                     3: ("currentTs", "int64", None, False), 4: ("marketInfo", "msg", "MarketInfo", False)},
    "Feed": {1: ("ltpc", "msg", "LTPC", False), 2: ("fullFeed", "msg", "FullFeed", False),
             3: ("firstLevelWithGreeks", "msg", "FirstLevelWithGreeks", False),
             4: ("requestMode", "enum", None, False)},
    "FullFeed": {1: ("marketFF", "msg", "MarketFullFeed", False), 2: ("indexFF", "msg", "IndexFullFeed", False)},
    "MarketFullFeed": {1: ("ltpc", "msg", "LTPC", False), 2: ("marketLevel", "msg", "MarketLevel", False),
                       3: ("optionGreeks", "msg", "OptionGreeks", False), 4: ("marketOHLC", "msg", "MarketOHLC", False),
                       5: ("atp", "double", None, False), 6: ("vtt", "int64", None, False),
                       7: ("oi", "double", None, False), 8: ("iv", "double", None, False),
                       9: ("tbq", "double", None, False), 10: ("tsq", "double", None, False)},
    "IndexFullFeed": {1: ("ltpc", "msg", "LTPC", False), 2: ("marketOHLC", "msg", "MarketOHLC", False)},
    "FirstLevelWithGreeks": {1: ("ltpc", "msg", "LTPC", False), 2: ("firstDepth", "msg", "Quote", False),
                             3: ("optionGreeks", "msg", "OptionGreeks", False), 4: ("vtt", "int64", None, False),
                             5: ("oi", "double", None, False), 6: ("iv", "double", None, False)},
    "LTPC": {1: ("ltp", "double", None, False), 2: ("ltt", "int64", None, False), 3: ("ltq", "int64", None, False),
             4: ("cp", "double", None, False)},
    "MarketLevel": {1: ("bidAskQuote", "msg", "Quote", True)},
    "Quote": {1: ("bidQ", "int64", None, False), 2: ("bidP", "double", None, False),
              3: ("askQ", "int64", None, False), 4: ("askP", "double", None, False)},
    "OptionGreeks": {1: ("delta", "double", None, False), 2: ("theta", "double", None, False),
                     3: ("gamma", "double", None, False), 4: ("vega", "double", None, False),
                     5: ("rho", "double", None, False)},
    "MarketOHLC": {1: ("ohlc", "msg", "OHLC", True)},
    "OHLC": {1: ("interval", "string", None, False), 2: ("open", "double", None, False),
             3: ("high", "double", None, False), 4: ("low", "double", None, False),
             5: ("close", "double", None, False), 6: ("vol", "int64", None, False), 7: ("ts", "int64", None, False)},
    "MarketInfo": {1: ("segmentStatus", "map_str_enum", None, False)},
}
FEED_TYPE = {0: "initial_feed", 1: "live_feed", 2: "market_info"}
MARKET_STATUS = {0: "PRE_OPEN_START", 1: "PRE_OPEN_END", 2: "NORMAL_OPEN", 3: "NORMAL_CLOSE",
                 4: "CLOSING_START", 5: "CLOSING_END"}


class DecodeError(ValueError):
    pass


def _varint(buf: bytes, i: int) -> tuple[int, int]:
    shift = result = 0
    while True:
        if i >= len(buf):
            raise DecodeError("truncated varint")
        b = buf[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, i
        shift += 7
        if shift > 70:
            raise DecodeError("varint too long")


def _signed64(v: int) -> int:
    return v - (1 << 64) if v >= 1 << 63 else v


def _fields(buf: bytes):
    i = 0
    n = len(buf)
    while i < n:
        key, i = _varint(buf, i)
        num, wt = key >> 3, key & 7
        if wt == 0:
            v, i = _varint(buf, i)
        elif wt == 1:
            if i + 8 > n:
                raise DecodeError("truncated fixed64")
            v, i = buf[i:i + 8], i + 8
        elif wt == 2:
            ln, i = _varint(buf, i)
            if i + ln > n:
                raise DecodeError("truncated bytes")
            v, i = buf[i:i + ln], i + ln
        elif wt == 5:
            if i + 4 > n:
                raise DecodeError("truncated fixed32")
            v, i = buf[i:i + 4], i + 4
        else:
            raise DecodeError(f"unsupported wire type {wt}")
        yield num, wt, v


def decode(buf: bytes, message: str = "FeedResponse") -> dict[str, Any]:
    schema = SCHEMA[message]
    out: dict[str, Any] = {}
    for num, wt, v in _fields(bytes(buf)):
        spec = schema.get(num)
        if spec is None:
            continue
        name, kind, sub, repeated = spec
        if kind == "double":
            val: Any = struct.unpack("<d", v)[0] if wt == 1 else None
        elif kind in ("int64", "enum"):
            val = _signed64(v) if wt == 0 else None
        elif kind == "bool":
            val = bool(v) if wt == 0 else None
        elif kind == "string":
            val = bytes(v).decode("utf-8", "replace") if wt == 2 else None
        elif kind == "msg":
            val = decode(v, sub) if wt == 2 else None
        elif kind in ("map_str_msg", "map_str_enum"):
            if wt != 2:
                continue
            k, mv = "", None
            for enum_num, ewt, ev in _fields(v):
                if enum_num == 1 and ewt == 2:
                    k = bytes(ev).decode("utf-8", "replace")
                elif enum_num == 2:
                    mv = decode(ev, sub) if kind == "map_str_msg" and ewt == 2 else (ev if ewt == 0 else None)
            out.setdefault(name, {})[k] = mv
            continue
        else:  # pragma: no cover
            continue
        if val is None:
            continue
        if repeated:
            out.setdefault(name, []).append(val)
        else:
            out[name] = val
    return out


# --------------------------------------------------------------------------- encoder (tests)

def _enc_varint(v: int) -> bytes:
    if v < 0:
        v += 1 << 64
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _key(num: int, wt: int) -> bytes:
    return _enc_varint(num << 3 | wt)


def _ld(num: int, payload: bytes) -> bytes:
    return _key(num, 2) + _enc_varint(len(payload)) + payload


def encode(obj: dict[str, Any], message: str = "FeedResponse") -> bytes:
    schema = {spec[0]: (num, *spec[1:]) for num, spec in SCHEMA[message].items()}
    out = bytearray()
    for name, value in obj.items():
        num, kind, sub, repeated = schema[name]
        values = value if repeated else [value]
        for val in values:
            if kind == "double":
                out += _key(num, 1) + struct.pack("<d", float(val))
            elif kind in ("int64", "enum", "bool"):
                out += _key(num, 0) + _enc_varint(int(val))
            elif kind == "string":
                out += _ld(num, str(val).encode())
            elif kind == "msg":
                out += _ld(num, encode(val, sub))
            elif kind == "map_str_msg":
                for k, mv in val.items():
                    out += _ld(num, _ld(1, k.encode()) + _ld(2, encode(mv, sub)))
            elif kind == "map_str_enum":
                for k, mv in val.items():
                    out += _ld(num, _ld(1, k.encode()) + _key(2, 0) + _enc_varint(int(mv)))
    return bytes(out)
