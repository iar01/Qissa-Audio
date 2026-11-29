"use client";

import Link from "next/link";
import { cn } from "@/lib/cn";
import { isChecking, isUnsettled, type QueueItem } from "@/lib/uploadQueue";
import { QUEUE_GRID } from "./queueGrid";
import { QueueRow } from "./QueueRow";

interface UploadQueueListProps {
  items: QueueItem[];
  onCancel: (id: string) => void;
  onRetry: (id: string) => void;
  onRemove: (id: string) => void;
  onClearFinished: () => void;
}

function summary(items: QueueItem[]): string {
  const uploading = items.filter((i) => i.state === "uploading").length;
  const waiting = items.filter((i) => i.state === "queued").length;
  const checking = items.filter(isChecking).length;
  const checked = items.filter((i) => i.state === "done").length - checking;
  const parts = [];
  if (uploading) parts.push(`${uploading} uploading`);
  if (waiting) parts.push(`${waiting} waiting`);
  if (checking) parts.push(`${checking} checking`);
  if (checked) parts.push(`${checked} checked`);
  return parts.join(" · ");
}

export function UploadQueueList({ items, onCancel, onRetry, onRemove, onClearFinished }: UploadQueueListProps) {
  const hasFinished = items.some((i) => !isUnsettled(i));

  return (
    <section aria-labelledby="queue-heading" className="mt-12">
      <div className="flex items-baseline justify-between gap-4 border-b-2 border-ink pb-2">
        <div className="flex items-baseline gap-3">
          <h2 id="queue-heading" className="font-serif text-xl">
            This session
          </h2>
          <p className="text-sm text-ink-muted" aria-live="polite">
            {summary(items)}
          </p>
        </div>
        {hasFinished && (
          <button
            type="button"
            onClick={onClearFinished}
            className="text-sm text-ink-muted underline decoration-rule-strong underline-offset-4 transition-colors hover:text-ink hover:decoration-ink"
          >
            Clear finished
          </button>
        )}
      </div>

      {items.length === 0 ? (
        <p className="py-10 text-sm text-ink-muted">
          Nothing uploaded in this session yet. Earlier uploads are in{" "}
          <Link href="/uploads" className="text-ink underline decoration-rule-strong underline-offset-4">
            History
          </Link>
          .
        </p>
      ) : (
        <>
          <div
            aria-hidden
            className={cn(
              QUEUE_GRID,
              "hidden border-b border-rule py-2 text-xs tracking-[0.08em] text-ink-faint uppercase md:grid",
            )}
          >
            <span>Ch.</span>
            <span>Chapter</span>
            <span>Length</span>
            <span>Quality</span>
            <span>Status</span>
            <span />
          </div>
          <ol>
            {items.map((item) => (
              <QueueRow key={item.id} item={item} onCancel={onCancel} onRetry={onRetry} onRemove={onRemove} />
            ))}
          </ol>
        </>
      )}
    </section>
  );
}
