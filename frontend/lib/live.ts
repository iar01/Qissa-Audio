/**
 * One live connection to GET /api/events (Server-Sent Events), shared by every
 * component on the page. Plain TypeScript with no React, so it can be tested
 * with a fake EventSource. React reads it through lib/useLive.ts.
 *
 * Status:
 * - "connecting": opening the stream, or the browser is reconnecting.
 * - "live": the server is up and its Redis subscription works; events arrive.
 * - "offline": the stream is down, or the server has no Redis. Pages fall back
 *   to polling, so nothing is missed, only slower.
 *
 * Events are hints. After any gap in the stream a "resync" is emitted so pages
 * refetch what they show instead of trusting that they heard everything.
 */
import type { LiveEvent, LiveEventType } from "./types";

export type LiveStatus = "connecting" | "live" | "offline";
export type LiveMessage = LiveEvent | { type: "resync" };

/** The part of the browser's EventSource that this module uses. */
export interface EventSourceLike {
  readonly readyState: number;
  onopen: ((event: Event) => void) | null;
  onerror: ((event: Event) => void) | null;
  addEventListener(type: string, listener: (event: MessageEvent<string>) => void): void;
  close(): void;
}

const CLOSED = 2;
const EVENT_TYPES: LiveEventType[] = [
  "upload.processed",
  "review.resolved",
  "book.changed",
  "recording.finished",
  "recording.failed",
  "delivery.changed",
];
const MAX_RETRY_MS = 30_000;

type Listener = () => void;
type Handler = (message: LiveMessage) => void;

export class LiveConnection {
  private source: EventSourceLike | null = null;
  private status: LiveStatus = "connecting";
  private readonly statusListeners = new Set<Listener>();
  private readonly handlers = new Set<Handler>();
  private users = 0;
  private retryMs = 1_000;
  private retryTimer: ReturnType<typeof setTimeout> | null = null;
  private closeTimer: ReturnType<typeof setTimeout> | null = null;
  /** True once the stream has delivered events, so a later reconnect means a gap. */
  private hadStream = false;

  constructor(
    private readonly url: string,
    private readonly create: (url: string) => EventSourceLike,
  ) {}

  getStatus = (): LiveStatus => this.status;

  subscribeStatus = (listener: Listener): (() => void) => {
    this.statusListeners.add(listener);
    const release = this.retain();
    return () => {
      this.statusListeners.delete(listener);
      release();
    };
  };

  /** Calls `handler` for every event, and with { type: "resync" } after a gap. */
  onMessage(handler: Handler): () => void {
    this.handlers.add(handler);
    const release = this.retain();
    return () => {
      this.handlers.delete(handler);
      release();
    };
  }

  /** The stream stays open while anything on the page uses it. */
  private retain(): () => void {
    this.users += 1;
    if (this.closeTimer) {
      clearTimeout(this.closeTimer);
      this.closeTimer = null;
    }
    if (!this.source && !this.retryTimer) this.open();
    let released = false;
    return () => {
      if (released) return;
      released = true;
      this.users -= 1;
      // Wait a moment: navigating between pages unmounts one user just before the next mounts.
      if (this.users === 0) this.closeTimer = setTimeout(() => this.shutdown(), 1_000);
    };
  }

  private open(): void {
    this.retryTimer = null;
    const source = this.create(this.url);
    this.source = source;

    const onLiveFlag = (event: MessageEvent<string>) => {
      const live = parse<{ live?: boolean }>(event.data)?.live === true;
      this.setStatus(live ? "live" : "offline");
    };
    source.addEventListener("ready", (event) => {
      this.retryMs = 1_000;
      onLiveFlag(event);
      if (this.hadStream) this.emit({ type: "resync" });
      this.hadStream = true;
    });
    source.addEventListener("heartbeat", onLiveFlag);
    for (const type of EVENT_TYPES) {
      source.addEventListener(type, (event) => {
        const message = parse<LiveEvent>(event.data);
        if (message) this.emit(message);
      });
    }

    source.onerror = () => {
      if (source.readyState === CLOSED) {
        // The browser gave up (for example the server answered 503). Retry with backoff.
        source.close();
        this.source = null;
        this.setStatus("offline");
        this.retryTimer = setTimeout(() => this.open(), this.retryMs);
        this.retryMs = Math.min(this.retryMs * 2, MAX_RETRY_MS);
      } else {
        // The browser reconnects by itself, using the server's retry hint.
        this.setStatus("connecting");
      }
    };
  }

  private shutdown(): void {
    this.closeTimer = null;
    if (this.retryTimer) clearTimeout(this.retryTimer);
    this.retryTimer = null;
    this.source?.close();
    this.source = null;
    this.hadStream = false;
    this.setStatus("connecting");
  }

  private emit(message: LiveMessage): void {
    for (const handler of this.handlers) handler(message);
  }

  private setStatus(status: LiveStatus): void {
    if (status === this.status) return;
    this.status = status;
    for (const listener of this.statusListeners) listener();
  }
}

function parse<T>(data: string): T | null {
  try {
    return JSON.parse(data) as T;
  } catch {
    return null;
  }
}
