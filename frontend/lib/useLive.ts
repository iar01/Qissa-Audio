"use client";

import { useEffect, useEffectEvent, useSyncExternalStore } from "react";
import { EVENTS_URL, LIVE_EVENTS_ENABLED } from "./api";
import { LiveConnection, type LiveMessage, type LiveStatus } from "./live";

let shared: LiveConnection | null = null;

/** The page's one connection, created on first use in the browser. Null with the mock backend. */
function connection(): LiveConnection | null {
  if (typeof window === "undefined" || !LIVE_EVENTS_ENABLED) return null;
  shared ??= new LiveConnection(EVENTS_URL, (url) => new EventSource(url));
  return shared;
}

const noop = () => () => {};
const offline = (): LiveStatus => "offline";
const connecting = (): LiveStatus => "connecting";

export function useLiveStatus(): LiveStatus {
  const live = connection();
  return useSyncExternalStore(live ? live.subscribeStatus : noop, live ? live.getStatus : offline, connecting);
}

/** Calls `handler` for each live event (and "resync" after a gap) while mounted. */
export function useLiveMessages(handler: (message: LiveMessage) => void): void {
  const onMessage = useEffectEvent(handler);
  useEffect(() => connection()?.onMessage((message) => onMessage(message)), []);
}

/**
 * Keeps a view current: calls `refresh` shortly after any matching event (one
 * call for a burst of events), after a gap in the stream, and every
 * `pollMs` while the stream is not live.
 */
export function useLiveRefresh(
  refresh: () => void,
  matches: (message: LiveMessage) => boolean = () => true,
  { delayMs = 400, pollMs = 15_000 }: { delayMs?: number; pollMs?: number } = {},
): LiveStatus {
  const status = useLiveStatus();
  const doRefresh = useEffectEvent(refresh);
  const isMatch = useEffectEvent(matches);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | null = null;
    const release = connection()?.onMessage((message) => {
      if (message.type !== "resync" && !isMatch(message)) return;
      if (timer) return; // a refresh is already on its way
      timer = setTimeout(() => {
        timer = null;
        doRefresh();
      }, delayMs);
    });
    return () => {
      release?.();
      if (timer) clearTimeout(timer);
    };
  }, [delayMs]);

  useEffect(() => {
    if (status === "live" || status === "connecting") return;
    const interval = setInterval(() => doRefresh(), pollMs);
    return () => clearInterval(interval);
  }, [status, pollMs]);

  return status;
}
