// Stock Analysis: dalal-street-dashboard's deep dive (rule score, decision checks, levels, ownership,
// deals, peers, news, Bull vs Bear), market-intelligence-terminal's fundamentals / Business Analysis /
// 10-question summary, and market-lab's research note, one stock at a time.
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { useAuth } from "../../app/auth";
import { Badge, Card, Empty, ErrorNote, PageHeader, useAsync } from "../../components/ui";
import SymbolSearch from "../market/SymbolSearch";
import { Pct, num, useJob } from "../markets/shared";
import { Notes, ScoreBar, SourceLink, Sources, toneFor, type Src } from "./common";
import { BusinessTab, FundamentalsTab, SummaryTab } from "./Fundamentals";
import { Loading } from "../../components/fx";

type Tab = "overview" | "fundamentals" | "business" | "summary" | "note" | "ownership" | "news" | "debate";
const TABS: [Tab, string][] = [["overview", "Overview"], ["fundamentals", "Fundamentals"], ["business", "Business /10"],
  ["summary", "10 questions"], ["note", "Research note"], ["ownership", "Ownership & deals"], ["news", "News"], ["debate", "Bull vs Bear"]];

interface Rule { ok: boolean; points: number; text: string; value: number | null; ref?: string }
interface Analysis {
  symbol: string; exchange: string; cap: string | null; notes: string[]; errors: string[];
  quote?: { name?: string; price: number; change_pct?: number | null; prev_close?: number; source?: Src; delayed?: boolean };
  tech?: Record<string, number | boolean | null | Record<string, unknown>> & { last: number; as_of: string };
  fund?: { name: string; pe: number | null; pb: number | null; roce: number | null; roe: number | null; debt_to_equity: number | null; market_cap_cr: number | null;
    dividend_yield: number | null; median_pe?: number | null; pros?: string[]; cons?: string[]; source?: Src;
    shareholding?: { quarter: string; promoters: number | null; fii: number | null; dii: number | null; public: number | null }[] };
  score?: { score: number | null; verdict: string; rules: Rule[] };
  decision?: { area: string; status: string; text: string }[];
  levels?: Record<string, number | null>;
  links?: Record<string, string | null>;
  news?: { time: string; title: string; link?: string; source?: string; kind: string; tags?: string[] }[];
  deals?: { date: string; client: string; side: string; qty: number; price: number; kind: string }[];
  actions?: { rows: { ex_date: string; subject: string }[] } | null;
  peers?: { rows?: Record<string, unknown>[] } | null;
  pe_history?: { median_pe: number | null } | null;
  nse_shareholding?: { rows: { quarter: string; promoter_pct: number | null; public_pct: number | null }[] } | null;
  price_source?: Src;
}

export default function StockAnalysisPage() {
  const [params, setParams] = useSearchParams();
  const symbol = params.get("symbol");
  const tab = (params.get("tab") || "overview") as Tab;
  const set = (k: Record<string, string>) => setParams({ ...Object.fromEntries(params), ...k });
  const [jobId, setJobId] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  useEffect(() => {
    if (!symbol) return;
    setErr(null);
    api<{ id: string }>("/research/stock", { method: "POST", json: { symbol } }).then((j) => setJobId(j.id)).catch(setErr);
  }, [symbol]);
  const job = useJob<Analysis>(jobId);
  const a = job?.state === "done" ? job.result : null;
  const name = a?.quote?.name || a?.fund?.name;
  return (
    <>
      <PageHeader title={symbol ? `${symbol}${name ? ` · ${name}` : ""}` : "Stock Analysis"}
        subtitle="Rule score, fundamentals, business analysis, research note, ownership and news for one stock"
        actions={<SymbolSearch onPick={(s) => s.kind === "equity" && set({ symbol: s.symbol, tab })} placeholder="Find a stock…" />} />
      {!symbol && <Empty>Search a stock to analyse it (NSE or BSE).</Empty>}
      {symbol && (
        <>
          <div className="seg" style={{ marginBottom: 12, flexWrap: "wrap" }}>{TABS.map(([k, l]) => (
            <button key={k} className={k === tab ? "seg-on" : ""} onClick={() => set({ tab: k })}>{l}</button>
          ))}</div>
          <ErrorNote error={err} />
          {["overview", "ownership", "news"].includes(tab) && (
            <>
              {job?.state === "running" && <Empty>Analysing {symbol}… {job.progress?.what ?? ""}</Empty>}
              {job?.state === "error" && <div className="note note-bad">{job.error}</div>}
              {a && tab === "overview" && <Overview a={a} />}
              {a && tab === "ownership" && <Ownership a={a} />}
              {a && tab === "news" && <News a={a} />}
            </>
          )}
          {tab === "fundamentals" && <FundamentalsTab symbol={symbol} />}
          {tab === "business" && <BusinessTab symbol={symbol} />}
          {tab === "summary" && <SummaryTab symbol={symbol} />}
          {tab === "note" && <NoteTab symbol={symbol} />}
          {tab === "debate" && <DebateTab symbol={symbol} />}
        </>
      )}
    </>
  );
}

function Overview({ a }: { a: Analysis }) {
  const t = a.tech;
  const f = a.fund;
  return (
    <>
      <Notes notes={a.notes} errors={a.errors} />
      <div className="grid grid-3" style={{ marginBottom: 16 }}>
        <Card title="Price">
          <div className="stat">{a.quote ? fmtPrice(a.quote.price) : "—"} {a.quote?.change_pct !== undefined && <Pct v={a.quote?.change_pct} />}</div>
          <div className="small muted">{a.exchange} · {a.cap ? `${a.cap} cap` : "size unknown"} {a.quote?.delayed ? "· delayed" : ""}</div>
          <SourceLink s={a.quote?.source} />
        </Card>
        <Card title="Rule score (long term)">
          <div className="stat">{a.score?.score ?? "—"}<span className="small muted">/100</span></div>
          {a.score && <Badge tone={toneFor(a.score.verdict)}>{a.score.verdict}</Badge>}
        </Card>
        <Card title="Valuation">
          <dl className="dl small">
            <dt>P/E</dt><dd>{num(f?.pe)} {f?.median_pe ? <span className="muted">(5-yr median {num(f.median_pe)})</span> : null}</dd>
            <dt>P/B</dt><dd>{num(f?.pb)}</dd><dt>ROCE / ROE</dt><dd>{num(f?.roce)}% / {num(f?.roe)}%</dd>
            <dt>Debt / equity</dt><dd>{num(f?.debt_to_equity)}</dd><dt>Market cap</dt><dd>₹{num(f?.market_cap_cr, 0)} cr</dd>
          </dl>
        </Card>
      </div>
      <div className="grid grid-2">
        <Card title="Why this score">
          <table className="table small"><tbody>{(a.score?.rules ?? []).map((r, i) => (
            <tr key={i}><td>{r.ok ? <Badge tone="good">✓</Badge> : <Badge tone="bad">✗</Badge>}</td><td>{r.text}</td><td className="num">{r.points}</td>
              <td>{r.ref ? <a href={r.ref} target="_blank" rel="noreferrer noopener" className="small">source</a> : null}</td></tr>
          ))}</tbody></table>
          <p className="small muted">Screening rules, not advice.</p>
        </Card>
        <Card title="Decision checks">
          {(a.decision ?? []).map((d) => (
            <div key={d.area} style={{ marginBottom: 6 }}><Badge tone={toneFor(d.status)}>{d.area}</Badge> <span className="small">{d.text}</span></div>
          ))}
        </Card>
        {t && (
          <Card title={`Technicals (as of ${t.as_of})`}>
            <dl className="dl small">
              <dt>Last</dt><dd>{fmtPrice(t.last)}</dd>
              <dt>50 / 200-day avg</dt><dd>{num(t.sma50 as number)} / {num(t.sma200 as number)}</dd>
              <dt>RSI 14</dt><dd>{num(t.rsi14 as number, 1)}</dd>
              <dt>52-week</dt><dd>{num(t.low_52w as number)} – {num(t.high_52w as number)} ({num(t.from_high_pct as number, 1)}% from high)</dd>
              <dt>Returns</dt><dd>1m <Pct v={t.ret_1m as number} /> · 6m <Pct v={t.ret_6m as number} /> · 1y <Pct v={t.ret_1y as number} /></dd>
              <dt>Beta (vs Nifty)</dt><dd>{num(t.beta as number)}</dd>
            </dl>
            <SourceLink s={a.price_source} />
          </Card>
        )}
        {a.levels && (
          <Card title="Levels to watch">
            <dl className="dl small">
              <dt>Support (200-day)</dt><dd>{num(a.levels.support_200dma)}</dd><dt>Support (50-day)</dt><dd>{num(a.levels.support_50dma)}</dd>
              <dt>52-week high</dt><dd>{num(a.levels.resistance_52w)}</dd><dt>Swing stop (2×ATR)</dt><dd>{num(a.levels.swing_stop)}</dd>
            </dl>
          </Card>
        )}
        {(f?.pros?.length || f?.cons?.length) ? (
          <Card title="Screener.in pros and cons">
            <ul className="small">{(f?.pros ?? []).map((p) => <li key={p} className="chg-good">{p}</li>)}{(f?.cons ?? []).map((p) => <li key={p} className="chg-bad">{p}</li>)}</ul>
            <SourceLink s={f?.source} />
          </Card>
        ) : null}
        <Card title="Links">
          <div className="row small" style={{ flexWrap: "wrap", gap: 12 }}>{Object.entries(a.links ?? {}).filter(([, v]) => v).map(([k, v]) => (
            <a key={k} href={v as string} target="_blank" rel="noreferrer noopener">{k}</a>))}</div>
        </Card>
      </div>
    </>
  );
}

function Ownership({ a }: { a: Analysis }) {
  const sh = a.fund?.shareholding ?? [];
  return (
    <div className="grid grid-2">
      <Card title="Shareholding (Screener.in)">
        {sh.length ? (
          <table className="table small"><thead><tr><th>Quarter</th><th className="num">Promoters</th><th className="num">FIIs</th><th className="num">DIIs</th><th className="num">Public</th></tr></thead>
            <tbody>{[...sh].reverse().map((r) => (
              <tr key={r.quarter}><td>{r.quarter}</td><td className="num">{num(r.promoters)}</td><td className="num">{num(r.fii)}</td><td className="num">{num(r.dii)}</td><td className="num">{num(r.public)}</td></tr>
            ))}</tbody></table>
        ) : <Empty>No Screener shareholding.</Empty>}
        <SourceLink s={a.fund?.source} />
      </Card>
      <Card title="Shareholding (NSE)">
        {a.nse_shareholding?.rows?.length ? (
          <table className="table small"><thead><tr><th>Quarter</th><th className="num">Promoter %</th><th className="num">Public %</th></tr></thead>
            <tbody>{a.nse_shareholding.rows.map((r) => <tr key={r.quarter}><td>{r.quarter}</td><td className="num">{num(r.promoter_pct)}</td><td className="num">{num(r.public_pct)}</td></tr>)}</tbody></table>
        ) : <Empty>NSE shareholding not available.</Empty>}
      </Card>
      <Card title="Bulk and block deals (1 year)">
        {a.deals?.length ? (
          <table className="table small"><tbody>{a.deals.map((d, i) => (
            <tr key={i}><td>{d.date}</td><td>{d.client}</td><td className={d.side === "BUY" ? "chg-good" : "chg-bad"}>{d.side}</td><td className="num">{num(d.qty, 0)}</td><td className="num">{fmtPrice(d.price)}</td></tr>
          ))}</tbody></table>
        ) : <Empty>No bulk or block deals.</Empty>}
      </Card>
      <Card title="Corporate actions">
        {a.actions?.rows?.length ? <table className="table small"><tbody>{a.actions.rows.slice(0, 15).map((r, i) => <tr key={i}><td>{r.ex_date}</td><td>{r.subject}</td></tr>)}</tbody></table>
          : <Empty>None recorded.</Empty>}
      </Card>
      <Card title="Peers (Screener.in)">
        {a.peers?.rows?.length ? (
          <table className="table small"><thead><tr>{Object.keys(a.peers.rows[0]).slice(0, 7).map((k) => <th key={k}>{k}</th>)}</tr></thead>
            <tbody>{a.peers.rows.slice(0, 10).map((r, i) => <tr key={i}>{Object.values(r).slice(0, 7).map((v, j) => <td key={j}>{typeof v === "number" ? num(v) : String(v ?? "")}</td>)}</tr>)}</tbody></table>
        ) : <Empty>Screener's peer table is not available right now (the Research note lists NSE peers).</Empty>}
      </Card>
    </div>
  );
}

function News({ a }: { a: Analysis }) {
  if (!a.news?.length) return <Empty>No news in the last week.</Empty>;
  return (
    <Card title="News and filings">
      <table className="table small"><tbody>{a.news.map((n, i) => (
        <tr key={i}><td className="muted">{n.time?.slice(0, 16).replace("T", " ")}</td><td><Badge tone={n.kind === "filing" ? "info" : "neutral"}>{n.kind}</Badge></td>
          <td>{n.link ? <a href={n.link} target="_blank" rel="noreferrer noopener">{n.title}</a> : n.title}</td><td className="muted">{n.source}</td></tr>
      ))}</tbody></table>
    </Card>
  );
}

interface Note {
  sym: string; name: string; what: string; summary: string[]; wiki: { text: string; url: string } | null; total: number | null; grade: string | null;
  scores: Record<string, number | null>; weights: Record<string, number>; swot: Record<string, string[]>;
  economy: { factor: string; name: string; effect: number; why: string; reading: { now: number; chg3m: number | null } | null; push: number | null }[];
  peers: { sym: string; name: string; mcap_cr: number; pe: number | null }[];
  sector_strength: { sector: string; sector_3m: number | null; nifty_3m: number | null; rel: number | null; n: number };
  results: { label: string; income: number | null; profit: number | null; eps: number | null; kind: string }[];
  tech: { uptrend?: boolean; rs63?: number | null; from_high?: number | null; atr_pct?: number; ret1y?: number | null; ret3m?: number | null };
  sources: string[]; built: number; basic: string; industry: string; sector: string;
}

function NoteTab({ symbol }: { symbol: string }) {
  const [fresh, setFresh] = useState(0);
  const { data: n, error, loading } = useAsync(() => api<Note>(`/research/note?symbol=${encodeURIComponent(symbol)}${fresh ? "&fresh=true" : ""}`), [symbol, fresh]);
  return (
    <>
      <ErrorNote error={error} />
      {loading && !n && <Loading>Building the research note…</Loading>}
      {n && (
        <div className="grid grid-2">
          <Card title={`Research note: ${n.total ?? "—"}/100 ${n.grade ? `· ${n.grade}` : ""}`} actions={<button onClick={() => setFresh((x) => x + 1)}>Rebuild</button>}>
            {n.summary.map((l) => <p key={l}>{l}</p>)}
            {n.wiki && <p className="small">{n.wiki.text} <a href={n.wiki.url} target="_blank" rel="noreferrer noopener">Wikipedia</a></p>}
            <p className="small muted">{n.sector} › {n.industry} › {n.basic} · built {new Date(n.built * 1000).toLocaleString()} · {n.sources.join(", ")}</p>
          </Card>
          <Card title="Seven scores (out of 10)">
            <table className="table small"><tbody>{Object.entries(n.scores).map(([k, v]) => (
              <tr key={k}><td>{k} <span className="muted small">({n.weights[k]}%)</span></td><td style={{ width: "55%" }}><ScoreBar value={v} max={10} /></td></tr>
            ))}</tbody></table>
          </Card>
          <Card title="SWOT">
            {Object.entries(n.swot).map(([k, xs]) => (
              <div key={k}><b>{k}</b><ul className="small">{xs.map((x) => <li key={x}>{x}</li>)}</ul></div>
            ))}
          </Card>
          <Card title="What moves it, and the economy now">
            <table className="table small"><tbody>{n.economy.map((e) => (
              <tr key={e.factor}><td>{e.name}</td><td className="small">{e.why}</td>
                <td className="num">{e.reading?.chg3m !== undefined && e.reading?.chg3m !== null ? <Pct v={e.reading.chg3m} digits={1} /> : "—"}</td>
                <td>{e.push === 1 ? <Badge tone="good">tailwind</Badge> : e.push === -1 ? <Badge tone="bad">headwind</Badge> : e.push === 0 ? <Badge tone="warn">volatile</Badge> : null}</td></tr>
            ))}</tbody></table>
            <p className="small muted">3-month change of crude, the dollar-rupee, copper and the S&amp;P 500.</p>
          </Card>
          <Card title="Last quarters (NSE filings, ₹ crore)">
            <table className="table small"><thead><tr><th>Quarter</th><th className="num">Income</th><th className="num">Profit</th><th className="num">EPS</th></tr></thead>
              <tbody>{n.results.map((r) => <tr key={r.label}><td>{r.label} <span className="muted small">{r.kind}</span></td><td className="num">{num(r.income, 0)}</td><td className="num">{num(r.profit, 0)}</td><td className="num">{num(r.eps)}</td></tr>)}</tbody></table>
          </Card>
          <Card title="Sector and peers">
            <p className="small">{n.sector_strength.sector}: <Pct v={n.sector_strength.sector_3m} digits={1} /> over 3 months vs Nifty <Pct v={n.sector_strength.nifty_3m} digits={1} /> ({n.sector_strength.n} stocks with stored prices)</p>
            {n.peers.length ? <table className="table small"><tbody>{n.peers.map((p) => (
              <tr key={p.sym}><td>{p.sym}</td><td>{p.name}</td><td className="num">₹{num(p.mcap_cr, 0)} cr</td><td className="num">P/E {num(p.pe, 1)}</td></tr>
            ))}</tbody></table> : <p className="small muted">Peers come from the Sector Map's Nifty 500 classification (open the Sector Map once to build it).</p>}
          </Card>
        </div>
      )}
    </>
  );
}

interface Debate {
  headline: string; lean: string; confidence: string; verdict: string; entry_zone: string; exit_or_review_if: string;
  bull: { point: string; evidence: string; ref: string }[]; bear: { point: string; evidence: string; ref: string }[];
  risks: string[]; watch_next: string[]; generated_at: string; gaps: string[];
}

function DebateTab({ symbol }: { symbol: string }) {
  const { user } = useAuth();
  const st = useAsync(() => api<{ enabled: boolean; cli_found: boolean; message: string }>("/research/debate/status"), []);
  const [jobId, setJobId] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const job = useJob<Debate>(jobId);
  const d = job?.state === "done" ? job.result : null;
  const start = () => { setErr(null); api<{ id: string }>("/research/debate", { method: "POST", json: { symbol } }).then((j) => setJobId(j.id)).catch(setErr); };
  return (
    <>
      {st.data && !(st.data.enabled && st.data.cli_found) && <div className="note">{st.data.message}</div>}
      {st.data?.enabled && st.data.cli_found && user?.role !== "viewer" && !jobId && <button className="primary" onClick={start}>Write the Bull vs Bear brief for {symbol}</button>}
      <ErrorNote error={err} />
      {job?.state === "running" && <Empty>{job.progress?.what || "Working…"}</Empty>}
      {job?.state === "error" && <div className="note note-bad">{job.error}</div>}
      {d && (
        <div className="grid grid-2">
          <Card title={d.headline}><p><Badge tone={toneFor(d.lean)}>{d.lean}</Badge> confidence {d.confidence}</p><p>{d.verdict}</p>
            <p className="small"><b>Entry zone:</b> {d.entry_zone}<br /><b>Exit or review if:</b> {d.exit_or_review_if}</p>
            <p className="small muted">Generated {d.generated_at} by the local Claude CLI from the facts on this page.</p></Card>
          <Card title="Risks and what to watch"><ul className="small">{d.risks.map((r) => <li key={r}>{r}</li>)}</ul><ul className="small">{d.watch_next.map((r) => <li key={r}>{r}</li>)}</ul></Card>
          {(["bull", "bear"] as const).map((side) => (
            <Card key={side} title={side === "bull" ? "Bull case" : "Bear case"}>
              {d[side].map((p, i) => <div key={i} style={{ marginBottom: 8 }}><b>{p.point}</b><div className="small">{p.evidence} {p.ref && <a href={p.ref} target="_blank" rel="noreferrer noopener">ref</a>}</div></div>)}
            </Card>
          ))}
          <Sources list={[]} />
        </div>
      )}
    </>
  );
}
