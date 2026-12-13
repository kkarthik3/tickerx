// Learn (Phase 14): types, the lesson index cache and a small Markdown parser (tested in __tests__/phase14.test.ts).
// The parser covers what the lessons use: ## / ### headings, paragraphs, - and 1. lists, > notes, | tables |, and
// **bold**, *italic*, `code` and [links](...). It returns plain data; React renders it, so no HTML is ever injected.
import { api } from "../../api/client";

export interface LessonMeta { id: string; title: string; track: string; order: number; level: string; pages: string[]; summary: string; minutes: number; done: boolean; quiz_score: [number, number] | null }
export interface Track { key: string; title: string; about: string; lessons: LessonMeta[] }
export interface Overview { tracks: Track[]; pages: Record<string, { id: string; title: string; minutes: number }[]>; progress: { done: number; total: number }; next: string | null }
export interface Question { q: string; options: string[]; answer: number; why: string }
export interface Lesson extends LessonMeta {
  body: string; quiz: Question[]; prev: { id: string; title: string } | null; next: { id: string; title: string } | null;
  related: { id: string; title: string }[]; track_title: string;
}

let index: Promise<Overview> | null = null;
/** The lesson index, fetched once and shared by every page header; `fresh` refetches (after progress changes). */
export function loadIndex(fresh = false): Promise<Overview> {
  if (!index || fresh) index = api<Overview>("/learn").catch((e) => { index = null; throw e; });
  return index;
}

// ---------------------------------------------------------------------- Markdown subset
export type Inline = { t: "text" | "b" | "i" | "code"; v: string } | { t: "link"; v: string; href: string };
export type Block =
  | { t: "h2" | "h3" | "p" | "note"; c: Inline[] }
  | { t: "ul" | "ol"; items: Inline[][] }
  | { t: "table"; head: Inline[][]; rows: Inline[][][] };

export function inline(s: string): Inline[] {
  const out: Inline[] = [];
  const re = /\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)|\*([^*]+)\*|_([^_]+)_/g;
  let last = 0;
  for (let m = re.exec(s); m; m = re.exec(s)) {
    if (m.index > last) out.push({ t: "text", v: s.slice(last, m.index) });
    if (m[1] !== undefined) out.push({ t: "b", v: m[1] });
    else if (m[2] !== undefined) out.push({ t: "code", v: m[2] });
    else if (m[3] !== undefined) out.push({ t: "link", v: m[3], href: m[4] });
    else out.push({ t: "i", v: (m[5] ?? m[6]) as string });
    last = m.index + m[0].length;
  }
  if (last < s.length) out.push({ t: "text", v: s.slice(last) });
  return out;
}

const cells = (line: string) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => inline(c.trim()));

export function parseMd(src: string): Block[] {
  const lines = src.replace(/\r\n/g, "\n").split("\n");
  const out: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const tr = line.trim();
    if (!tr) { i++; continue; }
    if (tr.startsWith("### ")) { out.push({ t: "h3", c: inline(tr.slice(4)) }); i++; continue; }
    if (tr.startsWith("## ")) { out.push({ t: "h2", c: inline(tr.slice(3)) }); i++; continue; }
    if (tr.startsWith(">")) {
      const buf: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) buf.push(lines[i++].trim().replace(/^>\s?/, ""));
      out.push({ t: "note", c: inline(buf.join(" ")) });
      continue;
    }
    if (/^[-*] /.test(tr) || /^\d+\. /.test(tr)) {
      const ordered = /^\d+\. /.test(tr);
      const items: Inline[][] = [];
      while (i < lines.length && (ordered ? /^\d+\. /.test(lines[i].trim()) : /^[-*] /.test(lines[i].trim()))) {
        items.push(inline(lines[i].trim().replace(ordered ? /^\d+\. / : /^[-*] /, "")));
        i++;
      }
      out.push({ t: ordered ? "ol" : "ul", items });
      continue;
    }
    if (tr.startsWith("|") && i + 1 < lines.length && /^\|?\s*:?-{2,}/.test(lines[i + 1].trim())) {
      const head = cells(tr);
      i += 2;
      const rows: Inline[][][] = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) rows.push(cells(lines[i++]));
      out.push({ t: "table", head, rows });
      continue;
    }
    const buf: string[] = [];
    while (i < lines.length && lines[i].trim() && !/^(#{2,3} |>|[-*] |\d+\. |\|)/.test(lines[i].trim())) buf.push(lines[i++].trim());
    out.push({ t: "p", c: inline(buf.join(" ")) });
  }
  return out;
}

/** Where a lesson link goes: app paths and `lesson:<id>` stay in the app; anything else is external. */
export function linkTarget(href: string): { internal: boolean; to: string } {
  if (href.startsWith("lesson:")) return { internal: true, to: `/learn/${href.slice(7)}` };
  if (href.startsWith("/")) return { internal: true, to: href };
  return { internal: false, to: /^https?:\/\//.test(href) ? href : "#" };
}

/** Score of a finished quiz: answers[i] is the chosen option or null. */
export function score(quiz: Question[], answers: (number | null)[]): { right: number; total: number; finished: boolean } {
  const right = quiz.filter((q, i) => answers[i] === q.answer).length;
  return { right, total: quiz.length, finished: quiz.length > 0 && answers.length === quiz.length && answers.every((a) => a !== null) };
}
