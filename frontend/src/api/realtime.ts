// One multiplexed WebSocket per tab (replaces the originals' separate SSE / WS channels).
import { getAccessToken } from "./client";

type Handler = (data: unknown, topic: string) => void;

class Realtime {
  private ws: WebSocket | null = null;
  private handlers = new Map<string, Set<Handler>>();
  private retry = 0;
  private timer: number | null = null;
  private stopped = true;
  status: "idle" | "connecting" | "open" | "closed" = "idle";
  private statusListeners = new Set<(s: Realtime["status"]) => void>();

  start() {
    if (!this.stopped) return; // already running: never open a second socket
    this.stopped = false;
    this.connect();
  }

  stop() {
    this.stopped = true;
    if (this.timer) window.clearTimeout(this.timer);
    this.ws?.close();
    this.ws = null;
    this.setStatus("idle");
  }

  onStatus(fn: (s: Realtime["status"]) => void) {
    this.statusListeners.add(fn);
    fn(this.status);
    return () => {
      this.statusListeners.delete(fn);
    };
  }

  private setStatus(s: Realtime["status"]) {
    this.status = s;
    this.statusListeners.forEach((fn) => fn(s));
  }

  private connect() {
    const token = getAccessToken();
    if (!token || this.stopped) return;
    this.setStatus("connecting");
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws`, ["utp.v1", `token.${token}`]);
    this.ws = ws;
    ws.onopen = () => {
      this.retry = 0;
      this.setStatus("open");
      const topics = [...this.handlers.keys()];
      if (topics.length) ws.send(JSON.stringify({ op: "subscribe", topics }));
    };
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data) as { topic: string; data: unknown };
      const exact = this.handlers.get(msg.topic);
      const wildcard = this.handlers.get(`${msg.topic.split(":")[0]}:*`);
      exact?.forEach((h) => h(msg.data, msg.topic));
      wildcard?.forEach((h) => h(msg.data, msg.topic));
    };
    ws.onclose = () => {
      this.setStatus("closed");
      if (this.stopped) return;
      const delay = Math.min(30000, 1000 * 2 ** this.retry++) * (0.75 + Math.random() * 0.5);
      this.timer = window.setTimeout(() => this.connect(), delay);
    };
  }

  subscribe(topic: string, handler: Handler): () => void {
    if (!this.handlers.has(topic)) {
      this.handlers.set(topic, new Set());
      if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify({ op: "subscribe", topics: [topic] }));
    }
    this.handlers.get(topic)!.add(handler);
    return () => {
      const set = this.handlers.get(topic);
      set?.delete(handler);
      if (set && set.size === 0) {
        this.handlers.delete(topic);
        if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify({ op: "unsubscribe", topics: [topic] }));
      }
    };
  }
}

export const realtime = new Realtime();
