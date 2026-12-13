"""Learn (Phase 14): short lessons, each linked from the pages it explains.

Lessons are Markdown files in ``app/learn/lessons`` (written for this platform). Each starts with a header block::

    ---
    id: options-basics
    title: Calls, puts and strikes
    track: derivatives
    order: 3
    pages: /trading/options, /trading/options-tools
    related: futures-basics, implied-volatility
    summary: One sentence for the lesson list.
    ---

then the lesson, then an optional ``## Check yourself`` quiz::

    ? Question
    - a wrong answer
    + the right answer
    > Why (shown after answering).

Everything is validated when loaded (ids, tracks, links between lessons, one right answer per question, length), and
reading time is worked out from the word count. Progress is kept per user in the ``settings`` table
(scope ``learn``, key ``progress``): no new table.
"""
from __future__ import annotations

import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DIR = Path(__file__).parent / "lessons"
TRACKS: list[tuple[str, str, str]] = [
    ("start", "Start here", "What this platform is, how markets work, how to read a chart"),
    ("market", "Reading the market", "Mood, breadth, sectors, big players, news and IPOs"),
    ("stocks", "Stocks and funds", "Fundamentals, indicators, company size, compounding and mutual funds"),
    ("derivatives", "Futures and options", "Futures, open interest, options, volatility, Greeks and strategies"),
    ("tools", "Trading tools", "Spikes, smart money, order flow, day trading and backtests"),
    ("risk", "Money and risk", "Sizing, paper trading, portfolios, alerts and staying safe"),
    ("platform", "Using the platform", "Roles, credentials, jobs and the audit log"),
]
TRACK_KEYS = {k for k, _, _ in TRACKS}
REQUIRED = ("id", "title", "track", "order", "pages", "summary")
MAX_WORDS = 650            # "short": a few minutes' reading
WPM = 180
SCOPE, KEY = "learn", "progress"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")

_lock = threading.Lock()
_CACHE: dict[str, Any] = {}


class LessonError(ValueError):
    pass


def parse(text: str, name: str = "?") -> dict:
    """One lesson file → dict. Pure: tested."""
    text = text.replace("\r\n", "\n").lstrip("﻿")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        raise LessonError(f"{name}: missing the --- header block")
    meta: dict[str, Any] = {}
    for line in m.group(1).split("\n"):
        if not line.strip():
            continue
        if ":" not in line:
            raise LessonError(f"{name}: bad header line {line!r}")
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip()
    missing = [k for k in REQUIRED if not meta.get(k)]
    if missing:
        raise LessonError(f"{name}: missing {', '.join(missing)}")
    if not ID_RE.match(meta["id"]):
        raise LessonError(f"{name}: id {meta['id']!r} must be lower-case words joined by '-'")
    if meta["track"] not in TRACK_KEYS:
        raise LessonError(f"{name}: unknown track {meta['track']!r}")
    pages = [p.strip() for p in meta["pages"].split(",") if p.strip()]
    if not pages or any(not p.startswith("/") for p in pages):
        raise LessonError(f"{name}: pages must be app paths such as /trading/options")
    body, quiz_src = m.group(2), ""
    parts = re.split(r"^## Check yourself\s*$", body, maxsplit=1, flags=re.M)
    if len(parts) == 2:
        body, quiz_src = parts
    quiz = parse_quiz(quiz_src, name)
    words = len(re.findall(r"[A-Za-z0-9₹%']+", body))
    if words > MAX_WORDS:
        raise LessonError(f"{name}: {words} words; keep a lesson under {MAX_WORDS}")
    return {"id": meta["id"], "title": meta["title"], "track": meta["track"], "order": int(meta["order"]),
            "level": meta.get("level", "beginner"), "pages": pages,
            "related": [r.strip() for r in meta.get("related", "").split(",") if r.strip()],
            "summary": meta["summary"], "body": body.strip() + "\n", "quiz": quiz, "words": words,
            "minutes": max(1, round((words + 20 * len(quiz)) / WPM))}


def parse_quiz(src: str, name: str = "?") -> list[dict]:
    qs: list[dict] = []
    for raw in src.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        tag, rest = line[0], line[1:].strip()
        if tag == "?":
            qs.append({"q": rest, "options": [], "answer": None, "why": ""})
        elif not qs:
            raise LessonError(f"{name}: quiz text before the first '?' question")
        elif tag in "+-":
            if tag == "+":
                if qs[-1]["answer"] is not None:
                    raise LessonError(f"{name}: two right answers in {qs[-1]['q']!r}")
                qs[-1]["answer"] = len(qs[-1]["options"])
            qs[-1]["options"].append(rest)
        elif tag == ">":
            qs[-1]["why"] = (qs[-1]["why"] + " " + rest).strip()
        else:
            raise LessonError(f"{name}: quiz lines start with ?, +, - or >: {line!r}")
    for q in qs:
        if len(q["options"]) < 2 or q["answer"] is None or not q["why"]:
            raise LessonError(f"{name}: question {q['q']!r} needs 2+ options, one '+' answer and a '>' reason")
    return qs


def load(directory: Path = DIR) -> dict:
    """All lessons, validated together (unique ids, related lessons exist), ordered by track then order."""
    lessons: dict[str, dict] = {}
    for f in sorted(directory.glob("*.md")):
        les = parse(f.read_text(encoding="utf-8"), f.name)
        if les["id"] in lessons:
            raise LessonError(f"{f.name}: duplicate id {les['id']!r}")
        lessons[les["id"]] = les
    for les in lessons.values():
        if len(set(les["related"])) != len(les["related"]) or len(set(les["pages"])) != len(les["pages"]):
            raise LessonError(f"{les['id']}: a page or related lesson is listed twice")
        bad = [r for r in les["related"] if r not in lessons]
        if bad:
            raise LessonError(f"{les['id']}: related lessons not found: {', '.join(bad)}")
    rank = {k: i for i, (k, _, _) in enumerate(TRACKS)}
    order = sorted(lessons, key=lambda i: (rank[lessons[i]["track"]], lessons[i]["order"], i))
    return {"lessons": lessons, "order": order}


def catalog() -> dict:
    with _lock:
        if "c" not in _CACHE:
            _CACHE["c"] = load()
        return _CACHE["c"]


def meta(les: dict, progress: dict) -> dict:
    p = progress.get(les["id"]) or {}
    return {k: les[k] for k in ("id", "title", "track", "order", "level", "pages", "summary", "minutes")} | {
        "done": bool(p.get("done_at")), "quiz_score": p.get("quiz")}


def overview(progress: dict) -> dict:
    c = catalog()
    L = c["lessons"]
    tracks = [{"key": k, "title": t, "about": a, "lessons": [meta(L[i], progress) for i in c["order"] if L[i]["track"] == k]}
              for k, t, a in TRACKS]
    pages: dict[str, list[dict]] = {}
    for i in c["order"]:
        for p in L[i]["pages"]:
            pages.setdefault(p, []).append({"id": i, "title": L[i]["title"], "minutes": L[i]["minutes"]})
    done = sum(1 for i in c["order"] if (progress.get(i) or {}).get("done_at"))
    nxt = next((i for i in c["order"] if not (progress.get(i) or {}).get("done_at")), None)
    return {"tracks": [t for t in tracks if t["lessons"]], "pages": pages,
            "progress": {"done": done, "total": len(c["order"])}, "next": nxt}


def lesson(lesson_id: str, progress: dict) -> dict | None:
    c = catalog()
    les = c["lessons"].get(lesson_id)
    if les is None:
        return None
    i = c["order"].index(lesson_id)
    nb = lambda j: {"id": c["order"][j], "title": c["lessons"][c["order"][j]]["title"]} if 0 <= j < len(c["order"]) else None  # noqa: E731
    return meta(les, progress) | {"body": les["body"], "quiz": les["quiz"], "prev": nb(i - 1), "next": nb(i + 1),
                                  "related": [{"id": r, "title": c["lessons"][r]["title"]} for r in les["related"]],
                                  "track_title": next(t for k, t, _ in TRACKS if k == les["track"])}


def mark(progress: dict, lesson_id: str, done: bool, quiz: list[int] | None) -> dict:
    out = dict(progress)
    cur = dict(out.get(lesson_id) or {})
    cur["done_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds") if done else None
    if quiz is not None:
        cur["quiz"] = quiz
    out[lesson_id] = cur
    return out
