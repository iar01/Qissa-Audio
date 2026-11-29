"use client";

import { ChevronDown, ListMusic, LoaderCircle } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { ExplainedBadge } from "@/components/ExplainedBadge";
import { LoadError, Loading } from "@/components/LoadState";
import { QualityMeter } from "@/components/QualityMeter";
import { ComparePlayer } from "@/components/reviews/ComparePlayer";
import { ResultDetails } from "@/components/upload/ResultDetails";
import { fetchBooks, fetchFirstUploadPage, fetchUploads, historyKey, type HistoryQuery } from "@/lib/api";
import { cn } from "@/lib/cn";
import { formatChapter, formatDateTime, formatDuration } from "@/lib/format";
import type { HistoryStatus, UploadResult } from "@/lib/types";
import { useFetch } from "@/lib/useFetch";
import { useLiveRefresh } from "@/lib/useLive";
import { historyProblems, historyVerdict } from "@/lib/verdict";

const GRID =
  "grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 md:grid-cols-[10rem_minmax(0,1fr)_4.5rem_8rem_11rem_2rem]";

const STATUS_OPTIONS: { value: HistoryStatus; label: string }[] = [
  { value: "all", label: "All uploads" },
  { value: "processing", label: "Being checked" },
  { value: "active", label: "In a book" },
  { value: "pending_review", label: "Needs your choice" },
  { value: "duplicate", label: "Duplicates" },
  { value: "superseded", label: "Replaced" },
  { value: "rejected", label: "Not kept" },
];

const SELECT =
  "h-9 cursor-pointer border border-rule-strong bg-paper-raised px-2 text-sm text-ink hover:border-ink focus-visible:border-ink";

interface MorePages {
  key: string;
  items: UploadResult[];
  cursor: string | null;
}

export function HistoryList() {
  const [query, setQuery] = useState<HistoryQuery>({ bookId: "", status: "all" });
  const key = historyKey(query);
  const { data: firstPage, error, loading, reload, refresh } = useFetch(key, fetchFirstUploadPage);
  // New results and decisions change the newest rows, which are on the first page.
  useLiveRefresh(refresh);
  const { data: books } = useFetch("books", fetchBooks);

  // Pages fetched with "Load more", kept only while the filters stay the same.
  const [more, setMore] = useState<MorePages | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<string | null>(null);
  const extra = more?.key === key ? more : null;

  const items = [...(firstPage?.items ?? []), ...(extra?.items ?? [])];
  const nextCursor = extra ? extra.cursor : (firstPage?.next_cursor ?? null);

  const loadMore = async () => {
    if (!nextCursor) return;
    setLoadingMore(true);
    setMoreError(null);
    try {
      const page = await fetchUploads(query, nextCursor);
      setMore({ key, items: [...(extra?.items ?? []), ...page.items], cursor: page.next_cursor });
    } catch (err) {
      setMoreError(err instanceof Error ? err.message : "Could not load more uploads.");
    } finally {
      setLoadingMore(false);
    }
  };

  return (
    <div>
      <div className="flex flex-wrap items-end gap-4 border-b border-rule py-4">
        <label className="flex flex-col gap-1 text-xs tracking-[0.08em] text-ink-faint uppercase">
          Book
          <select
            value={query.bookId}
            onChange={(event) => setQuery({ ...query, bookId: event.currentTarget.value })}
            className={SELECT}
          >
            <option value="">All books</option>
            {books?.map((book) => (
              <option key={book.book_id} value={book.book_id}>
                {book.title ?? book.book_id}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs tracking-[0.08em] text-ink-faint uppercase">
          Status
          <select
            value={query.status}
            onChange={(event) => setQuery({ ...query, status: event.currentTarget.value as HistoryStatus })}
            className={SELECT}
          >
            {STATUS_OPTIONS.map(({ value, label }) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>

      {loading ? (
        <Loading label="Loading uploads" />
      ) : error ? (
        <LoadError message={error} onRetry={reload} />
      ) : items.length === 0 ? (
        <div className="flex items-start gap-3 py-10 text-sm text-ink-muted">
          <ListMusic aria-hidden className="mt-0.5 size-4 shrink-0" />
          <p className="max-w-xl leading-relaxed">
            {query.bookId || query.status !== "all" ? (
              "No uploads match these filters."
            ) : (
              <>
                No uploads yet. Files you check on the{" "}
                <Link href="/" className="text-ink underline decoration-rule-strong underline-offset-4">
                  Upload
                </Link>{" "}
                page are listed here, including duplicates and files that were not kept.
              </>
            )}
          </p>
        </div>
      ) : (
        <>
          <div
            aria-hidden
            className={`${GRID} hidden border-b border-rule py-2 text-xs tracking-[0.08em] text-ink-faint uppercase md:grid`}
          >
            <span>Uploaded</span>
            <span>File</span>
            <span>Length</span>
            <span>Quality</span>
            <span>Status</span>
            <span />
          </div>
          <ul>
            {items.map((item) => (
              <HistoryRow key={item.upload_id} item={item} />
            ))}
          </ul>
          {moreError && <p className="mt-4 text-sm text-fail">{moreError}</p>}
          {nextCursor && (
            <button
              type="button"
              onClick={() => void loadMore()}
              disabled={loadingMore}
              className="mt-6 inline-flex items-center gap-2 border border-rule-strong px-4 py-2 text-sm text-ink transition-colors hover:border-ink disabled:cursor-wait disabled:opacity-60"
            >
              {loadingMore && <LoaderCircle aria-hidden className="size-4 animate-spin" />}
              Load more
            </button>
          )}
        </>
      )}
    </div>
  );
}

function HistoryRow({ item }: { item: UploadResult }) {
  const [open, setOpen] = useState(false);
  const verdict = historyVerdict(item);
  const detailsId = `history-${item.upload_id}`;
  const where = [
    item.book_title ?? item.book_id,
    item.chapter_number == null ? null : `Chapter ${formatChapter(item.chapter_number)}`,
  ]
    .filter(Boolean)
    .join(" / ");

  return (
    <li className="border-b border-rule">
      <div className={cn(GRID, "py-3")}>
        <span className="hidden text-sm text-ink-muted md:block">{formatDateTime(item.uploaded_at)}</span>
        <span className="min-w-0">
          <span className="block truncate text-sm text-ink" title={item.filename}>
            {item.chapter_title ?? item.filename}
          </span>
          <span className="block truncate font-mono text-xs text-ink-faint">
            {[item.chapter_title && item.filename, where || "No book"].filter(Boolean).join(" / ")}
          </span>
          <span className="mt-2 block md:hidden">
            <ExplainedBadge tone={verdict.tone} label={verdict.label} problems={historyProblems(item)} />
          </span>
        </span>
        <span className="hidden font-mono text-sm tabular-nums md:block">{formatDuration(item.duration.seconds)}</span>
        <span className="hidden md:block">
          <QualityMeter score={item.quality.score} />
        </span>
        <span className="hidden md:block">
          <ExplainedBadge tone={verdict.tone} label={verdict.label} problems={historyProblems(item)} />
        </span>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={detailsId}
          aria-label={open ? "Hide details" : "Show details"}
          onClick={() => setOpen((value) => !value)}
          className="inline-flex size-8 items-center justify-center justify-self-end text-ink-muted transition-colors hover:bg-paper-sunken hover:text-ink"
        >
          <ChevronDown aria-hidden className={cn("size-4 transition-transform", open && "rotate-180")} />
        </button>
      </div>
      {open && (
        <div id={detailsId} className="space-y-5 pb-5">
          <div className="max-w-md">
            <ComparePlayer
              src={`/api/uploads/${item.upload_id}/audio`}
              durationS={item.duration.seconds}
              label={item.filename}
            />
          </div>
          <ResultDetails result={item} />
          {item.book_id && (
            <Link
              href={`/books/${item.book_id}`}
              className="inline-block text-sm text-ink underline decoration-rule-strong underline-offset-4"
            >
              Open {item.book_title ?? item.book_id}
            </Link>
          )}
        </div>
      )}
    </li>
  );
}
