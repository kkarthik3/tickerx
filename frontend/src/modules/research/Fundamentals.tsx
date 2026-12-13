// market-intelligence-terminal fundamentals: score /100 with weights, red flags, strategy fits, metric
// table, score history, Business Analysis /10 (English / Hinglish), the 10-question summary, and the
// importers (JSON, Screener.in Excel export, NSE/BSE XBRL filing, business description).
import { Fragment, useRef, useState } from "react";
import { api } from "../../api/client";
import { useAuth } from "../../app/auth";
import { Badge, Card, Empty, ErrorNote, useAsync } from "../../components/ui";
import { num } from "../markets/shared";
import { Lang, Light, ScoreBar, Sources, toneFor, type Src } from "./common";
import { Loading } from "../../components/fx";

interface Metric { key: string; label: string; value: number | null; unit: string; subscore: number | null; rule: string }
interface Component { name: string; label: string; weight: number; fraction: number | null; points: number | null; metrics: Metric[]; not_applicable?: boolean }
interface Area { key: string; rating: number | null; light: string; title_en: string; title_hi: string; question_en: string; question_hi: string; text_en: string; text_hi: string; figure?: string }
interface Simple {
  overall: number | null; business_en: string; business_hi: string; price_en: string; price_hi: string;
  one_line_en: string; one_line_hi: string; cards: Area[]; warnings_en: string[]; warnings_hi: string[]; suits_en: string[]; suits_hi: string[];
}
export interface FundReport {
  available: boolean; reason?: string; symbol: string; imported_at?: string; import_source?: string;
  company?: { name: string; sector: string; sector_type: string; unit: string; business?: { description?: string | null }; data_gaps: string[]; auto_source?: string };
  score: { score: number | null; confidence?: number; method?: string; components: Component[]; missing?: string[]; reason?: string | null };
  red_flags: { severity: string; title: string; detail: string }[];
  strategies: { name: string; fit: number; verdict: string; explanation: string; passed: unknown[]; failed: unknown[] }[];
  metric_table?: { periods: string[]; rows: { key: string; label: string; unit: string; formula: string; values: (number | null)[]; source: string }[] };
  valuation?: Record<string, number | string | null>;
  score_history?: { as_of: string; score: number | null; confidence: number }[];
  stored_score_history?: { as_of: string; score: number | null; confidence: number }[];
  sources?: Src[]; simple?: Simple;
}

const HIDDEN_VAL = new Set(["source", "rolled_from", "price_change_factor", "pe_history_points"]);

export function FundamentalsTab({ symbol }: { symbol: string }) {
  const [v, setV] = useState(0);
  const { data: d, error, loading } = useAsync(() => api<FundReport>(`/fundamentals/${encodeURIComponent(symbol)}`), [symbol, v]);
  return (
    <>
      <ErrorNote error={error} />
      {loading && !d && <Loading>Loading fundamentals… (the first look-up fetches them, ~10–30 s)</Loading>}
      {d && !d.available && <div className="note">{d.reason}</div>}
      {d?.available && <Report d={d} />}
      <Importers symbol={symbol} onDone={() => setV((x) => x + 1)} />
    </>
  );
}

function Report({ d }: { d: FundReport }) {
  const s = d.score;
  return (
    <div className="grid grid-2">
      <Card title={`Fundamental score: ${s.score ?? "—"}/100`}>
        <p className="small muted">{s.method} · confidence {s.confidence ?? "—"}% · {d.company?.sector_type} rules · data from {d.import_source || "import"} ({d.imported_at?.slice(0, 10)})</p>
        <table className="table small"><tbody>{s.components.map((c) => (
          <tr key={c.name} title={c.metrics.map((m) => `${m.label}: ${m.value === null ? "n/a" : num(m.value)}${m.unit === "%" ? "%" : ""} (${m.rule})`).join("\n")}>
            <td>{c.label}{c.not_applicable ? " (n/a)" : ""}</td><td style={{ width: "55%" }}><ScoreBar value={c.points} max={c.weight} /></td>
          </tr>))}</tbody></table>
        {s.missing?.length ? <p className="small muted">Missing: {s.missing.join(", ")}</p> : null}
        <p className="small muted">Hover a row for the metrics and thresholds behind it.</p>
      </Card>
      <Card title="Red flags">
        {d.red_flags.length ? d.red_flags.map((f) => (
          <div key={f.title} style={{ marginBottom: 8 }}><Badge tone={f.severity === "high" ? "bad" : "warn"}>{f.severity}</Badge> <b>{f.title}</b><div className="small muted">{f.detail}</div></div>
        )) : <Empty>No red flags in the numbers.</Empty>}
      </Card>
      <Card title="Strategy fit">
        <table className="table small"><tbody>{d.strategies.map((x) => (
          <tr key={x.name} title={x.explanation}><td>{x.name}</td><td style={{ width: "45%" }}><ScoreBar value={x.fit} label={`${x.fit}%`} /></td><td><Badge tone={toneFor(x.verdict)}>{x.verdict}</Badge></td></tr>
        ))}</tbody></table>
      </Card>
      <Card title="Valuation">
        <dl className="dl">{Object.entries(d.valuation ?? {}).filter(([k, v]) => v !== null && v !== undefined && !HIDDEN_VAL.has(k)).map(([k, v]) => (
          <Fragment key={k}><dt>{k.replace(/_/g, " ")}</dt><dd>{typeof v === "number" ? num(v) : String(v)}</dd></Fragment>
        ))}</dl>
      </Card>
      <Card title="Score history">
        <table className="table small"><thead><tr><th>As of</th><th className="num">Score</th><th className="num">Confidence</th></tr></thead>
          <tbody>{[...(d.score_history ?? []).map((r) => ({ ...r, kind: "quality only" })), ...(d.stored_score_history ?? []).map((r) => ({ ...r, kind: "saved" }))].map((r, i) => (
            <tr key={i}><td>{r.as_of} <span className="muted small">{r.kind}</span></td><td className="num">{r.score ?? "—"}</td><td className="num">{r.confidence}%</td></tr>
          ))}</tbody></table>
        <p className="small muted">"Quality only": each fiscal year as it would have scored without valuation. "Saved": the full score each time it was viewed.</p>
      </Card>
      {d.metric_table && (
        <Card title={`Financials (${d.company?.unit})`}>
          <div style={{ overflowX: "auto" }}><table className="table small">
            <thead><tr><th>Metric</th>{d.metric_table.periods.map((p) => <th key={p} className="num">{p}</th>)}</tr></thead>
            <tbody>{d.metric_table.rows.map((r) => (
              <tr key={r.key} title={`${r.formula} · ${r.source}`}><td>{r.label}</td>{r.values.map((x, i) => <td key={i} className="num">{num(x, 1)}</td>)}</tr>
            ))}</tbody></table></div>
        </Card>
      )}
      <Card title="Sources and gaps">
        <Sources list={d.sources ?? []} />
        {d.company?.data_gaps?.length ? <ul className="small">{d.company.data_gaps.map((g) => <li key={g}>{g}</li>)}</ul> : null}
      </Card>
    </div>
  );
}

export function BusinessTab({ symbol }: { symbol: string }) {
  const [lang, setLang] = useState<"en" | "hinglish">("en");
  const { data: d, error, loading } = useAsync(() => api<FundReport>(`/fundamentals/${encodeURIComponent(symbol)}`), [symbol]);
  const s = d?.simple;
  const hi = lang === "hinglish";
  return (
    <>
      <ErrorNote error={error} />
      {loading && !d && <Loading />}
      {d && !s && <div className="note">{d.reason || "No fundamentals for a business analysis."}</div>}
      {s && (
        <>
          <Card title={`Business Analysis: ${s.overall ?? "—"}/10`} actions={<Lang lang={lang} setLang={setLang} />}>
            <p><b>{hi ? s.business_hi : s.business_en}</b> · {hi ? s.price_hi : s.price_en}</p>
            <p>{hi ? s.one_line_hi : s.one_line_en}</p>
            {(hi ? s.warnings_hi : s.warnings_en).map((w) => <div key={w} className="note">{w}</div>)}
            {(hi ? s.suits_hi : s.suits_en).length ? <p className="small">{hi ? "Kis tarah ke investor ke liye" : "Suits"}: {(hi ? s.suits_hi : s.suits_en).join(" · ")}</p> : null}
          </Card>
          <div className="grid grid-3" style={{ marginTop: 16 }}>
            {s.cards.map((c) => (
              <Card key={c.key} title={<>{hi ? c.title_hi : c.title_en} <Light light={c.light} /></>}>
                <ScoreBar value={c.rating} max={10} />
                <p className="small muted">{hi ? c.question_hi : c.question_en}</p>
                <p>{hi ? c.text_hi : c.text_en}</p>
                {c.figure && <p className="small"><b>{c.figure}</b></p>}
              </Card>
            ))}
          </div>
        </>
      )}
    </>
  );
}

interface Line { q: string; text: string; kind: string; sources: Src[]; as_of: string | null }

export function SummaryTab({ symbol }: { symbol: string }) {
  const [lang, setLang] = useState<"en" | "hinglish">("en");
  const { data: d, error, loading } = useAsync(
    () => api<{ lines: Line[]; legend: Record<string, string>; disclaimer: string }>(`/research/summary/${encodeURIComponent(symbol)}?lang=${lang}`), [symbol, lang]);
  return (
    <Card title="10-question summary" actions={<Lang lang={lang} setLang={setLang} />}>
      <ErrorNote error={error} />
      {loading && !d && <Loading>Building the summary (reads prices on several timeframes and the news; ~20 s the first time)…</Loading>}
      {d && (
        <>
          <ol>{d.lines.map((l, i) => (
            <li key={i} style={{ marginBottom: 10 }}>
              <b>{l.q}</b> <Badge tone={l.kind === "fact" ? "info" : l.kind === "calculated" ? "neutral" : "warn"}>{l.kind}</Badge>
              <div>{l.text}</div>
              {(l.sources?.length || l.as_of) ? <Sources list={l.sources?.map((s) => ({ ...s, date: s.date || l.as_of || undefined })) ?? []} /> : null}
            </li>
          ))}</ol>
          <p className="small muted">{Object.entries(d.legend || {}).map(([k, v]) => `${k}: ${v}`).join(" · ")}</p>
          <p className="small muted">{d.disclaimer}</p>
        </>
      )}
    </Card>
  );
}

function Importers({ symbol, onDone }: { symbol: string; onDone: () => void }) {
  const { user } = useAuth();
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [desc, setDesc] = useState("");
  const xbrl = useRef<HTMLInputElement>(null);
  const xlsx = useRef<HTMLInputElement>(null);
  const json = useRef<HTMLInputElement>(null);
  const official = useAsync(() => api<{ filings: { id: string; filename: string; origin: string; imported_at: string; consolidated: boolean | null; period_ends: string[] }[]; description: { text: string; source: string } | null }>(
    `/fundamentals/${encodeURIComponent(symbol)}/official`), [symbol, msg]);
  const feeds = useAsync(() => Promise.all([
    api<{ enabled: boolean; interval_minutes: number; last_poll?: number; last_error?: string | null; events: { symbol: string; result: string; detail?: string; published: string }[] }>("/research/feeds/nse-filings"),
    api<{ enabled: boolean; folder: string; last_scan?: number; last_error?: string | null; events: { file: string; result: string; symbol?: string; detail?: string }[] }>("/research/feeds/screener-watch"),
  ]), [msg]);
  if (!user || user.role === "viewer") return null;
  const upload = async (kind: "xbrl" | "screener", f: File | undefined, force = false) => {
    if (!f) return;
    setErr(null); setMsg(null);
    try {
      const r = await api<{ periods_added?: string[]; years?: string[] }>(`/fundamentals/${encodeURIComponent(symbol)}/${kind}${force ? "?force=true" : ""}`, {
        method: "POST", body: await f.arrayBuffer(), headers: { "x-filename": f.name, "Content-Type": "application/octet-stream" } });
      setMsg(kind === "xbrl" ? `Imported ${f.name}: ${(r.periods_added ?? []).length} periods.` : `Imported ${f.name}: ${(r.years ?? []).length} years.`);
      onDone();
    } catch (e) { setErr(e); }
  };
  const importJson = async (f: File | undefined) => {
    if (!f) return;
    setErr(null); setMsg(null);
    try {
      const r = await api<{ periods: number }>("/fundamentals/import", { method: "POST", json: JSON.parse(await f.text()) });
      setMsg(`Imported ${f.name}: ${r.periods} annual periods.`); onDone();
    } catch (e) { setErr(e); }
  };
  const saveDesc = async () => {
    setErr(null);
    try { await api(`/fundamentals/${encodeURIComponent(symbol)}/description`, { method: "PUT", json: { text: desc, source: "Annual report" } }); setMsg("Description saved."); setDesc(""); onDone(); }
    catch (e) { setErr(e); }
  };
  const [nse, sw] = feeds.data ?? [];
  return (
    <div className="grid grid-2" style={{ marginTop: 16 }}>
      <Card title="Import fundamentals">
        <p className="small muted">Imported data wins over the automatic Yahoo figures; official NSE/BSE filings win over both.</p>
        <div className="form">
          <label>Screener.in Excel export (.xlsx) <input ref={xlsx} type="file" accept=".xlsx" onChange={(e) => upload("screener", e.target.files?.[0])} /></label>
          <label>NSE / BSE XBRL filing (.xml) <input ref={xbrl} type="file" accept=".xml" onChange={(e) => upload("xbrl", e.target.files?.[0])} /></label>
          <label>Fundamentals JSON (MIT schema) <input ref={json} type="file" accept=".json" onChange={(e) => importJson(e.target.files?.[0])} /></label>
          <label>Business description <textarea rows={3} value={desc} onChange={(e) => setDesc(e.target.value)} placeholder="What the company does, from its annual report" /></label>
          <button disabled={!desc.trim()} onClick={saveDesc}>Save description</button>
        </div>
        {msg && <div className="note note-good">{msg}</div>}
        <ErrorNote error={err} />
      </Card>
      <Card title="Official filings and automatic imports">
        {official.data?.description && <p className="small">Description: {official.data.description.text} <span className="muted">({official.data.description.source})</span></p>}
        {official.data?.filings.length ? (
          <table className="table small"><tbody>{official.data.filings.map((f) => (
            <tr key={f.id}><td>{f.filename}</td><td>{f.origin}</td><td>{f.consolidated ? "consolidated" : "standalone"}</td><td>{f.period_ends.join(", ")}</td></tr>
          ))}</tbody></table>
        ) : <p className="small muted">No official filings imported for {symbol}.</p>}
        {nse && <p className="small">NSE results feed: {nse.enabled ? `on, every ${nse.interval_minutes} min` : "off"}{nse.last_error ? ` · last error: ${nse.last_error}` : ""} · {nse.events.length} recent events</p>}
        {sw && <p className="small">Screener export watcher: {sw.enabled ? `on, watching ${sw.folder}` : "off"}{sw.last_error ? ` · ${sw.last_error}` : ""} · {sw.events.length} recent files</p>}
        {user.role === "admin" && <button onClick={async () => { await api("/research/feeds/nse-filings/check", { method: "POST" }); setMsg("NSE feed check started (see Jobs)."); }}>Check NSE feed now</button>}
      </Card>
    </div>
  );
}
