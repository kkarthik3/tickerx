// Learn (Phase 14): the lesson list by track with progress, and each lesson with its "try it" pages, a short quiz
// and "mark as done". Every page header links to its lessons (LearnChip in components/ui.tsx).
import { Fragment, useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api } from "../../api/client";
import { pageItems } from "../../app/palette";
import { useAuth } from "../../app/auth";
import { Loading } from "../../components/fx";
import { Badge, Card, ErrorNote, PageHeader, useAsync } from "../../components/ui";
import { linkTarget, loadIndex, parseMd, score, type Inline, type Lesson } from "./learn";

function usePageLabels(): Record<string, string> {
  const { user } = useAuth();
  return useMemo(() => Object.fromEntries(pageItems((user?.role as "viewer" | "trader" | "admin") || "viewer").map((i) => [i.path, i.label])), [user?.role]);
}

export default function LearnPage() {
  const { id } = useParams();
  return id ? <LessonView id={id} /> : <LessonList />;
}

function LessonList() {
  const { data: d, error, loading } = useAsync(() => loadIndex(true), []);
  const [params] = useSearchParams();
  const page = params.get("page");
  const labels = usePageLabels();
  if (loading && !d) return <Loading lines={6}>Loading lessons…</Loading>;
  if (!d) return <ErrorNote error={error} />;
  const forPage = page ? new Set((d.pages[page] || []).map((l) => l.id)) : null;
  const pct = d.progress.total ? Math.round((d.progress.done / d.progress.total) * 100) : 0;
  return (
    <>
      <PageHeader title="Learn" subtitle="Short lessons on markets and on every page of this platform: a few minutes each, with a quick check at the end"
        actions={d.next ? <Link className="link-btn primary" to={`/learn/${d.next}`}>{d.progress.done ? "Continue →" : "Start →"}</Link> : <Badge tone="good">All done</Badge>} />
      <Card>
        <div className="learn-progress" aria-label={`${d.progress.done} of ${d.progress.total} lessons done`}>
          <div className="learn-bar"><span style={{ width: `${pct}%` }} /></div>
          <span className="small"><b>{d.progress.done}</b> of {d.progress.total} lessons done</span>
        </div>
        {forPage && <div className="note">Lessons for <b>{labels[page as string] ?? page}</b>. <Link to="/learn">Show all</Link></div>}
        <p className="small muted">Education, not investment advice. The platform never places orders; nothing here tells you what to buy or sell.</p>
      </Card>
      {d.tracks.map((t) => {
        const ls = forPage ? t.lessons.filter((l) => forPage.has(l.id)) : t.lessons;
        if (!ls.length) return null;
        return (
          <Card key={t.key} title={<>{t.title} <span className="muted small">{t.lessons.filter((l) => l.done).length}/{t.lessons.length}</span></>}>
            <p className="small muted">{t.about}</p>
            <div className="learn-grid">
              {ls.map((l) => (
                <Link key={l.id} to={`/learn/${l.id}`} className={`learn-card ${l.done ? "learn-done" : ""}`}>
                  <span className="learn-tick" aria-hidden>{l.done ? "✓" : ""}</span>
                  <b>{l.title}</b>
                  <span className="small muted">{l.summary}</span>
                  <span className="small muted">{l.minutes} min{l.quiz_score ? ` · quiz ${l.quiz_score[0]}/${l.quiz_score[1]}` : ""}</span>
                </Link>
              ))}
            </div>
          </Card>
        );
      })}
    </>
  );
}

function Rich({ c }: { c: Inline[] }) {
  return (
    <>{c.map((x, i) => {
      if (x.t === "b") return <b key={i}>{x.v}</b>;
      if (x.t === "i") return <em key={i}>{x.v}</em>;
      if (x.t === "code") return <code key={i}>{x.v}</code>;
      if (x.t === "link") {
        const L = linkTarget(x.href);
        return L.internal ? <Link key={i} to={L.to}>{x.v}</Link> : <a key={i} href={L.to} target="_blank" rel="noopener noreferrer">{x.v}</a>;
      }
      return <Fragment key={i}>{x.v}</Fragment>;
    })}</>
  );
}

export function LessonBody({ src }: { src: string }) {
  const blocks = useMemo(() => parseMd(src), [src]);
  return (
    <div className="lesson-body">
      {blocks.map((b, i) => {
        switch (b.t) {
          case "h2": return <h2 key={i}><Rich c={b.c} /></h2>;
          case "h3": return <h3 key={i}><Rich c={b.c} /></h3>;
          case "note": return <div key={i} className="lesson-note"><Rich c={b.c} /></div>;
          case "ul": return <ul key={i}>{b.items.map((it, j) => <li key={j}><Rich c={it} /></li>)}</ul>;
          case "ol": return <ol key={i}>{b.items.map((it, j) => <li key={j}><Rich c={it} /></li>)}</ol>;
          case "table": return (
            <div key={i} className="table-wrap"><table>
              <thead><tr>{b.head.map((h, j) => <th key={j}><Rich c={h} /></th>)}</tr></thead>
              <tbody>{b.rows.map((r, j) => <tr key={j}>{r.map((c, k) => <td key={k}><Rich c={c} /></td>)}</tr>)}</tbody>
            </table></div>
          );
          default: return <p key={i}><Rich c={b.c} /></p>;
        }
      })}
    </div>
  );
}

function LessonView({ id }: { id: string }) {
  const { data: d, error, loading, reload } = useAsync(() => api<Lesson>(`/learn/lessons/${encodeURIComponent(id)}`), [id]);
  const labels = usePageLabels();
  const [answers, setAnswers] = useState<(number | null)[]>([]);
  const [saving, setSaving] = useState(false);
  const [saveErr, setSaveErr] = useState<unknown>(null);
  useEffect(() => { setAnswers([]); window.scrollTo?.(0, 0); }, [id]);
  if (loading && !d) return <Loading lines={6}>Loading the lesson…</Loading>;
  if (!d) return <ErrorNote error={error} />;
  const sc = score(d.quiz, d.quiz.map((_, i) => answers[i] ?? null));
  const save = async (done: boolean) => {
    setSaving(true); setSaveErr(null);
    try {
      await api(`/learn/lessons/${encodeURIComponent(d.id)}/progress`, { method: "PUT", json: { done, quiz: sc.finished ? [sc.right, sc.total] : null } });
      await loadIndex(true);
      reload();
    } catch (e) { setSaveErr(e); } finally { setSaving(false); }
  };
  return (
    <>
      <PageHeader title={d.title} subtitle={<><Link to="/learn">Learn</Link> · {d.track_title} · {d.minutes} min{d.done ? " · done ✓" : ""}</>}
        actions={<div className="row">{d.pages.map((p) => <Link key={p} className="link-btn" to={p}>Try it: {labels[p] ?? p} →</Link>)}</div>} />
      <div className="lesson-layout">
        <Card>
          <LessonBody src={d.body} />
          {d.quiz.length ? (
            <section className="lesson-quiz" aria-label="Check yourself">
              <h2>Check yourself</h2>
              {d.quiz.map((q, i) => {
                const a = answers[i] ?? null;
                return (
                  <div key={i} className="quiz-q">
                    <p><b>{i + 1}.</b> {q.q}</p>
                    <div className="quiz-opts" role="group" aria-label={`Question ${i + 1}`}>
                      {q.options.map((o, j) => {
                        const state = a === null ? "" : j === q.answer ? "quiz-right" : j === a ? "quiz-wrong" : "quiz-dim";
                        return <button key={j} className={`quiz-opt ${state}`} disabled={a !== null} aria-pressed={a === j}
                          onClick={() => setAnswers((xs) => { const n = [...xs]; n[i] = j; return n; })}>{o}</button>;
                      })}
                    </div>
                    {a !== null && <div className={`note ${a === q.answer ? "note-good" : "note-warn"}`}>{a === q.answer ? "Right. " : "Not quite. "}{q.why}</div>}
                  </div>
                );
              })}
              {sc.finished && <p><b>{sc.right} of {sc.total}</b> right. <button className="btn-link" onClick={() => setAnswers([])}>Try again</button></p>}
            </section>
          ) : null}
          <ErrorNote error={saveErr} />
          <div className="row lesson-foot">
            {d.done
              ? <button disabled={saving} onClick={() => save(false)}>Mark as not done</button>
              : <button className="primary" disabled={saving} onClick={() => save(true)}>✓ Mark as done{sc.finished ? ` (${sc.right}/${sc.total})` : ""}</button>}
            <span className="spacer" />
            {d.prev && <Link to={`/learn/${d.prev.id}`}>← {d.prev.title}</Link>}
            {d.next && <Link to={`/learn/${d.next.id}`}>{d.next.title} →</Link>}
          </div>
        </Card>
        <div className="lesson-side">
          <Card title="Where this is on the platform">
            <ul className="lesson-links">{d.pages.map((p) => <li key={p}><Link to={p}>{labels[p] ?? p}</Link></li>)}</ul>
          </Card>
          {d.related.length ? (
            <Card title="Related lessons">
              <ul className="lesson-links">{d.related.map((r) => <li key={r.id}><Link to={`/learn/${r.id}`}>{r.title}</Link></li>)}</ul>
            </Card>
          ) : null}
          <p className="small muted">Education, not investment advice.</p>
        </div>
      </div>
    </>
  );
}

