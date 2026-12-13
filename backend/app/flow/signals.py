"""tredye-noti ``src/engine/signals.js`` ``SignalEngine.evaluatePoll``, line for line: IN_ZONE,
APPROACHING_OB, NEW_STRONG_FLOW (confirmed over ``confirmPolls`` polls) and FLOW_FLIP alerts with
per-symbol cooldowns and snoozes. Alerts describe setups for manual review; nothing is traded.

The original's ``evaluateDueReminders`` and ``evaluateTrackerPositions`` are not ported: tredye-noti
never calls them (no route or poll step uses them), so they are not working features of the original.
"""
from __future__ import annotations

import math
import time
from typing import Any, Protocol

from .js import fixed_str, ge0, jnum, jround, jstr, locale_in, nz


class AlertLog(Protocol):
    def get_last_alert_time(self, symbol: str, type_: str) -> float | None: ...
    def is_symbol_snoozed(self, symbol: str, now_ms: float) -> bool: ...


def fmt_price(v: Any) -> str:
    if v is None or (isinstance(v, float) and math.isnan(jnum(v))) or math.isnan(jnum(v)):
        return "—"
    return f"₹{locale_in(jnum(v), 2, 2)}"


def fmt_buy(v: Any, sell: bool = False) -> str:
    n = jnum(v)
    if v is None or not math.isfinite(n):
        return "—"
    return jstr(jround(100 - n if sell else n))


def _sign(stock: dict) -> str:
    return "+" if ge0(stock, "chg_pct") else ""


def _cr(x: float) -> str:
    return ("+" if x >= 0 else "") + fixed_str(x, 2)


class SignalEngine:
    def __init__(self, db: AlertLog | None = None) -> None:
        self.streak: dict[str, dict] = {}
        self.watched: dict[str, dict] = {}
        self.cooldowns: dict[str, float] = {}
        self.db = db

    def is_cooling_down(self, symbol: str, type_: str, minutes: Any, now: float) -> bool:
        key = f"{symbol}:{type_}"
        cd = nz(minutes, 20) * 60 * 1000
        if now - (self.cooldowns.get(key) or 0) < cd:
            return True
        if self.db is not None:
            last = self.db.get_last_alert_time(symbol, type_)
            if last and now - last < cd:
                self.cooldowns[key] = last
                return True
        return False

    def mark_fired(self, symbol: str, type_: str, now: float) -> None:
        self.cooldowns[f"{symbol}:{type_}"] = now

    def is_snoozed(self, symbol: str, now: float) -> bool:
        return bool(self.db is not None and self.db.is_symbol_snoozed(symbol, now))

    def evaluate_poll(self, cycle: dict, config: dict | None = None, now: float | None = None) -> list[dict]:
        config = config or {}
        now = time.time() * 1000 if now is None else now
        candidates = cycle.get("candidates") or []
        by = cycle.get("bySymbol") or {}
        stocks_by = cycle.get("stocksBySymbol") or {}
        min_agree = nz(config.get("minAgree"), 4)
        confirm = nz(config.get("confirmPolls"), 2)
        prox = nz(config.get("obProximityPct"), 0.5)
        cool = nz(config.get("cooldownMinutes"), 20)
        alerts: list[dict] = []
        top_syms: set[str] = set()

        def base(sym: str, stock: dict, flow: dict, type_: str, priority: str, side: str, action: str, title: str,
                 message: str, ob: dict | None, plan: dict | None, dist: Any = None, **over: Any) -> dict:
            a = {"symbol": sym, "type": type_, "priority": priority, "side": side, "action": action, "title": title,
                 "message": message, "ltp": stock.get("ltp"), "chgPct": stock.get("chg_pct"), "agree": flow["agree"],
                 "totalChecks": flow["n"], "strengthScore": flow["strengthScore"],
                 "obBot": nz((ob or {}).get("bot"), None), "obTop": nz((ob or {}).get("top"), None),
                 "obDistPct": dist, "obStr": nz((ob or {}).get("str"), None), "obStatus": nz((ob or {}).get("status"), None),
                 "invalidation": nz((plan or {}).get("invalidation"), None), "target1": nz((plan or {}).get("target1"), None),
                 "target2": nz((plan or {}).get("target2"), None), "createdAt": now}
            a.update(over)
            return a

        for item in candidates:
            stock, flow, ob_info = item["stock"], item["flow"], item.get("obInfo")
            sym = stock["symbol"]
            top_syms.add(sym)
            if self.is_snoozed(sym, now):
                continue
            prev = self.streak.get(sym)
            count = 1
            if prev and prev["side"] == flow["side"] and flow["agree"] >= min_agree:
                count = prev["count"] + 1
            elif flow["agree"] < min_agree:
                count = 0
            self.streak[sym] = {"side": flow["side"], "count": count,
                                "firstSeenAt": (prev or {}).get("firstSeenAt") or now}
            ob = (ob_info or {}).get("primaryOB")
            plan = (ob_info or {}).get("referencePlan")
            verb = "BUY" if flow["side"] == "BULL" else "SELL"
            ob_label = "Bullish OB" if flow["side"] == "BULL" else "Bearish OB"
            caution = [n for n in ((ob or {}).get("qualityNotes") or []) if n in ("after 14:30", "against VWAP")]
            caution_text = f" Caution: {', '.join(caution)} — weaker setups in the backtest." if caution else ""
            buy = fmt_buy(stock.get("buy_pct"))
            chg = fixed_str(jnum(stock.get("chg_pct") or 0), 2)
            t1 = f" · Ref T1: {fmt_price(plan['target1'])}" if plan and plan.get("target1") else ""

            if flow["agree"] >= min_agree and ob and ob["status"] == "IN_ZONE" and \
                    not self.is_cooling_down(sym, "IN_ZONE", cool, now):
                title = f"🎯 {sym} — IN {verb} ORDER BLOCK ({flow['agree']}/{flow['n']} {flow['side']})"
                msg = (f"{sym} ({fmt_price(stock.get('ltp'))}, {_sign(stock)}{chg}%) is trading INSIDE the {ob_label} {plan['zoneText']} "
                       f"({jstr(ob['str'])}× impulse, {ob['timeIST']}). Flow: {flow['agree']}/{flow['n']} {flow['side']} · Buy {buy}% · CVD {_cr(flow['rupeeFlowCr'])} Cr. "
                       f"Ref invalidation: {fmt_price(plan['invalidation'])}{t1}. Review setup manually.{caution_text}")
                alerts.append(base(sym, stock, flow, "IN_ZONE", "MEDIUM" if caution else "HIGH", flow["side"], verb, title, msg,
                                   ob, plan, 0))
                self.mark_fired(sym, "IN_ZONE", now)
                self.watched[sym] = {"side": flow["side"], "agree": flow["agree"], "obZone": (plan or {}).get("zoneText"), "updatedAt": now}
                continue

            if flow["agree"] >= min_agree and ob and ob["status"] in ("UNTESTED", "RETESTED_HELD") and \
                    ob["distPct"] is not None and 0 < ob["distPct"] <= prox and \
                    not self.is_cooling_down(sym, "APPROACHING_OB", cool, now):
                word = "above" if flow["side"] == "BULL" else "below"
                d2 = fixed_str(ob["distPct"], 2)
                title = f"⚡ {sym} — {d2}% from {verb} OB ({flow['agree']}/{flow['n']} {flow['side']})"
                msg = (f"{sym} ({fmt_price(stock.get('ltp'))}) is {d2}% {word} {'untested' if ob['status'] == 'UNTESTED' else 'active'} {ob_label} {plan['zoneText']} ({jstr(ob['str'])}×). "
                       f"Strong {flow['side']} flow ({flow['agree']}/{flow['n']}, score {jstr(flow['strengthScore'])}/100, Buy {buy}%). "
                       f"Ref invalidation: {fmt_price(plan['invalidation'])}{t1}. Review for potential {verb.lower()} entry.{caution_text}")
                alerts.append(base(sym, stock, flow, "APPROACHING_OB", "NORMAL" if caution else "MEDIUM", flow["side"], verb,
                                   title, msg, ob, plan, ob["distPct"]))
                self.mark_fired(sym, "APPROACHING_OB", now)
                self.watched[sym] = {"side": flow["side"], "agree": flow["agree"], "obZone": (plan or {}).get("zoneText"), "updatedAt": now}

            if flow["agree"] >= min_agree and count >= confirm and not self.is_cooling_down(sym, "NEW_STRONG_FLOW", cool, now):
                if ob:
                    away = "IN ZONE" if ob["distPct"] == 0 else f"{fixed_str(ob['distPct'], 2)}% away"
                    snippet = f"{ob_label}: {plan['zoneText']} ({away}, {jstr(ob['str'])}×)"
                elif plan and plan.get("zoneText"):
                    snippet = f"{ob_label}: {plan['zoneText']}"
                else:
                    snippet = "No unmitigated OB in current session yet"
                title = f"{'🟢' if flow['side'] == 'BULL' else '🔴'} {sym} — Top {flow['side']} Flow #{jstr(flow['rank'])} ({flow['agree']}/{flow['n']})"
                msg = (f"{sym} ({fmt_price(stock.get('ltp'))}, {_sign(stock)}{chg}%) has held strong {flow['side']} flow ({flow['agree']}/{flow['n']} signals, strength {jstr(flow['strengthScore'])}/100, Buy {buy}%, CVD {_cr(flow['rupeeFlowCr'])} Cr). "
                       f"{snippet}. Review on Tredye.")
                sob = stock.get("ob") or {}
                alerts.append(base(sym, stock, flow, "NEW_STRONG_FLOW", "NORMAL", flow["side"], verb, title, msg, ob, plan,
                                   nz((ob or {}).get("distPct"), nz(sob.get("near"), None)),
                                   obStr=nz((ob or {}).get("str"), nz(sob.get("str"), None))))
                self.mark_fired(sym, "NEW_STRONG_FLOW", now)
                self.watched[sym] = {"side": flow["side"], "agree": flow["agree"], "obZone": (plan or {}).get("zoneText"), "updatedAt": now}

        for sym in list(self.streak):
            st = self.streak[sym]
            if sym not in top_syms:
                cur = by.get(sym)
                if not cur or cur["side"] != st["side"] or cur["agree"] < min_agree:
                    del self.streak[sym]

        for sym in list(self.watched):
            w = self.watched[sym]
            if self.is_snoozed(sym, now):
                continue
            cur, stock = by.get(sym), stocks_by.get(sym)
            if not cur or not stock:
                continue
            flipped = (w["side"] == "BULL" and cur["side"] == "BEAR" and cur["agree"] >= min_agree) or \
                      (w["side"] == "BEAR" and cur["side"] == "BULL" and cur["agree"] >= min_agree)
            if flipped and not self.is_cooling_down(sym, "FLOW_FLIP", cool, now):
                title = f"⚠️ {sym} — Flow Flipped {w['side']} → {cur['side']} ({cur['agree']}/{cur['n']})"
                zone = f" at {w['obZone']}" if w.get("obZone") else ""
                msg = (f"{sym} ({fmt_price(stock.get('ltp'))}) flipped from {w['side']} to {cur['side']} ({cur['agree']}/{cur['n']} signals, Buy {fmt_buy(stock.get('buy_pct'))}%). "
                       f"Earlier {'BUY' if w['side'] == 'BULL' else 'SELL'} setup{zone} is invalidated.")
                alerts.append(base(sym, stock, cur, "FLOW_FLIP", "HIGH", cur["side"], "REVIEW / INVALIDATED", title, msg,
                                   None, None, None, obStatus="FLIPPED"))
                self.mark_fired(sym, "FLOW_FLIP", now)
                self.watched[sym] = {"side": cur["side"], "agree": cur["agree"], "obZone": None, "updatedAt": now}
        return alerts
