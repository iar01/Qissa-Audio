"use client";

import { Tooltip } from "@/components/Tooltip";
import { LIVE_EVENTS_ENABLED } from "@/lib/api";
import { cn } from "@/lib/cn";
import type { LiveStatus } from "@/lib/live";
import { useLiveStatus } from "@/lib/useLive";
import { useReviewSummary } from "@/lib/useReviewSummary";

const COPY: Record<LiveStatus, { label: string; dot: string; text: string }> = {
  live: {
    label: "Live",
    dot: "bg-pass motion-safe:animate-live-pulse",
    text: "Connected. Results and decisions appear here the moment they are ready, in every open tab.",
  },
  connecting: {
    label: "Connecting",
    dot: "bg-warn",
    text: "Connecting to live updates. Pages still load normally.",
  },
  offline: {
    label: "Offline",
    dot: "bg-fail",
    text: "Live updates are unavailable, so pages check for changes every few seconds instead. Uploads still work.",
  },
};

/** Whether live updates are flowing, and how many uploads are still being checked. */
export function LiveIndicator() {
  const status = useLiveStatus();
  const summary = useReviewSummary();
  if (!LIVE_EVENTS_ENABLED) return null;

  const { label, dot, text } = COPY[status];
  const checking = summary?.processing ?? 0;
  return (
    <Tooltip
      placement="bottom"
      align="end"
      label={`${label}${checking ? `, ${checking} checking` : ""}`}
      content={
        <>
          {text}
          {checking > 0 && (
            <span className="mt-1 block">
              {checking === 1 ? "1 upload is" : `${checking} uploads are`} being compared with their book.
            </span>
          )}
        </>
      }
    >
      <span className="inline-flex items-center gap-2 text-xs text-ink-muted">
        <span aria-hidden className={cn("size-1.5 rounded-full", dot)} />
        <span className="hidden tracking-[0.08em] uppercase lg:inline">{label}</span>
        {checking > 0 && <span className="font-mono tabular-nums">{checking} checking</span>}
      </span>
    </Tooltip>
  );
}
