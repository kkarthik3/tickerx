// Search box over every NSE/BSE stock and the index list (dalal universe search).
import { useEffect, useRef, useState } from "react";
import { type StockCard, searchStocks } from "../../api/market";

export default function SymbolSearch({ onPick, placeholder = "Search stock or index…", autoFocus = false }: {
  onPick: (s: StockCard) => void;
  placeholder?: string;
  autoFocus?: boolean;
}) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<StockCard[]>([]);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const seq = useRef(0);

  useEffect(() => {
    const text = q.trim();
    if (!text) {
      setResults([]);
      return;
    }
    const id = ++seq.current;
    const t = window.setTimeout(() => {
      searchStocks(text)
        .then((r) => {
          if (id === seq.current) {
            setResults(r);
            setError(null);
            setActive(0);
          }
        })
        .catch((e: Error) => id === seq.current && setError(e.message));
    }, 180);
    return () => window.clearTimeout(t);
  }, [q]);

  const pick = (s: StockCard) => {
    onPick(s);
    setQ("");
    setResults([]);
    setOpen(false);
  };

  return (
    <div className="search">
      <input
        value={q}
        autoFocus={autoFocus}
        placeholder={placeholder}
        onFocus={() => setOpen(true)}
        onBlur={() => window.setTimeout(() => setOpen(false), 150)}
        onChange={(e) => { setQ(e.target.value); setOpen(true); }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") setActive((a) => Math.min(a + 1, results.length - 1));
          else if (e.key === "ArrowUp") setActive((a) => Math.max(a - 1, 0));
          else if (e.key === "Enter" && results[active]) { e.preventDefault(); pick(results[active]); }
          else if (e.key === "Escape") setOpen(false);
        }}
      />
      {open && (results.length > 0 || error) && (
        <div className="search-menu">
          {error && <div className="search-item muted">{error}</div>}
          {results.map((r, i) => (
            <div key={r.key} className={`search-item${i === active ? " active" : ""}`} onMouseDown={() => pick(r)}>
              <b>{r.key}</b>
              <span className="muted"> {r.name}</span>
              <span className="search-tags">
                {r.kind === "index" ? "index" : r.exchanges.join(" · ")}
                {r.etf ? " · ETF" : ""}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
