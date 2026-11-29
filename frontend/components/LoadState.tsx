import { LoaderCircle, RotateCcw, TriangleAlert } from "lucide-react";

export function Loading({ label }: { label: string }) {
  return (
    <p role="status" className="flex items-center gap-2 py-10 text-sm text-ink-muted">
      <LoaderCircle aria-hidden className="size-4 animate-spin" />
      {label}
    </p>
  );
}

export function LoadError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-x-4 gap-y-2 py-10 text-sm">
      <p className="flex items-center gap-2 text-fail">
        <TriangleAlert aria-hidden className="size-4" />
        {message}
      </p>
      <button
        type="button"
        onClick={onRetry}
        className="inline-flex items-center gap-1.5 text-ink-muted underline decoration-rule-strong underline-offset-4 hover:text-ink"
      >
        <RotateCcw aria-hidden className="size-3.5" />
        Try again
      </button>
    </div>
  );
}
