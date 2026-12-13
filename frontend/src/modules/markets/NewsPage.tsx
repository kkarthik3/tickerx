// News: your watchlist feed (dalal-street-dashboard), one stock with impact tagging, mood and price
// reaction (market-intelligence-terminal), and market headlines. Impact is keyword-rule based.
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { Badge, Card, Empty, ErrorNote, PageHeader, fmtTime, useAsync } from "../../components/ui";
import SymbolSearch from "../market/SymbolSearch";
import { Pct } from "./shared";
import { Loading } from "../../components/fx";

interface FeedItem { time: string; title: string; link: string; source: string; tags: string[]; symbol: string; kind: string; summary?: string }
interface Feed { symbols: string[]; hours: number; items: FeedItem[]; moves: { symbol: string; price: number | null; change_pct: number | null; mode: string }[]; errors: string[]; message?: string }
interface StockItem {
  id: string; url: string; title: string; source: string; source_kind: string; published_ts: number | null; impact: string;
  reasons: string[]; routine: boolean; market_wide: boolean; category: string; repeated: boolean;
  reaction: { return_pct: number | null; volume_ratio: number | null; window: string; data_mode: string } | null;
}
interface StockNews { symbol: string; name: string; items: StockItem[]; mood: { mood: string; score: number; considered: number; counts: Record<string, number> }; errors: string[]; sources: string[]; method: string; message: string }

const impactTone = (s: string) => (s.includes("positive") ? "good" : s.includes("negative") ? "bad" : "neutral");
type Tab = "feed" | "stock" | "market";

export default function NewsPage() {
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") || "feed") as Tab;
  const symbol = params.get("symbol");
  const set = (k: Record<string, string>) => setParams({ ...Object.fromEntries(params), ...k });
  return (
    <>
      <PageHeader title="News" subtitle="Headlines and exchange filings, tagged by likely impact"
        actions={<div className="seg">{([["feed", "My watchlists"], ["stock", "One stock"], ["market", "Market"]] as const).map(([k, l]) => (
          <button key={k} className={k === tab ? "seg-on" : ""} onClick={() => set({ tab: k })}>{l}</button>
        ))}</div>} />
      {tab === "feed" && <FeedTab />}
      {tab === "stock" && <StockTab symbol={symbol} onPick={(s) => set({ tab: "stock", symbol: s })} />}
      {tab === "market" && <MarketTab />}
    </>
  );
}

function FeedTab() {
  const [hours, setHours] = useState(48);
  const { data: d, error, loading } = useAsync(() => api<Feed>(`/news/feed?hours=${hours}`), [hours]);
  return (
    <Card title="News for stocks in your watchlists" actions={<select value={hours} onChange={(e) => setHours(Number(e.target.value))}>{[24, 48, 168].map((h) => <option key={h} value={h}>{h === 168 ? "7 days" : `${h} hours`}</option>)}</select>}>
      <ErrorNote error={error} />
      {loading && !d && <Loading>Fetching news for each stock…</Loading>}
      {d?.message && <Empty>{d.message}</Empty>}
      {d?.errors.length ? <div className="note small">Some lookups failed: {d.errors.slice(0, 5).join(" · ")}</div> : null}
      {d && d.moves.length > 0 && (
        <div className="row small" style={{ marginBottom: 8 }}>{d.moves.map((m) => <span key={m.symbol} className="pill">{m.symbol} {fmtPrice(m.price)} <Pct v={m.change_pct} /></span>)}</div>
      )}
      {d && d.items.map((n) => (
        <div key={n.link} style={{ marginBottom: 8 }}>
          <div className="row small">
            <b>{n.symbol}</b>{n.tags.map((t) => <Badge key={t} tone="info">{t}</Badge>)}
            {n.kind !== "news" && <Badge tone="warn">{n.kind}</Badge>}
            <span className="muted">{n.source} · {fmtTime(n.time)}</span>
          </div>
          <a href={n.link} target="_blank" rel="noreferrer noopener">{n.title}</a>
        </div>
      ))}
      {d && !d.items.length && !d.message && <Empty>No news in this window.</Empty>}
    </Card>
  );
}

function StockTab({ symbol, onPick }: { symbol: string | null; onPick: (s: string) => void }) {
  const { data: d, error, loading } = useAsync(() => (symbol ? api<StockNews>(`/news/stock/${encodeURIComponent(symbol)}`) : Promise.resolve(null)), [symbol]);
  return (
    <>
      <div className="row" style={{ marginBottom: 12 }}><SymbolSearch onPick={(s) => onPick(s.key)} />{symbol && <b>{symbol}</b>}</div>
      <ErrorNote error={error} />
      {!symbol && <Empty>Pick a stock to see its headlines and NSE announcements.</Empty>}
      {loading && symbol && !d && <Loading />}
      {d && (
        <div className="grid grid-2">
          <Card title={`${d.name}: news mood`}>
            <div className="row"><Badge tone={impactTone(d.mood.mood)}>{d.mood.mood}</Badge><span className="small">score {d.mood.score.toFixed(2)} from {d.mood.considered} recent items</span></div>
            <div className="row small">{Object.entries(d.mood.counts).map(([k, v]) => <span key={k}>{k}: {v}</span>)}</div>
            <p className="small muted">{d.method}</p>
            <p className="small muted">Sources: {d.sources.join(", ")}</p>
            {d.errors.length > 0 && <div className="note small">{d.errors.join(" · ")}</div>}
            {d.message && <Empty>{d.message}</Empty>}
          </Card>
          <Card title="Items">
            {d.items.map((n) => (
              <div key={n.id} style={{ marginBottom: 10 }}>
                <div className="row small">
                  <Badge tone={impactTone(n.impact)}>{n.impact}</Badge><Badge>{n.category}</Badge>
                  {n.source_kind === "exchange_filing" && <Badge tone="info">NSE filing</Badge>}
                  {n.routine && <Badge>routine</Badge>}{n.market_wide && <Badge>market-wide</Badge>}{n.repeated && <Badge>repeat</Badge>}
                  <span className="muted">{n.source} · {fmtTime(n.published_ts)}</span>
                </div>
                <a href={n.url} target="_blank" rel="noreferrer noopener">{n.title}</a>
                <div className="small muted">
                  {n.reasons.length > 0 && <>Why: {n.reasons.join(", ")}. </>}
                  {n.reaction && n.reaction.return_pct !== null && <>Price after: <Pct v={n.reaction.return_pct} /> ({n.reaction.window}{n.reaction.data_mode !== "live" ? `, ${n.reaction.data_mode} data` : ""})</>}
                </div>
              </div>
            ))}
            {!d.items.length && <Empty>No items.</Empty>}
          </Card>
        </div>
      )}
    </>
  );
}

function MarketTab() {
  const { data: d, error } = useAsync(() => api<{ items: { time?: string; title: string; link: string; source?: string; tags?: string[] }[]; error: string | null }>("/news/market?limit=40"), []);
  return (
    <Card title="Market headlines">
      <ErrorNote error={error} />
      {d?.error && <div className="note">{d.error}</div>}
      {d?.items.map((n) => (
        <div key={n.link} style={{ marginBottom: 8 }}>
          <div className="row small">{n.tags?.map((t) => <Badge key={t} tone="info">{t}</Badge>)}<span className="muted">{n.source} · {fmtTime(n.time)}</span></div>
          <a href={n.link} target="_blank" rel="noreferrer noopener">{n.title}</a>
        </div>
      ))}
    </Card>
  );
}
