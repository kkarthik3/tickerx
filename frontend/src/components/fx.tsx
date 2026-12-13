// Motion and loading primitives (Phase 9): skeleton placeholders, live-value flashes and count-up numbers.
// Everything respects the motion preference (app/motion.ts): with "reduced" the CSS turns animations off
// and AnimatedNumber jumps straight to its value.
import { type ReactNode, useEffect, useRef, useState } from "react";
import { motionOn } from "../app/motion";

/** Direction of a change between two readings: drives the green / red flash. */
export function flashDir(prev: number | null | undefined, next: number | null | undefined): "up" | "down" | null {
  if (prev == null || next == null || !Number.isFinite(prev) || !Number.isFinite(next) || prev === next) return null;
  return next > prev ? "up" : "down";
}

/** Wraps a live value; briefly tints it green or red when `value` rises or falls. */
export function Flash({ value, children, className = "" }: { value: number | null | undefined; children: ReactNode; className?: string }) {
  const prev = useRef(value);
  const [dir, setDir] = useState<"up" | "down" | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const d = flashDir(prev.current, value);
    prev.current = value;
    if (!d) return;
    setDir(d);
    setTick((t) => t + 1);
    const t = window.setTimeout(() => setDir(null), 900);
    return () => window.clearTimeout(t);
  }, [value]);
  return <span key={tick} className={`flash ${dir ? `flash-${dir}` : ""} ${className}`}>{children}</span>;
}

/** Ease-out cubic, for count-up numbers. */
export const easeOut = (t: number): number => 1 - Math.pow(1 - Math.min(1, Math.max(0, t)), 3);

/** A number that counts from its previous value to the new one. */
export function AnimatedNumber({ value, format = (v) => v.toLocaleString("en-IN"), ms = 600 }:
  { value: number | null | undefined; format?: (v: number) => string; ms?: number }) {
  const [shown, setShown] = useState<number | null>(value ?? null);
  const from = useRef<number | null>(value ?? null);
  useEffect(() => {
    if (value == null || !Number.isFinite(value)) { setShown(value ?? null); return; }
    const start = from.current;
    from.current = value;
    if (start == null || start === value || !motionOn()) { setShown(value); return; }
    let raf = 0;
    const t0 = performance.now();
    const step = (now: number) => {
      const k = easeOut((now - t0) / ms);
      setShown(start + (value - start) * k);
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [value, ms]);
  return <span className="num-anim">{shown == null ? "—" : format(shown)}</span>;
}

/** Shimmering placeholder blocks. */
export function Skeleton({ lines = 3, height = 12, width }: { lines?: number; height?: number; width?: string }) {
  return (
    <div className="skeleton-group" aria-hidden="true">
      {Array.from({ length: lines }, (_, i) => (
        <div key={i} className="skeleton" style={{ height, width: width ?? `${[100, 92, 78, 86, 64][i % 5]}%` }} />
      ))}
    </div>
  );
}

/** Loading state: placeholder rows plus an optional explanation (what is being fetched, how long). */
export function Loading({ children, lines = 4 }: { children?: ReactNode; lines?: number }) {
  return (
    <div className="loading" role="status" aria-live="polite">
      <Skeleton lines={lines} />
      <div className="small muted">{children ?? "Loading…"}</div>
    </div>
  );
}
