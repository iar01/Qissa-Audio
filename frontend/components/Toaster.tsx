"use client";

import { CircleCheck, Info, OctagonX, TriangleAlert, X, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { cn } from "@/lib/cn";
import { dismissToast, getToasts, subscribeToasts, type Toast } from "@/lib/toasts";
import type { Tone } from "@/lib/verdict";

const EMPTY: Toast[] = [];

const TONES: Record<Tone, { icon: LucideIcon; bar: string; text: string }> = {
  pass: { icon: CircleCheck, bar: "bg-pass", text: "text-pass" },
  warn: { icon: TriangleAlert, bar: "bg-warn", text: "text-warn" },
  fail: { icon: OctagonX, bar: "bg-fail", text: "text-fail" },
  neutral: { icon: Info, bar: "bg-rule-strong", text: "text-ink-muted" },
};

/** Notifications in the bottom-right corner. Announced politely to screen readers. */
export function Toaster() {
  const toasts = useSyncExternalStore(subscribeToasts, getToasts, () => EMPTY);
  return (
    <div
      aria-live="polite"
      aria-label="Notifications"
      className="pointer-events-none fixed inset-x-4 bottom-4 z-50 flex flex-col items-end gap-2 sm:inset-x-auto sm:right-6 sm:bottom-6"
    >
      {toasts.map((t) => (
        <ToastCard key={t.id} toast={t} />
      ))}
    </div>
  );
}

function ToastCard({ toast }: { toast: Toast }) {
  const { icon: Icon, bar, text } = TONES[toast.tone];
  const [paused, setPaused] = useState(false);
  const remaining = useRef(toast.durationMs);

  // Hides itself after its time, but never while the pointer or focus is on it.
  useEffect(() => {
    if (toast.durationMs === 0 || paused) return;
    const started = Date.now();
    const timer = setTimeout(() => dismissToast(toast.id), remaining.current);
    return () => {
      clearTimeout(timer);
      remaining.current -= Date.now() - started;
    };
  }, [toast.id, toast.durationMs, paused]);

  return (
    <div
      role={toast.tone === "fail" ? "alert" : "status"}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      className="pointer-events-auto relative flex w-full max-w-sm gap-3 border border-rule bg-paper-raised py-3 pr-3 pl-4 shadow-[0_8px_24px_-12px_rgb(0_0_0/0.35)] motion-safe:animate-toast-in"
    >
      <span aria-hidden className={cn("absolute inset-y-0 left-0 w-0.5", bar)} />
      <Icon aria-hidden className={cn("mt-0.5 size-4 shrink-0", text)} />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-ink">{toast.title}</p>
        {toast.body && <p className="mt-0.5 text-sm leading-snug text-ink-muted">{toast.body}</p>}
        {toast.action && (
          <Link
            href={toast.action.href}
            onClick={() => dismissToast(toast.id)}
            className="mt-2 inline-block text-sm text-ink underline decoration-rule-strong underline-offset-4 hover:decoration-ink"
          >
            {toast.action.label}
          </Link>
        )}
      </div>
      <button
        type="button"
        aria-label="Dismiss notification"
        onClick={() => dismissToast(toast.id)}
        className="inline-flex size-7 shrink-0 items-center justify-center text-ink-faint transition-colors hover:text-ink"
      >
        <X aria-hidden className="size-4" />
      </button>
    </div>
  );
}
