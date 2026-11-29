"use client";

import { useSyncExternalStore } from "react";
import { fetchReviewSummary } from "./api";
import type { ReviewSummary } from "./types";
import { useLiveRefresh } from "./useLive";

// One copy for the whole page: the header badge and the live indicator share it.
let summary: ReviewSummary | undefined;
let inFlight: Promise<void> | null = null;
const listeners = new Set<() => void>();

function load(): void {
  if (inFlight) return; // several components asking at once share one request
  inFlight = fetchReviewSummary()
    .then((next) => {
      summary = next;
      for (const listener of listeners) listener();
    })
    .catch(() => {}) // keep the last numbers; the next event or poll tries again
    .finally(() => {
      inFlight = null;
    });
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  if (listeners.size === 1) load();
  return () => {
    listeners.delete(listener);
  };
}

const getSummary = () => summary;
const getServerSummary = (): ReviewSummary | undefined => undefined;

/** Open decisions and uploads still being checked, kept current by live events. */
export function useReviewSummary(): ReviewSummary | undefined {
  useLiveRefresh(load, undefined, { delayMs: 300, pollMs: 20_000 });
  return useSyncExternalStore(subscribe, getSummary, getServerSummary);
}
