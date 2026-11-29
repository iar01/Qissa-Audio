"use client";

import { ChevronRight, CircleCheck, GitCompareArrows, Star } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { LoadError, Loading } from "@/components/LoadState";
import { fetchReviews, type ReviewFilter } from "@/lib/api";
import { cn } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import { useFetch } from "@/lib/useFetch";
import { useLiveRefresh } from "@/lib/useLive";
import { DECISION_LABELS, KEEP_LABELS, reasonLabel, reviewSubject } from "./reviewText";

const GRID =
  "grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-6 md:grid-cols-[minmax(0,1fr)_9rem_11rem_11rem_1rem]";

const FILTERS: { value: ReviewFilter; label: string }[] = [
  { value: "open", label: "Waiting" },
  { value: "resolved", label: "Decided" },
];

export function ReviewList() {
  const [filter, setFilter] = useState<ReviewFilter>("open");
  const { data: reviews, error, loading, reload, refresh } = useFetch(filter, fetchReviews);
  useLiveRefresh(
    refresh,
    (message) =>
      message.type === "review.resolved" || (message.type === "upload.processed" && message.review_id != null),
  );

  return (
    <div>
      <div className="flex gap-6 border-b border-rule text-sm">
        {FILTERS.map(({ value, label }) => (
          <button
            key={value}
            type="button"
            aria-pressed={filter === value}
            onClick={() => setFilter(value)}
            className={cn(
              "relative py-3 text-ink-muted transition-colors hover:text-ink",
              filter === value &&
                "text-ink after:absolute after:inset-x-0 after:-bottom-px after:h-0.5 after:bg-accent",
            )}
          >
            {label}
          </button>
        ))}
      </div>

      {loading ? (
        <Loading label="Loading reviews" />
      ) : error ? (
        <LoadError message={error} onRetry={reload} />
      ) : !reviews || reviews.length === 0 ? (
        <div className="flex items-start gap-3 py-10 text-sm text-ink-muted">
          {filter === "open" ? (
            <CircleCheck aria-hidden className="mt-0.5 size-4 shrink-0 text-pass" />
          ) : (
            <GitCompareArrows aria-hidden className="mt-0.5 size-4 shrink-0" />
          )}
          <p className="max-w-xl leading-relaxed">
            {filter === "open"
              ? "Nothing to decide. When a new upload claims a chapter that already has a file, it will wait here for your choice."
              : "No decisions yet."}
          </p>
        </div>
      ) : (
        <>
          <div
            aria-hidden
            className={`${GRID} hidden border-b border-rule py-2 text-xs tracking-[0.08em] text-ink-faint uppercase md:grid`}
          >
            <span>Chapter</span>
            <span>Why</span>
            <span>{filter === "open" ? "Suggested" : "Decision"}</span>
            <span>{filter === "open" ? "Uploaded" : "Decided"}</span>
            <span />
          </div>
          <ul>
            {reviews.map((review) => (
              <li key={review.review_id} className="border-b border-rule">
                <Link
                  href={`/reviews/${review.review_id}`}
                  className={`${GRID} group py-4 transition-colors hover:bg-paper-raised`}
                >
                  <span className="min-w-0">
                    <span className="block truncate font-serif text-lg leading-snug text-ink">
                      {reviewSubject(review)}
                    </span>
                    <span className="block truncate font-mono text-xs text-ink-faint">
                      {review.new.filename} against {review.existing.filename}
                    </span>
                  </span>
                  <span className="hidden text-sm text-ink-muted md:block">{reasonLabel(review)}</span>
                  <span className="hidden items-center gap-1.5 text-sm md:flex">
                    {review.decision ? (
                      DECISION_LABELS[review.decision]
                    ) : (
                      <>
                        <Star aria-hidden className="size-3.5 text-accent" />
                        {KEEP_LABELS[review.recommended_keep]}
                      </>
                    )}
                  </span>
                  <span className="hidden text-sm text-ink-muted md:block">
                    {formatDateTime(review.resolved_at ?? review.new.uploaded_at)}
                  </span>
                  <ChevronRight
                    aria-hidden
                    className="size-4 text-ink-faint transition-transform group-hover:translate-x-0.5 group-hover:text-ink"
                  />
                </Link>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
