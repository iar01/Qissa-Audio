"use client";

import { LoaderCircle, TriangleAlert } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";

interface ConfirmDialogProps {
  open: boolean;
  title: string;
  /** What will go, in plain words. */
  children: ReactNode;
  confirmLabel: string;
  /** Runs the action. A thrown error is shown in the dialog, which stays open. */
  onConfirm: () => Promise<void>;
  onClose: () => void;
}

/**
 * A modal that asks before something that cannot be undone. Cancel has the focus, so
 * pressing Enter by habit never deletes anything.
 */
export function ConfirmDialog({ open, title, children, confirmLabel, onConfirm, onClose }: ConfirmDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  const close = () => {
    if (busy) return;
    setError(null);
    onClose();
  };

  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      await onConfirm();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not work. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="confirm-dialog-title"
      onCancel={(event) => {
        event.preventDefault();
        close();
      }}
      className="m-auto w-[min(30rem,calc(100vw-2rem))] border border-ink bg-paper p-0 text-ink backdrop:bg-ink/40"
    >
      <div className="flex items-start gap-4 px-6 pt-6">
        <span className="flex size-10 shrink-0 items-center justify-center bg-fail-soft text-fail">
          <TriangleAlert aria-hidden className="size-5" />
        </span>
        <div className="min-w-0">
          <h2 id="confirm-dialog-title" className="font-serif text-2xl leading-tight">
            {title}
          </h2>
          <div className="mt-2 text-sm leading-relaxed text-ink-muted">{children}</div>
          <p className="mt-3 text-sm font-medium text-fail">This action is permanent and cannot be undone.</p>
          {error && (
            <p role="alert" className="mt-3 text-sm text-fail">
              {error}
            </p>
          )}
        </div>
      </div>
      <div className="mt-6 flex flex-wrap justify-end gap-2 border-t border-rule bg-paper-raised px-6 py-4">
        <button
          type="button"
          autoFocus
          onClick={close}
          disabled={busy}
          className="inline-flex h-10 items-center border border-rule-strong px-4 text-sm text-ink hover:border-ink disabled:opacity-60"
        >
          Cancel
        </button>
        <button
          type="button"
          onClick={() => void confirm()}
          disabled={busy}
          className="inline-flex h-10 items-center gap-2 bg-fail px-4 text-sm font-medium text-paper transition-colors hover:bg-accent-hover disabled:opacity-60"
        >
          {busy && <LoaderCircle aria-hidden className="size-4 animate-spin" />}
          {confirmLabel}
        </button>
      </div>
    </dialog>
  );
}
