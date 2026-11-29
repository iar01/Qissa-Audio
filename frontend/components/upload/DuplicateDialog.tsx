"use client";

import { ArrowRight, CopyX, Plus, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { formatChapter, formatDateTime } from "@/lib/format";
import type { QueueItem } from "@/lib/uploadQueue";
import type { UploadResult } from "@/lib/types";
import { originalName } from "@/lib/matchName";

/** An upload whose chapter is already in the book, as a copy or as another version. */
function isFlagged(item: QueueItem): item is QueueItem & { result: UploadResult } {
  const result = item.result;
  return !!result && (result.duplicate.is_duplicate || result.review.required);
}

/**
 * Opens as soon as an upload turns out to be a chapter that already exists: an exact copy
 * (known when the upload finishes) or a match found by the background check a moment later.
 * Files that arrive while it is open join the same dialog. Closing it dismisses them.
 */
/** An exact copy of audio that is in a different book: it can be added to this one too. */
function fromOtherBook(item: QueueItem & { result: UploadResult }): boolean {
  const { duplicate } = item.result;
  return (
    duplicate.is_duplicate &&
    !!item.bookId &&
    !!duplicate.original_book_id &&
    duplicate.original_book_id !== item.bookId
  );
}

interface DuplicateDialogProps {
  items: QueueItem[];
  /** Sends the file again, to add it to this book although another book has the same audio. */
  onAddAnyway: (id: string) => void;
}

export function DuplicateDialog({ items, onAddAnyway }: DuplicateDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [dismissed, setDismissed] = useState<ReadonlySet<string>>(() => new Set());
  const pending = items.filter(isFlagged).filter((item) => !dismissed.has(item.id));
  const open = pending.length > 0;

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  const dismiss = () => setDismissed((current) => new Set([...current, ...pending.map((item) => item.id)]));

  const copies = pending.filter((item) => item.result.duplicate.is_duplicate).length;
  const choices = pending.filter((item) => item.result.review.required);
  const heading =
    pending.length === 1
      ? copies === 1
        ? "This chapter is a duplicate"
        : "This chapter already exists"
      : `${pending.length} chapters already exist`;

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="duplicate-dialog-heading"
      onClose={dismiss}
      className="m-auto w-[min(36rem,calc(100vw-2rem))] border border-ink bg-paper p-0 text-ink backdrop:bg-ink/40"
    >
      <div className="flex items-start gap-4 border-b border-rule px-6 pt-6 pb-4">
        <span className="flex size-10 shrink-0 items-center justify-center bg-warn-soft text-warn">
          <CopyX aria-hidden className="size-5" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 id="duplicate-dialog-heading" className="font-serif text-2xl leading-tight">
            {heading}
          </h2>
          <p className="mt-1 text-sm text-ink-muted">
            {choices.length > 0
              ? "Nothing was replaced. The book keeps its current file until you choose."
              : "Nothing new was stored. The book is unchanged."}
          </p>
        </div>
        <button
          type="button"
          onClick={dismiss}
          aria-label="Close"
          className="inline-flex size-8 items-center justify-center text-ink-muted hover:bg-paper-sunken hover:text-ink"
        >
          <X aria-hidden className="size-4" />
        </button>
      </div>

      <ul className="max-h-[50vh] overflow-y-auto px-6">
        {pending.map((item) => (
          <li key={item.id} className="border-b border-rule py-4 last:border-b-0">
            <p className="text-sm font-medium">
              {item.result.chapter_number != null && (
                <span className="mr-2 font-mono text-ink-faint">{formatChapter(item.result.chapter_number)}</span>
              )}
              {item.result.chapter_title || item.result.filename}
            </p>
            <p className="mt-1 text-sm leading-relaxed text-ink-muted">{explain(item.result, item.bookId)}</p>
            {fromOtherBook(item) && (
              <button
                type="button"
                onClick={() => {
                  setDismissed((current) => new Set([...current, item.id]));
                  onAddAnyway(item.id);
                }}
                className="mt-2 inline-flex items-center gap-1.5 text-sm text-ink underline decoration-rule-strong underline-offset-4 hover:decoration-ink"
              >
                <Plus aria-hidden className="size-3.5" />
                Add it to this book too
              </button>
            )}
            {item.result.review.review_id && (
              <Link
                href={`/reviews/${item.result.review.review_id}`}
                className="mt-2 inline-flex items-center gap-1 text-sm text-ink underline decoration-rule-strong underline-offset-4 hover:decoration-ink"
              >
                Compare and choose which to keep
                <ArrowRight aria-hidden className="size-3.5" />
              </Link>
            )}
          </li>
        ))}
      </ul>

      <div className="flex flex-wrap justify-end gap-2 border-t border-rule bg-paper-raised px-6 py-4">
        {choices.length > 1 && (
          <Link
            href="/reviews"
            className="inline-flex h-10 items-center gap-2 border border-rule-strong px-4 text-sm text-ink hover:border-ink"
          >
            Open all {choices.length} reviews
          </Link>
        )}
        <button
          type="button"
          onClick={dismiss}
          className="inline-flex h-10 items-center bg-ink px-4 text-sm font-medium text-paper transition-colors hover:bg-accent"
        >
          Got it
        </button>
      </div>
    </dialog>
  );
}

function explain(result: UploadResult, bookId: string | undefined): string {
  const { duplicate, review } = result;
  const original = originalName(duplicate);
  const when = duplicate.original_uploaded_at ? `, uploaded ${formatDateTime(duplicate.original_uploaded_at)}` : "";
  if (duplicate.is_duplicate && bookId && duplicate.original_book_id && duplicate.original_book_id !== bookId) {
    const book = duplicate.original_book_title ?? duplicate.original_book_id;
    return `The same audio is already ${original} of ${book}${when}, so it was not added here. That is usually the wrong file. If this book really shares it (an omnibus edition, the same credits), add it anyway: the file is stored once.`;
  }
  if (duplicate.is_duplicate) {
    return `The same audio as ${original}${when}. It was not added again.`;
  }
  const percent = Math.round((duplicate.similarity ?? 0) * 100);
  if (duplicate.match_type === "retake") {
    return `Possibly the same text as ${original}${when}, read again in a new recording (score ${percent} out of 100; this check is experimental). It waits for you to listen to both and choose which reading stays.`;
  }
  if (duplicate.match_type === "partial") {
    return `A revised version of ${original}${when}: ${percent}% of the audio is the same. It waits for you to choose which version stays.`;
  }
  if (duplicate.match_type === "near") {
    return `The same recording as ${original}${when}, re-exported or re-encoded. It waits for you to choose which file stays.`;
  }
  if (review.reason === "chapter_slot_taken") {
    return `Chapter ${result.chapter_number ?? ""} of this book already has a different file. The new one waits for you to choose which stays.`;
  }
  return "This chapter is already in the book. It waits for you to choose which file stays.";
}
