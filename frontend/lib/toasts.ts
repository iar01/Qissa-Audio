/**
 * A small notification store. Plain TypeScript; components/Toaster.tsx shows it.
 * Any code can call toast() without passing callbacks through props.
 */
import type { Tone } from "./verdict";

export interface ToastAction {
  label: string;
  href: string;
}

export interface Toast {
  id: string;
  tone: Tone;
  title: string;
  body?: string;
  action?: ToastAction;
  /** Milliseconds before it hides by itself; 0 keeps it until dismissed. */
  durationMs: number;
}

type Listener = () => void;

const MAX_VISIBLE = 4;
let toasts: Toast[] = [];
const listeners = new Set<Listener>();
let sequence = 0;

function set(next: Toast[]): void {
  toasts = next;
  for (const listener of listeners) listener();
}

export function toast(input: Omit<Toast, "id" | "durationMs"> & { durationMs?: number }): string {
  const id = `t${(sequence++).toString(36)}`;
  // Problems stay longer than good news, so they are not missed.
  const durationMs = input.durationMs ?? (input.tone === "pass" || input.tone === "neutral" ? 5_000 : 9_000);
  set([...toasts, { ...input, id, durationMs }].slice(-MAX_VISIBLE));
  return id;
}

export function dismissToast(id: string): void {
  set(toasts.filter((t) => t.id !== id));
}

export function subscribeToasts(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export const getToasts = (): Toast[] => toasts;
