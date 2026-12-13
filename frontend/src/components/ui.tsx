// Shared UI primitives so every module looks and behaves the same.
import { type ReactNode, useCallback, useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ApiError } from "../api/client";
import { loadIndex, type Overview } from "../modules/learn/learn";

export function Card({ title, actions, children }: { title?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="card">
      {(title || actions) && (
        <header className="card-head">
          <h2>{title}</h2>
          <div className="card-actions">{actions}</div>
        </header>
      )}
      <div className="card-body">{children}</div>
    </section>
  );
}

export function Badge({ tone = "neutral", children }: { tone?: "good" | "bad" | "warn" | "neutral" | "info"; children: ReactNode }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="muted">{subtitle}</p>}
        <LearnChip />
      </div>
      <div className="page-actions">{actions}</div>
    </div>
  );
}

/** Phase 14: the lessons that explain the current page, under its title ("Learn: … · 3 min"). */
export function LearnChip() {
  const { pathname } = useLocation();
  const [idx, setIdx] = useState<Overview | null>(null);
  useEffect(() => { let live = true; loadIndex().then((d) => live && setIdx(d)).catch(() => undefined); return () => { live = false; }; }, []);
  if (!idx || pathname.startsWith("/learn")) return null;
  const ls = idx.pages[pathname] || [];
  if (!ls.length) return null;
  return (
    <div className="learn-chip">
      <span aria-hidden>📘</span> <Link to={`/learn/${ls[0].id}`}>Learn: {ls[0].title}</Link> <span className="muted">· {ls[0].minutes} min</span>
      {ls.length > 1 && <> · <Link to={`/learn?page=${encodeURIComponent(pathname)}`}>{ls.length - 1} more</Link></>}
    </div>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  const msg = error instanceof ApiError ? `${error.message} (${error.code})` : String(error);
  return <div className="note note-bad">{msg}</div>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty muted">{children}</div>;
}

export function useAsync<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(fn, deps);
  const reload = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await run());
    } catch (e) {
      setError(e);
    } finally {
      setLoading(false);
    }
  }, [run]);
  useEffect(() => {
    void reload();
  }, [reload]);
  return { data, error, loading, reload, setData };
}

export function fmtTime(v: string | number | null | undefined): string {
  if (v === null || v === undefined || v === "") return "—";
  const d = typeof v === "number" ? new Date(v * 1000) : new Date(v);
  return d.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "medium" });
}
