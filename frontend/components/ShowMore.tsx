"use client";

import { ChevronDown, LoaderCircle } from "lucide-react";

interface ShowMoreProps {
  shown: number;
  total: number;
  /** True while the next page is on its way. */
  busy: boolean;
  onMore: () => void;
  /** What is listed, e.g. "books". */
  noun: string;
}

/** "Showing 50 of 312" and a button for the next page, under a long list. */
export function ShowMore({ shown, total, busy, onMore, noun }: ShowMoreProps) {
  if (total <= shown && !busy) return null;
  return (
    <div className="flex items-center justify-between gap-4 py-4 text-sm text-ink-muted">
      <span className="font-mono tabular-nums">
        Showing {shown} of {total} {noun}
      </span>
      <button
        type="button"
        onClick={onMore}
        disabled={busy}
        className="inline-flex items-center gap-1.5 border border-rule-strong px-3 py-1.5 text-ink transition-colors hover:border-ink disabled:opacity-50"
      >
        {busy ? (
          <LoaderCircle aria-hidden className="size-4 animate-spin" />
        ) : (
          <ChevronDown aria-hidden className="size-4" />
        )}
        Show more
      </button>
    </div>
  );
}
