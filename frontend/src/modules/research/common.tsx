// Small pieces shared by the Research pages (Phase 4).
import type { ReactNode } from "react";
import { Badge } from "../../components/ui";

export interface Src { name?: string; title?: string; url?: string; fetched_at?: string; date?: string; id?: string }

export function SourceLink({ s }: { s: Src | null | undefined }) {
  if (!s) return null;
  const label = s.name || s.title || "source";
  const when = s.fetched_at || s.date;
  return (
    <span className="small muted">
      Source: {s.url ? <a href={s.url} target="_blank" rel="noreferrer noopener">{label}</a> : label}
      {when ? ` · ${when}` : ""}
    </span>
  );
}

export function Sources({ list }: { list: (Src | null | undefined)[] }) {
  const xs = list.filter(Boolean) as Src[];
  if (!xs.length) return null;
  return <div className="row small" style={{ flexWrap: "wrap", gap: 12 }}>{xs.map((s, i) => <SourceLink key={i} s={s} />)}</div>;
}

export const toneFor = (x: string | null | undefined): "good" | "bad" | "warn" | "neutral" => {
  const s = (x || "").toLowerCase();
  if (/(good|strong|pass|bull|positive|hold|keep|green)/.test(s)) return "good";
  if (/(bad|weak|fail|bear|negative|high|exit|red|poor|risky)/.test(s)) return "bad";
  if (/(ok|medium|partial|watch|average|review|amber|warn|mixed)/.test(s)) return "warn";
  return "neutral";
};

export function ScoreBar({ value, max = 100, label }: { value: number | null | undefined; max?: number; label?: ReactNode }) {
  if (value === null || value === undefined) return <span className="muted">—</span>;
  const pct = Math.max(0, Math.min(100, (value / max) * 100));
  const color = pct >= 70 ? "var(--good)" : pct >= 45 ? "var(--warn)" : "var(--bad)";
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
      <div style={{ flex: 1, height: 8, background: "var(--panel-2)", borderRadius: 4, minWidth: 60 }}>
        <div style={{ width: `${pct}%`, height: 8, background: color, borderRadius: 4 }} />
      </div>
      <span className="num" style={{ minWidth: 48 }}>{label ?? `${Math.round(value * 10) / 10}/${max}`}</span>
    </div>
  );
}

export function Lang({ lang, setLang }: { lang: "en" | "hinglish"; setLang: (l: "en" | "hinglish") => void }) {
  return (
    <div className="seg">
      {(["en", "hinglish"] as const).map((l) => (
        <button key={l} className={l === lang ? "seg-on" : ""} onClick={() => setLang(l)}>{l === "en" ? "English" : "Hinglish"}</button>
      ))}
    </div>
  );
}

export function Light({ light }: { light: string }) {
  const t = light === "good" ? "good" : light === "bad" ? "bad" : light === "ok" ? "warn" : "neutral";
  return <Badge tone={t}>{light === "good" ? "●" : light === "bad" ? "●" : light === "ok" ? "●" : "○"} {light}</Badge>;
}

export function Notes({ notes, errors }: { notes?: string[] | null; errors?: (string | null)[] | null }) {
  const errs = (errors ?? []).filter(Boolean) as string[];
  return (
    <>
      {(notes ?? []).map((n) => <div key={n} className="note">{n}</div>)}
      {errs.length ? <div className="note">Some sources failed: {errs.join(" · ")}</div> : null}
    </>
  );
}

export const inr = (v: number | null | undefined, d = 0) =>
  v === null || v === undefined ? "—" : `₹${v.toLocaleString("en-IN", { maximumFractionDigits: d })}`;
