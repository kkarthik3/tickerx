import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { NAV } from "../../app/nav";
import { Badge, Card, ErrorNote, PageHeader, useAsync } from "../../components/ui";

interface Status {
  version: string;
  clock: { now_ist: string; phase: string; is_open: boolean; next_open: string; holiday: string | null; holiday_source: string };
  ws_clients: number;
  modules: { key: string; title: string; phase: number; sources: string[]; status: string }[];
}

export default function DashboardPage() {
  const { data, error } = useAsync(() => api<Status>("/system/status"));
  const firstPath = (key: string) => NAV.flatMap((g) => g.items).find((i) => i.module === key && i.path !== "/")?.path;

  return (
    <>
      <PageHeader title="Dashboard" subtitle="One place for every trading capability. Modules light up as each integration phase is completed and validated." />
      <ErrorNote error={error} />
      {data && (
        <div className="grid grid-3">
          <Card title="Market clock">
            <div className="kpi">{data.clock.is_open ? "Open" : data.clock.phase.replace("_", " ").toLowerCase()}</div>
            <div className="muted">IST {new Date(data.clock.now_ist).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" })}</div>
            {data.clock.holiday && <div>Holiday: {data.clock.holiday}</div>}
            <div className="muted small">Holiday calendar: {data.clock.holiday_source}</div>
          </Card>
          <Card title="Platform">
            <div className="kpi">v{data.version}</div>
            <div className="muted">{data.modules.filter((m) => m.status === "integrated").length} of {data.modules.length} modules integrated</div>
            <div className="muted small">{data.ws_clients} live connection(s)</div>
          </Card>
          <Card title="Safety">
            <div>This platform reads market data and analyses it. It never places orders: trade tickets are display-only, as in all six original apps.</div>
          </Card>
        </div>
      )}
      {data && (
        <Card title="Modules">
          <table className="table">
            <thead><tr><th>Module</th><th>Phase</th><th>Status</th><th>Consolidated from</th></tr></thead>
            <tbody>
              {data.modules.map((m) => {
                const path = firstPath(m.key);
                return (
                  <tr key={m.key}>
                    <td>{path && m.status === "integrated" ? <Link to={path}>{m.title}</Link> : m.title}</td>
                    <td>{m.phase}</td>
                    <td><Badge tone={m.status === "integrated" ? "good" : "neutral"}>{m.status}</Badge></td>
                    <td className="muted small">{m.sources.join(", ")}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Card>
      )}
    </>
  );
}
