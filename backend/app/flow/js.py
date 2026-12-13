"""JavaScript number semantics for the tredye-noti port, so the Python engine gives the same answers as
the original Node code (checked by the parity tests).

- ``jround`` is ``Math.round`` (half up, toward +infinity), not Python's banker's rounding.
- ``fixed`` is ``Number(x.toFixed(d))``: the exact binary value rounded half away from zero.
- ``jnum`` is ``Number(v)`` (``None`` -> 0, missing / text that is not a number -> NaN).
- ``is_num`` is tredye's ``isNum`` (a finite number), ``truthy`` is JavaScript truthiness and ``or_``
  is ``a || b``.
"""
from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

NAN = float("nan")
UNDEF = object()  # a JavaScript ``undefined`` where it matters (missing key vs null)


def is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def jnum(v: Any) -> float:
    if v is None:
        return 0.0
    if v is UNDEF:
        return NAN
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return 0.0
        try:
            return float(s)
        except ValueError:
            return NAN
    return NAN


def finite(v: Any) -> bool:
    """``Number.isFinite(Number(v))``."""
    return math.isfinite(jnum(v))


def truthy(v: Any) -> bool:
    if v is None or v is UNDEF or v is False:
        return False
    if isinstance(v, (int, float)):
        return v != 0 and not math.isnan(v)
    if isinstance(v, str):
        return v != ""
    return True


def or_(a: Any, b: Any) -> Any:
    return a if truthy(a) else b


def nz(v: Any, d: Any = 0) -> Any:
    """``v ?? d``."""
    return d if v is None or v is UNDEF else v


def jround(x: float) -> float:
    if not math.isfinite(x):
        return x
    return float(math.floor(x + 0.5))


def fixed(x: Any, d: int = 2) -> float:
    """``Number(Number(x).toFixed(d))``."""
    x = jnum(x) if not isinstance(x, float) else x
    if not math.isfinite(x):
        return x
    if abs(x) >= 1e21:
        return x
    q = Decimal(x).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP)
    return float(q)


def jmax(*a: float) -> float:
    if any(isinstance(x, float) and math.isnan(x) for x in a):
        return NAN
    return max(a) if a else -math.inf


def jmin(*a: float) -> float:
    if any(isinstance(x, float) and math.isnan(x) for x in a):
        return NAN
    return min(a) if a else math.inf


def cmp_num(x: float) -> int:
    """A JS comparator result to a Python one (NaN compares as equal, as ``Array.sort`` treats it)."""
    if x is None or (isinstance(x, float) and math.isnan(x)) or x == 0:
        return 0
    return -1 if x < 0 else 1


def first(*vals: float) -> float:
    """``a || b || c`` over comparator differences."""
    for v in vals:
        if truthy(v):
            return v
    return vals[-1] if vals else 0


def _group_in(int_part: str) -> str:
    if len(int_part) <= 3:
        return int_part
    head, tail = int_part[:-3], int_part[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts) + "," + tail


def locale_in(x: float, min_frac: int = 0, max_frac: int = 3) -> str:
    """``x.toLocaleString('en-IN', {minimumFractionDigits, maximumFractionDigits})`` (Indian grouping)."""
    if not math.isfinite(x):
        return "NaN" if math.isnan(x) else ("∞" if x > 0 else "-∞")
    neg = x < 0
    q = Decimal(repr(abs(x))).quantize(Decimal(1).scaleb(-max_frac), rounding=ROUND_HALF_UP) if max_frac else \
        Decimal(repr(abs(x))).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    s = format(q, "f")
    ip, _, fp = s.partition(".")
    fp = fp.rstrip("0")
    if len(fp) < min_frac:
        fp = fp + "0" * (min_frac - len(fp))
    out = _group_in(ip) + ("." + fp if fp else "")
    return ("-" + out) if neg and out.strip("0.,") else out


def ist_hhmm(unix_sec_or_ms: float | None) -> str:
    """tredye ``formatISTTime``: HH:MM in IST (``—`` for nothing)."""
    from datetime import datetime, timedelta, timezone
    if not unix_sec_or_ms:
        return "—"
    ms = unix_sec_or_ms * 1000 if unix_sec_or_ms < 1e11 else unix_sec_or_ms
    t = datetime.fromtimestamp(ms / 1000, tz=timezone(timedelta(hours=5, minutes=30)))
    return t.strftime("%H:%M")


def ist_minute(ms: float) -> int:
    from datetime import datetime, timedelta, timezone
    t = datetime.fromtimestamp((jnum(ms) + 5.5 * 3600 * 1000) / 1000, tz=timezone.utc)
    return t.hour * 60 + t.minute


def fixed_str(x: Any, d: int = 2) -> str:
    """``Number(x).toFixed(d)`` as text."""
    x = jnum(x) if not isinstance(x, float) else x
    if not math.isfinite(x):
        return "NaN" if math.isnan(x) else ("Infinity" if x > 0 else "-Infinity")
    q = Decimal(x).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP)
    s = format(q, "f")
    return "0" + s[2:] if s.startswith("-0") and q == 0 else s


def jstr(v: Any) -> str:
    """``String(v)`` / template-literal text of a value."""
    if v is None:
        return "null"
    if v is UNDEF:
        return "undefined"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        if math.isnan(v):
            return "NaN"
        if math.isinf(v):
            return "Infinity" if v > 0 else "-Infinity"
        if v == int(v) and abs(v) < 1e21:
            return str(int(v))
        r = repr(v)
        if "e" in r:
            m, e = r.split("e")
            return f"{m}e{'+' if int(e) > 0 else '-'}{abs(int(e))}"
        return r
    return str(v)


def ge0(d: dict, k: str) -> bool:
    """``d[k] >= 0`` with JavaScript coercion (``undefined >= 0`` is false, ``null >= 0`` is true)."""
    if k not in d:
        return False
    v = d[k]
    if v is None:
        return True
    n = jnum(v)
    return n >= 0


def jsum(vals) -> float:
    """Left-to-right addition, as ``Array.reduce`` does (Python 3.12's ``sum`` compensates rounding)."""
    t = 0.0
    for v in vals:
        t = t + v
    return t
