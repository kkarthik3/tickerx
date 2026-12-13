// Phase 14: the lesson Markdown parser (blocks and inline), where links go, quiz scoring, and Learn in navigation.
import { describe, expect, it } from "vitest";
import { pageItems } from "../app/palette";
import { inline, linkTarget, parseMd, score, type Question } from "../modules/learn/learn";

describe("lesson markdown", () => {
  it("parses inline bold, italic, code and links", () => {
    expect(inline("A **bold** and *soft* `code` [chart](/markets/chart) end")).toEqual([
      { t: "text", v: "A " }, { t: "b", v: "bold" }, { t: "text", v: " and " }, { t: "i", v: "soft" }, { t: "text", v: " " },
      { t: "code", v: "code" }, { t: "text", v: " " }, { t: "link", v: "chart", href: "/markets/chart" }, { t: "text", v: " end" },
    ]);
  });
  it("parses headings, paragraphs, lists, notes and tables", () => {
    const md = "## Title\nLine one\nline two\n\n- a\n- **b**\n\n1. first\n2. second\n\n> note\n> more\n\n| A | B |\n|---|---|\n| 1 | 2 |\n";
    const b = parseMd(md);
    expect(b.map((x) => x.t)).toEqual(["h2", "p", "ul", "ol", "note", "table"]);
    expect(b[1]).toEqual({ t: "p", c: [{ t: "text", v: "Line one line two" }] });
    expect(b[2]).toMatchObject({ t: "ul", items: [[{ t: "text", v: "a" }], [{ t: "b", v: "b" }]] });
    expect(b[4]).toEqual({ t: "note", c: [{ t: "text", v: "note more" }] });
    expect(b[5]).toMatchObject({ t: "table", head: [[{ v: "A" }], [{ v: "B" }]], rows: [[[{ v: "1" }], [{ v: "2" }]]] });
  });
  it("never produces raw HTML: tags stay text", () => {
    expect(parseMd("<script>alert(1)</script>")).toEqual([{ t: "p", c: [{ t: "text", v: "<script>alert(1)</script>" }] }]);
  });
});

describe("lesson links", () => {
  it("keeps app paths and lessons inside the app and only allows http(s) outside", () => {
    expect(linkTarget("/trading/spikes")).toEqual({ internal: true, to: "/trading/spikes" });
    expect(linkTarget("lesson:open-interest")).toEqual({ internal: true, to: "/learn/open-interest" });
    expect(linkTarget("https://www.sebi.gov.in")).toEqual({ internal: false, to: "https://www.sebi.gov.in" });
    expect(linkTarget("javascript:alert(1)")).toEqual({ internal: false, to: "#" });
  });
});

describe("quiz", () => {
  const quiz: Question[] = [{ q: "a", options: ["x", "y"], answer: 1, why: "" }, { q: "b", options: ["x", "y"], answer: 0, why: "" }];
  it("scores only when every question is answered", () => {
    expect(score(quiz, [1, null])).toEqual({ right: 1, total: 2, finished: false });
    expect(score(quiz, [1, 1])).toEqual({ right: 1, total: 2, finished: true });
    expect(score([], [])).toEqual({ right: 0, total: 0, finished: false });
  });
});

describe("navigation", () => {
  it("lists Learn", () => {
    expect(pageItems("viewer").map((i) => i.path)).toContain("/learn");
  });
});
