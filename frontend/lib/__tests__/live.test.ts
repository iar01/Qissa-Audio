import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LiveConnection, type EventSourceLike, type LiveMessage } from "../live";

/** A stand-in for the browser's EventSource that the test drives by hand. */
class FakeSource implements EventSourceLike {
  readyState = 0;
  onopen: ((event: Event) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  closed = false;
  private listeners = new Map<string, ((event: MessageEvent<string>) => void)[]>();

  addEventListener(type: string, listener: (event: MessageEvent<string>) => void): void {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }

  close(): void {
    this.closed = true;
    this.readyState = 2;
  }

  emit(type: string, data: unknown): void {
    this.emitRaw(type, JSON.stringify(data));
  }

  emitRaw(type: string, data: string): void {
    for (const listener of this.listeners.get(type) ?? []) listener(new MessageEvent(type, { data }));
  }

  fail(closed: boolean): void {
    this.readyState = closed ? 2 : 0;
    this.onerror?.(new Event("error"));
  }
}

function setup() {
  const sources: FakeSource[] = [];
  const connection = new LiveConnection("/api/events", () => {
    const source = new FakeSource();
    sources.push(source);
    return source;
  });
  return { connection, sources };
}

const processed = {
  type: "upload.processed",
  upload_id: "u1",
  book_id: "river",
  chapter_number: 1,
  filename: "ch1.mp3",
  status: "active",
  review_id: null,
  match_type: null,
};

describe("LiveConnection", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("opens one stream for every user on the page", () => {
    const { connection, sources } = setup();
    connection.onMessage(() => {});
    connection.subscribeStatus(() => {});
    expect(sources).toHaveLength(1);
  });

  it("is live only when the server says its events flow", () => {
    const { connection, sources } = setup();
    connection.subscribeStatus(() => {});
    expect(connection.getStatus()).toBe("connecting");

    sources[0].emit("ready", { live: true });
    expect(connection.getStatus()).toBe("live");

    sources[0].emit("heartbeat", { live: false }); // the server lost Redis
    expect(connection.getStatus()).toBe("offline");
  });

  it("hands events to every handler", () => {
    const { connection, sources } = setup();
    const heard: LiveMessage[] = [];
    connection.onMessage((m) => heard.push(m));

    sources[0].emit("ready", { live: true });
    sources[0].emit("upload.processed", processed);

    expect(heard).toEqual([processed]);
  });

  it("asks pages to refetch after the stream comes back", () => {
    const { connection, sources } = setup();
    const heard: string[] = [];
    connection.onMessage((m) => heard.push(m.type));

    sources[0].emit("ready", { live: true });
    sources[0].fail(false); // the browser reconnects by itself
    expect(connection.getStatus()).toBe("connecting");
    sources[0].emit("ready", { live: true });

    expect(heard).toEqual(["resync"]);
  });

  it("reopens a closed stream with growing delays", () => {
    const { connection, sources } = setup();
    connection.subscribeStatus(() => {});

    sources[0].fail(true);
    expect(connection.getStatus()).toBe("offline");
    vi.advanceTimersByTime(1_000);
    expect(sources).toHaveLength(2);

    sources[1].fail(true);
    vi.advanceTimersByTime(1_000);
    expect(sources).toHaveLength(2); // waits 2 s the second time
    vi.advanceTimersByTime(1_000);
    expect(sources).toHaveLength(3);
  });

  it("closes the stream shortly after the last user leaves", () => {
    const { connection, sources } = setup();
    const release = connection.onMessage(() => {});
    release();
    expect(sources[0].closed).toBe(false); // a page change may bring a new user at once
    vi.advanceTimersByTime(1_000);
    expect(sources[0].closed).toBe(true);
  });

  it("ignores malformed event data", () => {
    const { connection, sources } = setup();
    const handler = vi.fn();
    connection.onMessage(handler);
    sources[0].emitRaw("upload.processed", "{not json");
    expect(handler).not.toHaveBeenCalled();
  });
});
