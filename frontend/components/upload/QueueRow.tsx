"use client";

import { ChevronDown, LoaderCircle, RotateCcw, TriangleAlert, X } from "lucide-react";
import { useState } from "react";
import { ExplainedBadge } from "@/components/ExplainedBadge";
import { InfoTip } from "@/components/InfoTip";
import { QualityMeter } from "@/components/QualityMeter";
import { StatusBadge } from "@/components/StatusBadge";
import { cn } from "@/lib/cn";
import { formatBytes, formatChapter, formatDuration, formatSampleRate } from "@/lib/format";
import type { QueueItem } from "@/lib/uploadQueue";
import { problemsFor, verdictFor } from "@/lib/verdict";
import { QUEUE_GRID } from "./queueGrid";
import { ResultDetails } from "./ResultDetails";

interface QueueRowProps {
  item: QueueItem;
  onCancel: (id: string) => void;
  onRetry: (id: string) => void;
  onRemove: (id: string) => void;
}

const iconButton =
  "inline-flex size-8 items-center justify-center text-ink-muted transition-colors hover:bg-paper-sunken hover:text-ink";

function RowStatus({ item }: { item: QueueItem }) {
  switch (item.state) {
    case "queued":
      return <StatusBadge tone="neutral" label="Waiting" />;
    case "uploading": {
      if (item.progress >= 1) {
        return (
          <span className="inline-flex items-center gap-1.5 text-xs text-ink-muted">
            <LoaderCircle aria-hidden className="size-3.5 animate-spin" />
            Analysing
          </span>
        );
      }
      const percent = Math.round(item.progress * 100);
      return (
        <span className="flex items-center gap-2">
          <progress
            value={item.progress}
            max={1}
            aria-label={`Uploading ${item.file.name}`}
            className="h-1 w-full min-w-16 appearance-none overflow-hidden bg-paper-sunken [&::-moz-progress-bar]:bg-ink [&::-webkit-progress-bar]:bg-paper-sunken [&::-webkit-progress-value]:bg-ink"
          />
          <span className="w-9 text-right font-mono text-xs text-ink-muted tabular-nums">{percent}%</span>
        </span>
      );
    }
    case "done":
      return item.result ? <ExplainedBadge {...verdictFor(item.result)} problems={problemsFor(item.result)} /> : null;
    case "failed":
      return <ExplainedBadge tone="fail" label="Failed" problems={item.error ? [item.error] : []} />;
    case "cancelled":
      return <StatusBadge tone="neutral" label="Cancelled" />;
    case "invalid":
      return <ExplainedBadge tone="neutral" label="Not accepted" problems={item.error ? [item.error] : []} />;
  }
}

export function QueueRow({ item, onCancel, onRetry, onRemove }: QueueRowProps) {
  const [open, setOpen] = useState(false);
  const { result } = item;
  const detailsId = `details-${item.id}`;
  const inFlight = item.state === "queued" || item.state === "uploading";
  const canRetry = item.state === "failed" || item.state === "cancelled";

  return (
    <li className="border-b border-rule">
      <div className={cn(QUEUE_GRID, "py-3")}>
        <span className="font-mono text-sm text-ink-muted tabular-nums">
          {formatChapter(result?.chapter_number ?? item.chapterNumber) || "--"}
        </span>

        <div className="min-w-0">
          <p className="truncate text-sm text-ink" title={item.chapterTitle ?? item.file.name}>
            {item.chapterTitle ?? item.file.name}
          </p>
          <p className="mt-0.5 truncate font-mono text-xs text-ink-faint" title={item.file.name}>
            {item.chapterTitle && `${item.file.name} · `}
            {formatBytes(item.file.size)}
            {result &&
              ` · ${result.quality.signals.bitrate_kbps} kbps ${result.quality.signals.bitrate_mode} · ${formatSampleRate(result.quality.signals.sample_rate_hz)}`}
          </p>
          {item.error && <p className="mt-1 text-xs text-fail">{item.error}</p>}
          <div className="mt-2 md:hidden">
            <RowStatus item={item} />
          </div>
        </div>

        <span className="hidden items-center gap-1.5 font-mono text-sm tabular-nums md:flex">
          {result ? (
            <>
              {formatDuration(result.duration.seconds)}
              {result.duration.is_outlier && (
                <InfoTip
                  icon={TriangleAlert}
                  label="Unusual length"
                  text={result.duration.outlier_reason ?? "This chapter's length is unusual."}
                  className="text-warn hover:bg-warn-soft"
                />
              )}
            </>
          ) : (
            <span className="text-ink-faint">--</span>
          )}
        </span>

        <span className="hidden md:block">
          {result ? <QualityMeter score={result.quality.score} /> : <span className="text-ink-faint">--</span>}
        </span>

        <span className="hidden md:block">
          <RowStatus item={item} />
        </span>

        <span className="flex justify-end gap-0.5">
          {result && (
            <button
              type="button"
              aria-expanded={open}
              aria-controls={detailsId}
              aria-label={open ? "Hide details" : "Show details"}
              onClick={() => setOpen((value) => !value)}
              className={iconButton}
            >
              <ChevronDown aria-hidden className={cn("size-4 transition-transform", open && "rotate-180")} />
            </button>
          )}
          {canRetry && (
            <button type="button" aria-label="Retry upload" onClick={() => onRetry(item.id)} className={iconButton}>
              <RotateCcw aria-hidden className="size-4" />
            </button>
          )}
          <button
            type="button"
            aria-label={inFlight ? "Cancel upload" : "Remove from list"}
            onClick={() => (inFlight ? onCancel(item.id) : onRemove(item.id))}
            className={iconButton}
          >
            <X aria-hidden className="size-4" />
          </button>
        </span>
      </div>

      {result && open && (
        <div id={detailsId} className="pb-5 md:pl-14">
          <ResultDetails result={result} />
        </div>
      )}
    </li>
  );
}
