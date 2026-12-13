import { type FormEvent, useEffect, useState } from "react";
import { api, type User } from "../../api/client";
import { realtime } from "../../api/realtime";
import { useAuth } from "../../app/auth";
import { getMotion, setMotion, type Motion } from "../../app/motion";
import { Badge, Card, Empty, ErrorNote, PageHeader, fmtTime, useAsync } from "../../components/ui";

// Profile ---------------------------------------------------------------------------
export function ProfilePage() {
  const { user } = useAuth();
  const [form, setForm] = useState({ current_password: "", new_password: "" });
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await api("/auth/me/password", { method: "PUT", json: form });
      setMsg("Password changed");
      setForm({ current_password: "", new_password: "" });
    } catch (err) {
      setError(err);
    }
  };
  return (
    <>
      <PageHeader title="My Profile" />
      <div className="grid grid-2">
        <Card title="Account">
          <dl className="dl">
            <dt>Username</dt><dd>{user?.username}</dd>
            <dt>Display name</dt><dd>{user?.display_name}</dd>
            <dt>Role</dt><dd><Badge tone="info">{user?.role}</Badge></dd>
          </dl>
        </Card>
        <MotionCard />
        <Card title="Change password">
          <form className="form" onSubmit={submit}>
            <label>Current password<input type="password" value={form.current_password} onChange={(e) => setForm({ ...form, current_password: e.target.value })} /></label>
            <label>New password (min 10)<input type="password" value={form.new_password} onChange={(e) => setForm({ ...form, new_password: e.target.value })} /></label>
            <ErrorNote error={error} />
            {msg && <div className="note note-good">{msg}</div>}
            <button className="primary">Change password</button>
          </form>
        </Card>
      </div>
    </>
  );
}

function MotionCard() {
  const [m, setM] = useState<Motion>(getMotion);
  const pick = (v: Motion) => { setMotion(v); setM(v); };
  return (
    <Card title="Display">
      <div className="row">
        <span>Animations</span>
        <div className="seg">
          <button className={m === "full" ? "seg-on" : ""} onClick={() => pick("full")}>On</button>
          <button className={m === "reduced" ? "seg-on" : ""} onClick={() => pick("reduced")}>Off</button>
        </div>
      </div>
      <p className="small muted">Page transitions, live price flashes and loading shimmer. Kept on this device; follows your system's "reduce motion" setting until you choose. Search anything with <kbd>Ctrl</kbd>+<kbd>K</kbd>.</p>
    </Card>
  );
}

// Users & roles -----------------------------------------------------------------------
export function UsersPage() {
  const { data, error, reload } = useAsync(() => api<User[]>("/users"));
  const [form, setForm] = useState({ username: "", display_name: "", password: "", role: "viewer" });
  const [err, setErr] = useState<unknown>(null);
  const create = async (e: FormEvent) => {
    e.preventDefault();
    setErr(null);
    try {
      await api("/users", { method: "POST", json: form });
      setForm({ username: "", display_name: "", password: "", role: "viewer" });
      await reload();
    } catch (x) {
      setErr(x);
    }
  };
  const patch = async (id: number, body: object) => {
    setErr(null);
    try {
      await api(`/users/${id}`, { method: "PATCH", json: body });
      await reload();
    } catch (x) {
      setErr(x);
    }
  };
  const remove = async (u: User) => {
    if (!confirm(`Delete user ${u.username}? This cannot be undone.`)) return;
    try {
      await api(`/users/${u.id}`, { method: "DELETE" });
      await reload();
    } catch (x) {
      setErr(x);
    }
  };
  return (
    <>
      <PageHeader title="Users & Roles" subtitle="admin: everything · trader: trading desks, jobs · viewer: read-only" />
      <ErrorNote error={error || err} />
      <Card title="Users">
        <table className="table">
          <thead><tr><th>User</th><th>Role</th><th>Status</th><th /></tr></thead>
          <tbody>
            {data?.map((u) => (
              <tr key={u.id}>
                <td>{u.display_name} <span className="muted">@{u.username}</span></td>
                <td>
                  <select value={u.role} onChange={(e) => patch(u.id, { role: e.target.value })}>
                    <option>admin</option><option>trader</option><option>viewer</option>
                  </select>
                </td>
                <td>
                  <button className="ghost" onClick={() => patch(u.id, { is_active: !u.is_active })}>
                    {u.is_active ? <Badge tone="good">active</Badge> : <Badge tone="bad">disabled</Badge>}
                  </button>
                </td>
                <td><button className="ghost danger" onClick={() => remove(u)}>Delete</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <Card title="Add user">
        <form className="form form-inline" onSubmit={create}>
          <input placeholder="username" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />
          <input placeholder="display name" value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} />
          <input placeholder="password (min 10)" type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
          <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
            <option>viewer</option><option>trader</option><option>admin</option>
          </select>
          <button className="primary">Add</button>
        </form>
      </Card>
    </>
  );
}

// Credentials (write-only) --------------------------------------------------------------
interface SecretRow { name: string; provider: string; updated_at: string; updated_by: string }

export function SecretsPage() {
  const { data, error, reload } = useAsync(() => api<SecretRow[]>("/secrets"));
  const [form, setForm] = useState({ name: "", value: "", provider: "" });
  const [err, setErr] = useState<unknown>(null);
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setErr(null);
    try {
      await api(`/secrets/${encodeURIComponent(form.name)}`, { method: "PUT", json: { value: form.value, provider: form.provider } });
      setForm({ name: "", value: "", provider: "" });
      await reload();
    } catch (x) {
      setErr(x);
    }
  };
  const remove = async (name: string) => {
    if (!confirm(`Remove credential ${name}?`)) return;
    await api(`/secrets/${name}`, { method: "DELETE" });
    await reload();
  };
  return (
    <>
      <PageHeader title="Credentials" subtitle="Stored only in the Windows Credential Manager / OS keyring. Values are write-only and never shown again." />
      <ErrorNote error={error || err} />
      <Card title="Stored credentials">
        {data?.length ? (
          <table className="table">
            <thead><tr><th>Name</th><th>Provider</th><th>Updated</th><th /></tr></thead>
            <tbody>
              {data.map((s) => (
                <tr key={s.name}>
                  <td><code>{s.name}</code></td><td>{s.provider || "—"}</td>
                  <td className="muted">{fmtTime(s.updated_at)} by {s.updated_by}</td>
                  <td><button className="ghost danger" onClick={() => remove(s.name)}>Remove</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <Empty>No credentials stored. Broker connections (Angel One, Kite, Upstox) are configured from Phase 2 onwards.</Empty>}
      </Card>
      <Card title="Add or replace a credential">
        <form className="form form-inline" onSubmit={save}>
          <input placeholder="name, e.g. angel_api_key" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <input placeholder="provider" value={form.provider} onChange={(e) => setForm({ ...form, provider: e.target.value })} />
          <input placeholder="value" type="password" value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} autoComplete="off" />
          <button className="primary" disabled={!form.name || !form.value}>Save</button>
        </form>
      </Card>
    </>
  );
}

// Background jobs -------------------------------------------------------------------------
interface JobView { id: string; label: string; state: string; started: number; ended: number | null; error: string | null; progress: { done: number; total: number; what: string } }

export function JobsPage() {
  const { can } = useAuth();
  const { data, error, reload, setData } = useAsync(() => api<{ jobs: JobView[] }>("/jobs"));
  const specs = useAsync(() => api<{ name: string; label: string; min_role: string }[]>("/jobs/specs"));
  useEffect(() => realtime.subscribe("jobs", (d) => {
    const j = d as JobView;
    setData((prev) => {
      const jobs = [j, ...(prev?.jobs ?? []).filter((x) => x.id !== j.id)];
      return { jobs };
    });
  }), [setData]);
  const start = async (name: string) => {
    await api("/jobs", { method: "POST", json: { name, params: {} } });
    await reload();
  };
  return (
    <>
      <PageHeader title="Background Jobs" subtitle="Slow work runs in the background; asking for the same thing twice joins the running job." />
      <ErrorNote error={error} />
      <Card title="Recent jobs">
        {data?.jobs.length ? (
          <table className="table">
            <thead><tr><th>Job</th><th>State</th><th>Progress</th><th>Started</th><th>Error</th></tr></thead>
            <tbody>
              {data.jobs.map((j) => (
                <tr key={j.id}>
                  <td>{j.label}</td>
                  <td><Badge tone={j.state === "done" ? "good" : j.state === "error" ? "bad" : "info"}>{j.state}</Badge></td>
                  <td className="muted">{j.progress.total ? `${j.progress.done}/${j.progress.total} ${j.progress.what}` : j.progress.what || "—"}</td>
                  <td className="muted">{fmtTime(j.started)}</td>
                  <td className="muted">{j.error ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <Empty>No jobs in the last hour.</Empty>}
      </Card>
      <Card title="Available jobs">
        <table className="table">
          <tbody>
            {specs.data?.map((s) => (
              <tr key={s.name}>
                <td>{s.label} <span className="muted">({s.name})</span></td>
                <td className="muted">min role: {s.min_role}</td>
                <td>{can(s.min_role as "viewer") && <button className="ghost" onClick={() => start(s.name)}>Run now</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </>
  );
}

// Scheduler -------------------------------------------------------------------------------
interface Task { name: string; description: string; enabled: boolean; interval_seconds: number; last_run_at: string | null; last_status: string; last_error: string | null; run_count: number; market_hours_only: boolean; running: boolean }

export function SchedulerPage() {
  const { can } = useAuth();
  const { data, error, reload, setData } = useAsync(() => api<Task[]>("/scheduler"));
  const [err, setErr] = useState<unknown>(null);
  useEffect(() => realtime.subscribe("scheduler", () => void reload()), [reload]);
  const patch = async (name: string, body: object) => {
    try {
      setData(await api<Task[]>(`/scheduler/${name}`, { method: "PATCH", json: body }));
    } catch (x) {
      setErr(x);
    }
  };
  const run = async (name: string) => {
    try {
      await api(`/scheduler/${name}/run`, { method: "POST" });
      await reload();
    } catch (x) {
      setErr(x);
    }
  };
  return (
    <>
      <PageHeader title="Scheduler" subtitle="Periodic tasks (data refresh, feeds, scans). Admins can pause, re-time or run them." />
      <ErrorNote error={error || err} />
      <Card>
        <table className="table">
          <thead><tr><th>Task</th><th>Every</th><th>Enabled</th><th>Last run</th><th>Runs</th><th /></tr></thead>
          <tbody>
            {data?.map((t) => (
              <tr key={t.name}>
                <td>{t.description}<div className="muted small">{t.name}{t.market_hours_only ? " · market hours only" : ""}</div></td>
                <td>
                  {can("admin") ? (
                    <input className="num" type="number" defaultValue={t.interval_seconds} onBlur={(e) => patch(t.name, { interval_seconds: Number(e.target.value) })} />
                  ) : t.interval_seconds}s
                </td>
                <td>
                  <input type="checkbox" checked={t.enabled} disabled={!can("admin")} onChange={(e) => patch(t.name, { enabled: e.target.checked })} />
                </td>
                <td>
                  <Badge tone={t.last_status === "ok" ? "good" : t.last_status === "error" ? "bad" : "neutral"}>{t.running ? "running" : t.last_status}</Badge>
                  <div className="muted small">{fmtTime(t.last_run_at)}</div>
                  {t.last_error && <div className="muted small">{t.last_error}</div>}
                </td>
                <td>{t.run_count}</td>
                <td>{can("admin") && <button className="ghost" onClick={() => run(t.name)}>Run now</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </>
  );
}

// Audit log -------------------------------------------------------------------------------
interface AuditRow { id: number; ts: string; username: string; action: string; target: string; details: Record<string, unknown> }

export function AuditPage() {
  const [action, setAction] = useState("");
  const { data, error } = useAsync(() => api<AuditRow[]>(`/audit?limit=300${action ? `&action=${encodeURIComponent(action)}` : ""}`), [action]);
  return (
    <>
      <PageHeader title="Audit Log" actions={<input placeholder="filter by action prefix" value={action} onChange={(e) => setAction(e.target.value)} />} />
      <ErrorNote error={error} />
      <Card>
        <table className="table">
          <thead><tr><th>When</th><th>User</th><th>Action</th><th>Target</th><th>Details</th></tr></thead>
          <tbody>
            {data?.map((a) => (
              <tr key={a.id}>
                <td className="muted">{fmtTime(a.ts)}</td><td>{a.username}</td><td><code>{a.action}</code></td><td>{a.target}</td>
                <td className="muted small"><code>{Object.keys(a.details).length ? JSON.stringify(a.details) : ""}</code></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </>
  );
}
