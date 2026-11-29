"use client";

import { Download, LoaderCircle, TriangleAlert } from "lucide-react";
import { useEffect, useRef } from "react";
import { formatChapter } from "@/lib/format";
import type { ReadinessCheck } from "@/lib/types";

interface DownloadWarningProps {
  open: boolean;
  retailerName: string;
  failing: ReadinessCheck[];
  /** Makes the package despite the issues and starts the download. */
  onDownload: () => void;
  /** The package is being made. */
  busy: boolean;
  onClose: () => void;
}

/** Before downloading a package that fails checks: what fails and why the retailer may reject it. */
export function DownloadWarning({ open, retailerName, failing, onDownload, busy, onClose }: DownloadWarningProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="download-warning-title"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      className="m-auto max-h-[calc(100vh-4rem)] w-[min(36rem,calc(100vw-2rem))] border border-ink bg-paper p-0 text-ink backdrop:bg-ink/40"
    >
      <div className="flex items-start gap-4 px-6 pt-6">
        <span className="flex size-10 shrink-0 items-center justify-center bg-warn-soft text-warn">
          <TriangleAlert aria-hidden className="size-5" />
        </span>
        <div className="min-w-0">
          <h2 id="download-warning-title" className="font-serif text-2xl leading-tight">
            {retailerName} may reject this book
          </h2>
          <p className="mt-2 text-sm leading-relaxed text-ink-muted">
            {failing.length} {failing.length === 1 ? "check fails" : "checks fail"}. Retailers reject the whole book
            when one rule is broken, and a resubmission can take weeks. You can still download the package; its
            UPLOAD-STEPS.txt lists these issues too.
          </p>
        </div>
      </div>
      <ul className="mx-6 mt-4 max-h-[40vh] overflow-y-auto border-y border-rule">
        {failing.map((check) => (
          <li key={check.id} className="border-b border-rule py-3 last:border-b-0">
            <p className="text-sm font-medium text-fail">{check.label}</p>
            <p className="mt-0.5 text-sm text-ink-muted">{check.detail}</p>
            {check.chapters.length > 0 && (
              <ul className="mt-1.5 space-y-1">
                {check.chapters.map((chapter) => (
                  <li key={chapter.upload_id} className="flex gap-3 text-sm">
                    <span className="w-8 shrink-0 font-mono text-ink-faint tabular-nums">
                      {chapter.chapter_number == null ? "--" : formatChapter(chapter.chapter_number)}
                    </span>
                    <span className="min-w-0 text-ink-muted">
                      <span className="text-ink">{chapter.title}</span>: {chapter.detail}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
      <div className="mt-6 flex flex-wrap justify-end gap-2 border-t border-rule bg-paper-raised px-6 py-4">
        <button
          type="button"
          autoFocus
          onClick={onClose}
          className="inline-flex h-10 items-center border border-rule-strong px-4 text-sm text-ink hover:border-ink"
        >
          Fix them first
        </button>
        <button
          type="button"
          onClick={onDownload}
          disabled={busy}
          className="inline-flex h-10 items-center gap-2 bg-ink px-4 text-sm font-medium text-paper transition-colors hover:bg-accent disabled:opacity-60"
        >
          {busy ? (
            <LoaderCircle aria-hidden className="size-4 animate-spin" />
          ) : (
            <Download aria-hidden className="size-4" />
          )}
          {busy ? "Making the package" : "Download anyway"}
        </button>
      </div>
    </dialog>
  );
}
