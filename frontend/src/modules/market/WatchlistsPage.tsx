// Watchlists with live quotes (dalal watchlist.txt + MIT watchlists + tredye watchlist, per user).
import { type FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPct, fmtPrice, statusTone, toneOf, useQuotes } from "../../api/market";
import { Badge, Card, Empty, ErrorNote, PageHeader, fmtTime, useAsync } from "../../components/ui";
import SymbolSearch from "./SymbolSearch";
import { Flash } from "../../components/fx";

interface Watchlist {
  id: number;
  name: string;
  kind: string;
  symbols: string[];
  items: { symbol: string; note: string }[];
}

interface ImportSource {
  source: string;
  lists: { name: string; count: number }[];
  error?: string;
}

const SOURCE_LABEL: Record<string, string> = {
  dalal: "Dalal Street Dashboard", mit: "Market Intelligence Terminal", tredye: "Tredye Noti",
};

export default function WatchlistsPage() {
  const lists = useAsync(() => api<{ watchlists: Watchlist[] }>("/watchlists").then((r) => r.watchlists));
  const [selected, setSelected] = useState<number | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [newName, setNewName] = useState("");
  const [showImport, setShowImport] = useState(false);

  useEffect(() => {
    const all = lists.data ?? [];
    if (all.length && !all.some((w) => w.id === selected)) setSelected(all[0].id);
  }, [lists.data, selected]);

  const current = lists.data?.find((w) => w.id === selected) ?? null;
  const quotes = useQuotes(current?.symbols ?? []);

  const act = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
      await lists.reload();
    } catch (e) {
      setError(e);
    }
  };

  const create = (e: FormEvent) => {
    e.preventDefault();
    if (!newName.trim()) return;
    void act(async () => {
      const w = await api<Watchlist>("/watchlists", { method: "POST", json: { name: newName.trim(), symbols: [] } });
      setSelected(w.id);
      setNewName("");
    });
  };

  return (
    <>
      <PageHeader title="Watchlists" subtitle="Your lists, with prices streaming from the active data source."
        actions={<button onClick={() => setShowImport(!showImport)}>{showImport ? "Close import" : "Import…"}</button>} />
      <ErrorNote error={error ?? lists.error} />
      {showImport && <ImportPanel onDone={() => void lists.reload()} />}
      <div className="wl-layout">
        <Card title="Lists">
          <div className="wl-list">
            {lists.data?.map((w) => (
              <button key={w.id} className={`wl-tab${w.id === selected ? " active" : ""}`} onClick={() => setSelected(w.id)}>
                <span>{w.name}</span>
                <span className="muted">{w.symbols.length}</span>
              </button>
            ))}
            {lists.data?.length === 0 && <Empty>No watchlists yet.</Empty>}
          </div>
          <form className="row" onSubmit={create}>
            <input placeholder="New list name" value={newName} maxLength={64} onChange={(e) => setNewName(e.target.value)} />
            <button className="primary">Add</button>
          </form>
        </Card>
        {current ? (
          <Card
            title={current.name}
            actions={
              <div className="row">
                <SymbolSearch placeholder="Add a stock…" onPick={(s) =>
                  act(() => api(`/watchlists/${current.id}/symbols`, { method: "POST", json: { symbol: s.key } }))} />
                <button onClick={() => { const n = prompt("Rename list", current.name); if (n) void act(() => api(`/watchlists/${current.id}`, { method: "PATCH", json: { name: n } })); }}>Rename</button>
                <button className="danger" onClick={() => { if (confirm(`Delete "${current.name}"?`)) void act(() => api(`/watchlists/${current.id}`, { method: "DELETE" })); }}>Delete</button>
              </div>
            }
          >
            {current.symbols.length === 0 ? <Empty>Add stocks with the search box.</Empty> : (
              <table className="table">
                <thead><tr><th>Symbol</th><th className="num">Price</th><th className="num">Change</th><th className="num">Volume</th><th>Data</th><th>Note</th><th /></tr></thead>
                <tbody>
                  {current.items.map((it) => {
                    const q = quotes[it.symbol];
                    return (
                      <tr key={it.symbol}>
                        <td><Link to={`/markets/chart?symbol=${encodeURIComponent(it.symbol)}`}><b>{it.symbol}</b></Link></td>
                        <td className="num"><Flash value={q?.ltp}>{q ? fmtPrice(q.ltp) : "…"}</Flash></td>
                        <td className={`num chg-${toneOf(q?.change_pct)}`}>{q ? fmtPct(q.change_pct) : ""}</td>
                        <td className="num">{q?.volume ? q.volume.toLocaleString("en-IN") : "—"}</td>
                        <td>{q && <span title={`${q.source} · ${fmtTime(q.exchange_ts ?? q.received_ts)}`}><Badge tone={statusTone(q.status)}>{q.status}</Badge></span>}</td>
                        <td className="muted">
                          <span className="note-edit" onClick={() => { const n = prompt(`Note for ${it.symbol}`, it.note); if (n !== null) void act(() => api(`/watchlists/${current.id}`, { method: "PATCH", json: { notes: { [it.symbol]: n } } })); }}>
                            {it.note || "add note"}
                          </span>
                        </td>
                        <td><button className="ghost danger" title="Remove" onClick={() => act(() => api(`/watchlists/${current.id}/symbols/${encodeURIComponent(it.symbol)}`, { method: "DELETE" }))}>✕</button></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </Card>
        ) : <Card><Empty>Create or import a watchlist to begin.</Empty></Card>}
      </div>
    </>
  );
}

function ImportPanel({ onDone }: { onDone: () => void }) {
  const sources = useAsync(() => api<{ sources: ImportSource[] }>("/watchlists/import/sources").then((r) => r.sources));
  const [text, setText] = useState("");
  const [name, setName] = useState("Pasted list");
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const run = async (body: Record<string, string>) => {
    setError(null);
    try {
      const r = await api<{ imported: { name: string; count: number }[]; skipped: string[] }>("/watchlists/import", { method: "POST", json: body });
      setResult(`Imported ${r.imported.map((i) => `${i.name} (${i.count})`).join(", ") || "nothing"}` +
        (r.skipped.length ? `. Skipped: ${r.skipped.join(", ")}` : ""));
      onDone();
    } catch (e) {
      setError(e);
    }
  };
  return (
    <Card title="Import watchlists">
      <p className="muted small">Reads the original projects' lists without changing them. Re-importing updates the same list.</p>
      <ErrorNote error={error ?? sources.error} />
      {result && <div className="note note-good">{result}</div>}
      <div className="grid grid-3">
        {sources.data?.map((s) => (
          <div key={s.source} className="import-src">
            <b>{SOURCE_LABEL[s.source] ?? s.source}</b>
            <div className="muted small">{s.error ?? (s.lists.length ? s.lists.map((l) => `${l.name}: ${l.count}`).join(", ") : "no list found")}</div>
            <button disabled={!s.lists.length} onClick={() => run({ source: s.source })}>Import</button>
          </div>
        ))}
      </div>
      <div className="form">
        <label>Or paste symbols (space, comma or one per line)
          <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} placeholder="RELIANCE TCS INFY 500325 BSE:AMBALALSA" />
        </label>
        <div className="row">
          <input value={name} maxLength={64} onChange={(e) => setName(e.target.value)} />
          <button className="primary" disabled={!text.trim()} onClick={() => run({ source: "text", text, name })}>Import pasted</button>
        </div>
      </div>
    </Card>
  );
}
