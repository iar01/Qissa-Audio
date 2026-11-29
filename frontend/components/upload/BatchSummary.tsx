"use client";

import { ArrowRight, BookOpen, RotateCcw } from "lucide-react";
import Link from "next/link";
import { batchHeadline, formatElapsed, type BatchStats } from "@/lib/batch";
import { cn } from "@/lib/cn";

interface BatchSummaryProps {
  stats: BatchStats;
  onRetryFailed: () => void;
}

interface Figure {
  label: string;
  value: number;
  tone: "pass" | "warn" | "fail" | "neutral";
  always?: boolean;
}

const FIGURE_TONES = {
  pass: "text-pass",
  warn: "text-warn",
  fail: "text-fail",
  neutral: "text-ink",
} as const;

/**
 * The state of everything uploaded in this session: overall progress while
 * files are moving, then what came out of it and what to do next.
 */
export function BatchSummary({ stats, onRetryFailed }: BatchSummaryProps) {
  if (stats.total === 0) return null;

  const moving = stats.waiting + stats.uploading;
  const percent = Math.round(stats.progress * 100);
  const headline = batchHeadline(stats);
  const reviewHref = stats.reviewIds.length === 1 ? `/reviews/${stats.reviewIds[0]}` : "/reviews";
  const bookHref = stats.bookIds.length === 1 ? `/books/${stats.bookIds[0]}` : "/books";

  const all: Figure[] = [
    { label: "Ready", value: stats.ready, tone: "pass", always: true },
    { label: "Need your choice", value: stats.needsChoice, tone: "warn", always: true },
    { label: "Below retail spec", value: stats.belowSpec, tone: "fail" },
    { label: "Unusual length", value: stats.unusualLength, tone: "warn" },
    { label: "Duplicates", value: stats.duplicates, tone: "neutral" },
    { label: "Failed", value: stats.failed + stats.notAccepted, tone: "fail" },
  ];
  const figures = all.filter((f) => f.always || f.value > 0);

  return (
    <section aria-labelledby="batch-heading" className="mt-12 border border-rule bg-paper-raised">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 px-5 pt-4">
        <h2 id="batch-heading" className="font-serif text-xl">
          {stats.settled ? headline.title : `Checking ${stats.total} ${stats.total === 1 ? "chapter" : "chapters"}`}
        </h2>
        <p className="font-mono text-xs text-ink-muted tabular-nums" aria-live="polite">
          {stats.settled
            ? stats.elapsedMs != null && `Finished in ${formatElapsed(stats.elapsedMs)}`
            : [
                moving > 0 && `${moving} uploading or waiting`,
                stats.checking > 0 && `${stats.checking} comparing with the book`,
                `${percent}%`,
              ]
                .filter(Boolean)
                .join(" · ")}
        </p>
      </div>

      <progress
        value={stats.progress}
        max={1}
        aria-label="Progress of this batch"
        className={cn(
          "mt-3 block h-0.5 w-full appearance-none overflow-hidden bg-paper-sunken [&::-webkit-progress-bar]:bg-paper-sunken",
          stats.settled && headline.tone === "pass"
            ? "[&::-moz-progress-bar]:bg-pass [&::-webkit-progress-value]:bg-pass"
            : stats.settled
              ? "[&::-moz-progress-bar]:bg-ink [&::-webkit-progress-value]:bg-ink"
              : "[&::-moz-progress-bar]:bg-accent [&::-webkit-progress-value]:bg-accent [&::-webkit-progress-value]:transition-[width] [&::-webkit-progress-value]:duration-500",
        )}
      />

      <dl className="grid grid-cols-2 divide-rule sm:flex sm:divide-x">
        {figures.map(({ label, value, tone }) => (
          <div key={label} className="px-5 py-4 sm:min-w-32">
            <dt className="text-xs tracking-[0.08em] text-ink-faint uppercase">{label}</dt>
            <dd
              className={cn(
                "mt-1 font-serif text-3xl leading-none tabular-nums",
                value > 0 ? FIGURE_TONES[tone] : "text-ink-faint",
              )}
            >
              {value}
            </dd>
          </div>
        ))}
      </dl>

      {stats.settled && (
        <div className="flex flex-wrap items-center gap-x-5 gap-y-3 border-t border-rule px-5 py-3">
          <p className="mr-auto text-sm text-ink-muted">{headline.body}</p>
          {stats.failed > 0 && (
            <button
              type="button"
              onClick={onRetryFailed}
              className="inline-flex items-center gap-1.5 text-sm text-ink underline decoration-rule-strong underline-offset-4 hover:decoration-ink"
            >
              <RotateCcw aria-hidden className="size-4" />
              Retry {stats.failed === 1 ? "the failed upload" : `${stats.failed} failed uploads`}
            </button>
          )}
          {stats.bookIds.length > 0 && (
            <Link
              href={bookHref}
              className="inline-flex items-center gap-1.5 text-sm text-ink underline decoration-rule-strong underline-offset-4 hover:decoration-ink"
            >
              <BookOpen aria-hidden className="size-4" />
              {stats.bookIds.length === 1 ? "Open the book" : "Open books"}
            </Link>
          )}
          {stats.reviewIds.length > 0 && (
            <Link
              href={reviewHref}
              className="inline-flex items-center gap-1.5 bg-accent px-3 py-1.5 text-sm font-medium text-paper transition-colors hover:bg-accent-hover"
            >
              {stats.reviewIds.length === 1 ? "Make the choice" : `Make ${stats.reviewIds.length} choices`}
              <ArrowRight aria-hidden className="size-4" />
            </Link>
          )}
        </div>
      )}
    </section>
  );
}
