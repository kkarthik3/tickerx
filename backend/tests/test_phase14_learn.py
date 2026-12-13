"""Phase 14: Learn (lessons linked from each page, with per-user progress)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from conftest import hdr

NAV = Path(__file__).resolve().parents[2] / "frontend" / "src" / "app" / "nav.ts"

GOOD = """---
id: sample-lesson
title: A sample
track: start
order: 1
pages: /markets/chart, /research/scanner
related:
summary: One line.
---
Some **text** here.

## Check yourself
? Two plus two?
- Three
+ Four
> Arithmetic.
"""


def nav_paths() -> set[str]:
    return set(re.findall(r'path: "([^"]+)"', NAV.read_text(encoding="utf-8")))


def test_parse_a_lesson():
    from app.learn import catalog as cat
    les = cat.parse(GOOD, "x.md")
    assert les["id"] == "sample-lesson" and les["pages"] == ["/markets/chart", "/research/scanner"]
    assert les["quiz"] == [{"q": "Two plus two?", "options": ["Three", "Four"], "answer": 1, "why": "Arithmetic."}]
    assert "Check yourself" not in les["body"] and les["minutes"] == 1 and les["related"] == []


@pytest.mark.parametrize("change, error", [
    (lambda s: s.replace("---\nid", "id", 1), "header block"),
    (lambda s: s.replace("track: start", "track: astrology"), "unknown track"),
    (lambda s: s.replace("id: sample-lesson", "id: Sample Lesson"), "lower-case"),
    (lambda s: s.replace("- Three", "+ Three"), "two right answers"),
    (lambda s: s.replace("> Arithmetic.\n", ""), r"needs 2\+ options"),
    (lambda s: s.replace("pages: /markets/chart, /research/scanner", "pages: markets"), "app paths"),
    (lambda s: s.replace("Some **text** here.", "word " * 700), "keep a lesson under"),
    (lambda s: s.replace("summary: One line.\n", ""), "missing summary"),
])
def test_bad_lessons_are_refused(change, error):
    from app.learn import catalog as cat
    with pytest.raises(cat.LessonError, match=error):
        cat.parse(change(GOOD), "x.md")


def test_catalog_checks_ids_and_links(tmp_path):
    from app.learn import catalog as cat
    (tmp_path / "a.md").write_text(GOOD, encoding="utf-8")
    (tmp_path / "b.md").write_text(GOOD, encoding="utf-8")
    with pytest.raises(cat.LessonError, match="duplicate id"):
        cat.load(tmp_path)
    (tmp_path / "b.md").write_text(GOOD.replace("sample-lesson", "other").replace("related:", "related: nowhere"), encoding="utf-8")
    with pytest.raises(cat.LessonError, match="related lessons not found"):
        cat.load(tmp_path)
    (tmp_path / "b.md").write_text(GOOD.replace("sample-lesson", "other").replace("related:", "related: sample-lesson, sample-lesson"), encoding="utf-8")
    with pytest.raises(cat.LessonError, match="listed twice"):
        cat.load(tmp_path)


def test_every_page_has_a_lesson_and_every_lesson_a_page():
    """The real lessons: all valid, each linked to pages that exist, and every page in the navigation explained."""
    from app.learn import catalog as cat
    c = cat.load()
    pages = nav_paths()
    linked = {p for les in c["lessons"].values() for p in les["pages"]}
    assert not (linked - pages), f"lessons point at pages that do not exist: {sorted(linked - pages)}"
    assert not (pages - linked - {"/learn"}), f"pages without a lesson: {sorted(pages - linked - {'/learn'})}"
    tracks = {les["track"] for les in c["lessons"].values()}
    assert tracks == cat.TRACK_KEYS
    assert all(les["quiz"] for les in c["lessons"].values()), "every lesson ends with a quick check"


def test_learn_endpoints_and_progress(client, make_user):
    from app.learn import catalog as cat
    a, b = hdr(make_user("learner-a", "viewer")), hdr(make_user("learner-b", "viewer"))
    assert client.get("/api/v1/learn").status_code == 401
    o = client.get("/api/v1/learn", headers=a).json()
    total = len(cat.catalog()["order"])
    assert o["progress"] == {"done": 0, "total": total} and o["next"] == cat.catalog()["order"][0]
    assert "/trading/options-tools" in o["pages"] and [t["key"] for t in o["tracks"]][0] == "start"

    first = cat.catalog()["order"][0]
    les = client.get(f"/api/v1/learn/lessons/{first}", headers=a).json()
    assert les["prev"] is None and les["next"]["id"] == cat.catalog()["order"][1] and les["quiz"] and not les["done"]
    assert client.get("/api/v1/learn/lessons/no-such-lesson", headers=a).status_code == 404

    r = client.put(f"/api/v1/learn/lessons/{first}/progress", json={"done": True, "quiz": [2, 2]}, headers=a)
    assert r.status_code == 200 and r.json()["done"] == 1
    o = client.get("/api/v1/learn", headers=a).json()
    meta = next(m for t in o["tracks"] for m in t["lessons"] if m["id"] == first)
    assert o["progress"]["done"] == 1 and meta["done"] and meta["quiz_score"] == [2, 2] and o["next"] != first
    # another user's progress is their own
    assert client.get("/api/v1/learn", headers=b).json()["progress"]["done"] == 0
    # undo, and validation
    assert client.put(f"/api/v1/learn/lessons/{first}/progress", json={"done": False}, headers=a).json()["done"] == 0
    assert client.put(f"/api/v1/learn/lessons/{first}/progress", json={"done": True, "quiz": [3, 2]}, headers=a).status_code == 422
    assert client.put("/api/v1/learn/lessons/no-such-lesson/progress", json={"done": True}, headers=a).status_code == 404
