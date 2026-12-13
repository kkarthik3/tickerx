// Data Sources (admin): choose the active provider, enter credentials (write-only), test a
// connection, connect Upstox (token paste or daily OAuth), refresh holidays and the stock list.
import { type FormEvent, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../api/client";
import { Badge, Card, ErrorNote, PageHeader, fmtTime, useAsync } from "../../components/ui";

interface Field { key: string; label: string; secret: boolean; is_set: boolean }
interface Provider {
  id: string; label: string; kind: string; streaming: boolean; note: string; source: string;
  active: boolean; configured: boolean; fields: Field[]; error: string | null;
}
interface Feed { mode: string; symbols: number; last_tick: number | null; updates_last_minute: number; last_error: string | null; provider: string }
interface TokenInfo { has_token: boolean; expired: boolean; token_type: string; expires_at: string | null; expires_in_hours: number | null }
interface UpstoxStatus { redirect_uri: string; api_key_set: boolean; api_secret_set: boolean; token: TokenInfo; extended_token: TokenInfo }

export default function DataSourcesPage() {
  const [params] = useSearchParams();
  const data = useAsync(() => api<{ providers: Provider[]; active: string; feed: Feed }>("/market/providers"));
  const [error, setError] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(params.get("upstox") === "ok" ? "Upstox connected." : null);

  const act = async (fn: () => Promise<unknown>, ok?: string) => {
    setError(null);
    setMsg(null);
    try {
      const r = await fn();
      if (ok) setMsg(ok);
      await data.reload();
      return r;
    } catch (e) {
      setError(e);
    }
  };

  const feed = data.data?.feed;
  return (
    <>
      <PageHeader title="Data Sources" subtitle="Where prices and candles come from. Credentials are stored in the OS credential store and are never shown again." />
      <ErrorNote error={error ?? data.error} />
      {params.get("upstox") === "error" && <div className="note note-bad">Upstox login did not complete. Try again.</div>}
      {msg && <div className="note note-good">{msg}</div>}
      {feed && (
        <Card title="Live quote feed">
          <dl className="dl">
            <dt>Provider</dt><dd>{feed.provider}</dd>
            <dt>Mode</dt><dd><Badge tone={feed.mode === "stream" ? "good" : feed.mode === "poll" ? "info" : "neutral"}>{feed.mode}</Badge> for {feed.symbols} symbols</dd>
            <dt>Updates (last min)</dt><dd>{feed.updates_last_minute}</dd>
            <dt>Last update</dt><dd>{fmtTime(feed.last_tick)}</dd>
            {feed.last_error && <><dt>Last error</dt><dd className="chg-bad">{feed.last_error}</dd></>}
          </dl>
        </Card>
      )}
      <div className="grid grid-2">
        {data.data?.providers.map((p) => (
          <ProviderCard key={p.id} p={p} act={act} />
        ))}
      </div>
      <UpstoxCard act={act} />
      <MaintenanceCard act={act} />
    </>
  );
}

type Act = (fn: () => Promise<unknown>, ok?: string) => Promise<unknown>;

function ProviderCard({ p, act }: { p: Provider; act: Act }) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [check, setCheck] = useState<string | null>(null);
  const save = (e: FormEvent) => {
    e.preventDefault();
    const filled = Object.fromEntries(Object.entries(values).filter(([, v]) => v.trim()));
    void act(() => api(`/market/providers/${p.id}/credentials`, { method: "PUT", json: { values: filled } }), `${p.label}: credentials saved`)
      .then(() => setValues({}));
  };
  const test = async () => {
    setCheck("Checking…");
    try {
      const r = await api<{ ok: boolean; latency_ms: number }>(`/market/providers/${p.id}/check`, { method: "POST" });
      setCheck(r.ok ? `OK in ${r.latency_ms} ms` : "No data returned");
    } catch (e) {
      setCheck(`Failed: ${(e as Error).message}`);
    }
  };
  return (
    <Card
      title={<>{p.label} {p.active && <Badge tone="good">active</Badge>} {p.kind === "demo" && <Badge tone="warn">synthetic</Badge>}</>}
      actions={
        <div className="row">
          <button onClick={test}>Test</button>
          {!p.active && <button className="primary" disabled={!p.configured} title={p.configured ? "" : "Enter credentials first"}
            onClick={() => act(() => api("/market/providers/active", { method: "PUT", json: { provider: p.id } }), `${p.label} is now the active source`)}>Use this</button>}
        </div>
      }
    >
      <p className="muted small">{p.note}</p>
      <p className="muted small">From: {p.source} · {p.streaming ? "tick stream" : "polling"}</p>
      {check && <div className={`note ${check.startsWith("OK") ? "note-good" : check.startsWith("Failed") ? "note-bad" : ""}`}>{check}</div>}
      {p.error && <div className="note note-bad">{p.error}</div>}
      {p.fields.length > 0 && (
        <form className="form" onSubmit={save}>
          {p.fields.map((f) => (
            <label key={f.key}>
              {f.label} {f.is_set ? <Badge tone="good">set</Badge> : <Badge tone="neutral">not set</Badge>}
              <input type={f.secret ? "password" : "text"} autoComplete="off" placeholder={f.is_set ? "leave empty to keep" : ""}
                value={values[f.key] ?? ""} onChange={(e) => setValues({ ...values, [f.key]: e.target.value })} />
            </label>
          ))}
          <button disabled={!Object.values(values).some((v) => v.trim())}>Save credentials</button>
        </form>
      )}
    </Card>
  );
}

function UpstoxCard({ act }: { act: Act }) {
  const st = useAsync(() => api<UpstoxStatus>("/market/upstox"));
  const [token, setToken] = useState("");
  const [redirect, setRedirect] = useState("");
  const s = st.data;
  const tok = s?.token;
  return (
    <Card title="Upstox connection">
      <ErrorNote error={st.error} />
      {s && (
        <div className="grid grid-2">
          <div>
            <dl className="dl">
              <dt>Token</dt>
              <dd>{tok?.has_token ? <><Badge tone={tok.expired ? "bad" : "good"}>{tok.expired ? "expired" : tok.token_type}</Badge> {tok.expires_at && <span className="muted">until {fmtTime(tok.expires_at)}</span>}</> : <Badge tone="neutral">none</Badge>}</dd>
              <dt>Redirect URI</dt><dd className="mono small">{s.redirect_uri}</dd>
            </dl>
            <div className="row">
              <button className="primary" disabled={!s.api_key_set || !s.api_secret_set}
                title={s.api_key_set && s.api_secret_set ? "" : "Save the Upstox API key and secret above first"}
                onClick={async () => { const r = await act(() => api<{ url: string }>("/market/upstox/login")) as { url: string } | undefined; if (r?.url) window.location.href = r.url; }}>
                Log in with Upstox (daily)
              </button>
            </div>
          </div>
          <form className="form" onSubmit={(e) => { e.preventDefault(); void act(() => api("/market/upstox/token", { method: "POST", json: { token } }), "Upstox token verified and saved").then(() => { setToken(""); void st.reload(); }); }}>
            <label>Paste an Analytics (1-year) or daily access token
              <input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} />
            </label>
            <button disabled={token.length < 20}>Verify &amp; save token</button>
            <label>OAuth redirect URI (must match your Upstox app)
              <input value={redirect} placeholder={s.redirect_uri} onChange={(e) => setRedirect(e.target.value)} />
            </label>
            <button type="button" disabled={!redirect} onClick={() => act(() => api("/market/upstox/config", { method: "PUT", json: { redirect_uri: redirect } }), "Redirect URI saved").then(() => st.reload())}>Save redirect URI</button>
          </form>
        </div>
      )}
    </Card>
  );
}

function MaintenanceCard({ act }: { act: Act }) {
  return (
    <Card title="Reference data">
      <div className="row">
        <button onClick={() => act(async () => {
          const r = await api<{ count: number; years: string[] }>("/market/holidays/refresh", { method: "POST" });
          return r;
        }, "NSE holiday calendar refreshed")}>Refresh NSE holidays</button>
        <button onClick={() => act(() => api("/market/universe/refresh", { method: "POST" }), "Stock list refresh started (see Background Jobs)")}>Refresh NSE + BSE stock list</button>
        <button onClick={() => act(() => api("/market/kite-mcp/check", { method: "POST" }), "Kite MCP session is reachable")}>Check Kite MCP session</button>
      </div>
      <p className="muted small">Both refreshes also run daily from the Scheduler.</p>
    </Card>
  );
}
