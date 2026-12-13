// In-app ticker tape (replaces market-intelligence-terminal's separate desktop ticker window).
// Symbols come from the user's preference `ticker`, else the server default index list.
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPct, fmtPrice, toneOf, useQuotes } from "../../api/market";
import { useAuth } from "../../app/auth";
import { Flash } from "../../components/fx";

export default function TickerTape() {
  const { user } = useAuth();
  const pref = (user?.preferences?.ticker as string[] | undefined) ?? null;
  const [symbols, setSymbols] = useState<string[]>(pref ?? []);
  useEffect(() => {
    if (pref?.length) {
      setSymbols(pref);
      return;
    }
    api<{ symbols: string[] }>("/market/ticker/default").then((r) => setSymbols(r.symbols)).catch(() => undefined);
  }, [pref?.join("|")]); // eslint-disable-line react-hooks/exhaustive-deps
  const quotes = useQuotes(symbols);
  if (!symbols.length) return null;
  const demo = Object.values(quotes).some((q) => q.mode === "demo");
  return (
    <div className="ticker" aria-label="Ticker">
      {demo && <span className="ticker-demo" title="Prices are synthetic demo data">DEMO</span>}
      {symbols.map((s) => {
        const q = quotes[s];
        return (
          <Link key={s} to={`/markets/chart?symbol=${encodeURIComponent(s)}`} className="ticker-item"
                title={q ? `${q.source} · ${q.status}` : "waiting for data"}>
            <span className="ticker-sym">{s}</span>
            <Flash value={q?.ltp}>{q ? fmtPrice(q.ltp) : "…"}</Flash>
            {q && <span className={`chg-${toneOf(q.change_pct)}`}>{fmtPct(q.change_pct)}</span>}
            {q?.status === "stale" && <span className="chg-bad">stale</span>}
          </Link>
        );
      })}
    </div>
  );
}
