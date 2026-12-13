// Motion preference (Phase 9). "full" animates; "reduced" keeps only instant state changes.
// The OS "reduce motion" setting is honoured when the user has not chosen.
export type Motion = "full" | "reduced";
const KEY = "utp.motion";

export function osPrefersReduced(): boolean {
  return typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export function getMotion(): Motion {
  const v = typeof localStorage !== "undefined" ? localStorage.getItem(KEY) : null;
  if (v === "full" || v === "reduced") return v;
  return osPrefersReduced() ? "reduced" : "full";
}

export function applyMotion(m: Motion = getMotion()): void {
  document.documentElement.dataset.motion = m;
}

export function setMotion(m: Motion): void {
  localStorage.setItem(KEY, m);
  applyMotion(m);
  window.dispatchEvent(new CustomEvent("utp:motion", { detail: m }));
}

export const motionOn = (): boolean => document.documentElement.dataset.motion !== "reduced";
