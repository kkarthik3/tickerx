// Mutual funds (dalal-street-dashboard): find a scheme, see its returns, worst fall and a simple
// keep / review signal from AMFI NAVs (via mfapi.in); keep your own list of funds with units held.
import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { Badge, Card, Empty, ErrorNote, PageHeader, useAsync } from "../../components/ui";
import { LinesChart, Pct, cssVar, num, useJob } from "../markets/shared";
import { SourceLink, inr, toneFor, type Src } from "./common";
import { Loading } from "../../components/fx";

interface Hit { schemeCode: number; schemeName: string }
interface Fund {
  code: number; name: string; house: string; category: string; plan: string; nav: number; nav_date: string;
  returns: Record<string, number | null>; max_drawdown_pct: number | null; max_drawdown_date: string | null;
  pct_1y_windows_negative: number | null; since: string; signal: string; why: string[] | string; series?: [string, number][]; source: Src;
}
interface Holding { code: number; name: string; units: number; invested: number }

export default function MutualFundsPage() {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[]>([]);
  const [code, setCode] = useState<number | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const search = async () => { setErr(null); try { setHits(await api<Hit[]>(`/research/mf/search?q=${encodeURIComponent(q)}`)); } catch (e) { setErr(e); } };
  return (
    <>
      <PageHeader title="Mutual Funds" subtitle="Returns, worst fall and a keep / review signal from AMFI's daily NAVs" />
      <div className="grid grid-2">
        <Card title="Find a fund">
          <div className="row"><input value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === "Enter" && search()} placeholder="e.g. parag parikh flexi" style={{ flex: 1 }} />
            <button onClick={search} disabled={q.trim().length < 3}>Search</button></div>
          <ErrorNote error={err} />
          {hits.length ? <table className="table small"><tbody>{hits.map((h) => (
            <tr key={h.schemeCode}><td><a href="#" onClick={(e) => { e.preventDefault(); setCode(h.schemeCode); }}>{h.schemeName}</a></td><td className="num muted">{h.schemeCode}</td></tr>
          ))}</tbody></table> : null}
        </Card>
        <MyFunds onOpen={setCode} />
      </div>
      {code && <FundView code={code} />}
    </>
  );
}

function FundView({ code }: { code: number }) {
  const { data: f, error, loading } = useAsync(() => api<Fund>(`/research/mf/fund/${code}`), [code]);
  const [saved, setSaved] = useState<string | null>(null);
  const add = async () => {
    if (!f) return;
    const cur = await api<{ funds: Holding[] }>("/research/mf/holdings");
    if (cur.funds.some((x) => x.code === f.code)) { setSaved("Already in your list."); return; }
    await api("/research/mf/holdings", { method: "PUT", json: { funds: [...cur.funds, { code: f.code, name: f.name, units: 0, invested: 0 }] } });
    setSaved("Added to your funds. Enter the units you hold there.");
  };
  return (
    <div style={{ marginTop: 16 }}>
      <ErrorNote error={error} />
      {loading && !f && <Loading>Loading NAV history…</Loading>}
      {f && (
        <div className="grid grid-2">
          <Card title={f.name} actions={<button onClick={add}>Add to my funds</button>}>
            <p className="small muted">{f.house} · {f.category} · {f.plan} plan · data since {f.since}</p>
            <div className="stat">NAV ₹{num(f.nav, 4)} <span className="small muted">{f.nav_date}</span></div>
            <p><Badge tone={toneFor(f.signal)}>{f.signal}</Badge> <span className="small">{Array.isArray(f.why) ? f.why.join(" · ") : f.why}</span></p>
            <table className="table small"><tbody><tr>{Object.keys(f.returns).map((k) => <th key={k} className="num">{k}</th>)}</tr>
              <tr>{Object.values(f.returns).map((v, i) => <td key={i} className="num"><Pct v={v} digits={1} /></td>)}</tr></tbody></table>
            <p className="small">Worst fall {num(f.max_drawdown_pct, 1)}% ({f.max_drawdown_date}) · lost money in {num(f.pct_1y_windows_negative, 0)}% of 1-year windows</p>
            {saved && <div className="note">{saved}</div>}
            <SourceLink s={f.source} />
          </Card>
          {f.series?.length ? (
            <Card title="NAV"><LinesChart dates={f.series.map((p) => p[0])} lines={[{ label: "NAV", values: f.series.map((p) => p[1]), color: cssVar("--accent") }]} /></Card>
          ) : null}
        </div>
      )}
    </div>
  );
}

function MyFunds({ onOpen }: { onOpen: (c: number) => void }) {
  const [rows, setRows] = useState<Holding[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJob<{ funds: (Holding & { value: number | null; error?: string; analysis?: Fund })[] }>(jobId);
  useEffect(() => { api<{ funds: Holding[] }>("/research/mf/holdings").then((r) => setRows(r.funds)).catch(setErr); }, [msg]);
  const save = async () => {
    setErr(null);
    try { await api("/research/mf/holdings", { method: "PUT", json: { funds: rows } }); setMsg(`Saved ${rows.length} funds.`); } catch (e) { setErr(e); }
  };
  const upd = (i: number, k: "units" | "invested", v: string) => setRows(rows.map((r, j) => (j === i ? { ...r, [k]: Number(v) || 0 } : r)));
  const res = job?.state === "done" ? job.result : null;
  const total = res?.funds.reduce((s, f) => s + (f.value ?? 0), 0) ?? 0;
  const invested = res?.funds.reduce((s, f) => s + (f.invested ?? 0), 0) ?? 0;
  return (
    <Card title="My funds" actions={<div className="row"><button onClick={save}>Save</button><button className="primary" disabled={!rows.length} onClick={() => api<{ id: string }>("/research/mf/portfolio", { method: "POST" }).then((j) => setJobId(j.id)).catch(setErr)}>Check all</button></div>}>
      <ErrorNote error={err} />
      {!rows.length ? <Empty>No funds yet. Search one and press "Add to my funds".</Empty> : (
        <table className="table small"><thead><tr><th>Fund</th><th className="num">Units</th><th className="num">Invested ₹</th><th /></tr></thead>
          <tbody>{rows.map((r, i) => (
            <tr key={r.code}><td><a href="#" onClick={(e) => { e.preventDefault(); onOpen(r.code); }}>{r.name || r.code}</a></td>
              <td className="num"><input style={{ width: 90 }} type="number" value={r.units} onChange={(e) => upd(i, "units", e.target.value)} /></td>
              <td className="num"><input style={{ width: 110 }} type="number" value={r.invested} onChange={(e) => upd(i, "invested", e.target.value)} /></td>
              <td><button className="ghost" onClick={() => setRows(rows.filter((_, j) => j !== i))}>Remove</button></td></tr>
          ))}</tbody></table>
      )}
      {msg && <div className="note note-good">{msg}</div>}
      {job?.state === "running" && <Empty>Checking {job.progress?.what ?? ""}…</Empty>}
      {res && (
        <>
          <p><b>Value {inr(total)}</b>{invested ? <> · invested {inr(invested)} · <Pct v={(total / invested - 1) * 100} digits={1} /></> : null}</p>
          <table className="table small"><tbody>{res.funds.map((f) => (
            <tr key={f.code}><td>{f.analysis?.name ?? f.name}</td><td className="num">{inr(f.value)}</td>
              <td>{f.analysis ? <Badge tone={toneFor(f.analysis.signal)}>{f.analysis.signal}</Badge> : <span className="chg-bad small">{f.error}</span>}</td>
              <td className="num"><Pct v={f.analysis?.returns?.["1y"] ?? null} digits={1} /> <span className="muted small">1y</span></td></tr>
          ))}</tbody></table>
        </>
      )}
    </Card>
  );
}
