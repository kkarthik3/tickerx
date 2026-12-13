// Ctrl K / ⌘K command palette (Phase 9): jump to any page the role may open, run an action, or open a
// symbol's chart or analysis. Keyboard: ↑ ↓ to move, Enter to open, Esc to close.
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { auth } from "../api/client";
import { searchStocks } from "../api/market";
import { useAuth } from "./auth";
import { getMotion, setMotion } from "./motion";
import { ACTIONS, merge, pageItems, pushRecent, symbolItems, type PaletteItem } from "./palette";

const RECENT_KEY = "utp.palette.recent";
const readRecent = (): string[] => { try { return JSON.parse(localStorage.getItem(RECENT_KEY) || "[]"); } catch { return []; } };

export function usePaletteHotkey(open: () => void) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); open(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
}

export default function CommandPalette({ onClose, toggleTheme }: { onClose: () => void; toggleTheme: () => void }) {
  const { user } = useAuth();
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const [syms, setSyms] = useState<PaletteItem[]>([]);
  const [recent, setRecent] = useState<string[]>(readRecent);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const statics = useMemo(() => [...pageItems(user?.role), ...ACTIONS], [user?.role]);

  useEffect(() => { input.current?.focus(); }, []);
  useEffect(() => {  // symbol search, debounced; only for 2+ characters
    const term = q.trim();
    if (term.length < 2) { setSyms([]); return; }
    const t = window.setTimeout(() => {
      searchStocks(term).then((r) => setSyms(symbolItems(r))).catch(() => setSyms([]));
    }, 180);
    return () => window.clearTimeout(t);
  }, [q]);

  const items = useMemo(() => merge(statics, syms, q, recent), [statics, q, recent, syms]);
  useEffect(() => setSel(0), [q, syms.length]);
  useEffect(() => { list.current?.querySelector(".pal-item.active")?.scrollIntoView({ block: "nearest" }); }, [sel]);

  const run = async (it: PaletteItem | undefined) => {
    if (!it) return;
    const next = pushRecent(recent, it.id);
    setRecent(next);
    localStorage.setItem(RECENT_KEY, JSON.stringify(next));
    onClose();
    if (it.action === "theme") toggleTheme();
    else if (it.action === "motion") setMotion(getMotion() === "full" ? "reduced" : "full");
    else if (it.action === "logout") { await auth.logout(); nav("/login"); }
    else if (it.path) nav(it.path);
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(items.length - 1, s + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); }
    else if (e.key === "Enter") { e.preventDefault(); void run(items[sel]); }
    else if (e.key === "Escape") { e.preventDefault(); onClose(); }
  };

  return (
    <div className="pal-backdrop" onMouseDown={onClose}>
      <div className="pal" role="dialog" aria-label="Command palette" onMouseDown={(e) => e.stopPropagation()} onKeyDown={onKey}>
        <div className="pal-search">
          <span className="pal-icon" aria-hidden="true">⌕</span>
          <input ref={input} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search pages, actions or a stock…"
                 aria-label="Search" aria-controls="pal-list" aria-activedescendant={items[sel]?.id} />
          <kbd>Esc</kbd>
        </div>
        <div className="pal-list" id="pal-list" ref={list} role="listbox">
          {!q.trim() && recent.length > 0 && <div className="pal-section">Recent and pages</div>}
          {items.length === 0 && <div className="pal-empty muted">Nothing matches “{q}”.</div>}
          {items.map((it, i) => (
            <div key={it.id} id={it.id} role="option" aria-selected={i === sel}
                 className={`pal-item${i === sel ? " active" : ""}`} onMouseEnter={() => setSel(i)} onClick={() => void run(it)}>
              <span className={`pal-kind pal-kind-${it.kind}`}>{it.kind === "page" ? "Page" : it.kind === "symbol" ? "Stock" : "Action"}</span>
              <span className="pal-label">{it.label}</span>
              {it.hint && <span className="pal-hint">{it.hint}</span>}
            </div>
          ))}
        </div>
        <div className="pal-foot small muted"><span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd>Enter</kbd> open</span><span><kbd>Ctrl</kbd>+<kbd>K</kbd> anywhere</span></div>
      </div>
    </div>
  );
}
