"use client";

import { LoaderCircle, Mic, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { fetchBookRecordings } from "@/lib/api";
import { formatChapter, formatDateTime, formatDuration } from "@/lib/format";
import { useFetch } from "@/lib/useFetch";
import { useLiveRefresh } from "@/lib/useLive";

/** Recordings of this book that are not chapters yet: still open, being saved, or failed. */
export function UnfinishedRecordings({ bookId }: { bookId: string }) {
  const { data, refresh } = useFetch(bookId, fetchBookRecordings, { keepPrevious: true });
  useLiveRefresh(refresh, (message) => message.type === "resync" || message.book_id === bookId);
  if (!data || data.length === 0) return null;

  return (
    <section aria-labelledby="unfinished-recordings" className="mt-10 border border-rule">
      <h2 id="unfinished-recordings" className="border-b border-rule bg-paper-raised px-5 py-3 text-sm font-medium">
        Unfinished recordings
      </h2>
      <ul>
        {data.map((recording) => {
          const href = `/books/${encodeURIComponent(bookId)}/record?recording=${recording.recording_id}`;
          return (
            <li
              key={recording.recording_id}
              className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b border-rule px-5 py-3 last:border-b-0"
            >
              <span className="font-mono text-sm text-ink-faint">
                {recording.chapter_number ? formatChapter(recording.chapter_number) : "--"}
              </span>
              <span className="min-w-0 flex-1 text-sm">
                <span className="text-ink">{recording.chapter_title || "Untitled chapter"}</span>
                <span className="ml-3 text-ink-muted">
                  Saved up to{" "}
                  <span className="font-mono tabular-nums">{formatDuration(recording.checkpoint_seconds)}</span>,
                  started {formatDateTime(recording.created_at)}
                  {recording.has_gaps && (
                    <span className="ml-2 text-warn">A part is missing. Open it to keep the rest.</span>
                  )}
                </span>
              </span>
              {recording.status === "finishing" ? (
                <span className="inline-flex items-center gap-2 text-sm text-ink-muted">
                  <LoaderCircle aria-hidden className="size-4 animate-spin" />
                  Making the MP3
                </span>
              ) : recording.status === "failed" ? (
                <Link
                  href={href}
                  className="inline-flex items-center gap-2 text-sm text-fail underline underline-offset-4"
                >
                  <TriangleAlert aria-hidden className="size-4" />
                  Could not be saved. Open it
                </Link>
              ) : (
                <Link
                  href={href}
                  className="inline-flex h-9 items-center gap-2 border border-rule-strong px-3 text-sm text-ink hover:border-ink"
                >
                  <Mic aria-hidden className="size-4" />
                  Continue
                </Link>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
