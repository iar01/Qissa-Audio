/**
 * Client-side upload queue. Plain TypeScript with no React, so it can be
 * unit-tested on its own. React reads it through useSyncExternalStore
 * (see lib/useUploadQueue.ts).
 *
 * Up to `concurrency` files upload at once; the rest wait in order.
 */
import type { UploadFn } from "./api";
import { MAX_UPLOAD_BYTES, formatBytes } from "./format";
import type { UploadResult } from "./types";

export type QueueState = "invalid" | "queued" | "uploading" | "done" | "failed" | "cancelled";

export interface QueueItem {
  id: string;
  file: File;
  bookId?: string;
  bookTitle?: string;
  chapterNumber?: number;
  chapterTitle?: string;
  /** Sent again to be added although the same audio is in another book. */
  allowOtherBook?: boolean;
  state: QueueState;
  progress: number;
  result?: UploadResult;
  error?: string;
  /** When it was added, and when it reached its final state (ms since epoch). */
  addedAt: number;
  finishedAt?: number;
}

/** One chapter to upload, already in the order the person arranged. */
export interface NewUpload {
  file: File;
  chapterNumber?: number;
  chapterTitle?: string;
}

export interface BookInfo {
  bookId?: string;
  bookTitle?: string;
}

type Listener = () => void;

export function validateFile(file: File): string | undefined {
  if (!file.name.toLowerCase().endsWith(".mp3")) return "Only .mp3 files are accepted.";
  if (file.size === 0) return "The file is empty.";
  if (file.size > MAX_UPLOAD_BYTES) {
    return `The file is ${formatBytes(file.size)}. The limit is ${formatBytes(MAX_UPLOAD_BYTES)}.`;
  }
  return undefined;
}

function isAbort(error: unknown): boolean {
  return typeof error === "object" && error !== null && "code" in error && error.code === "aborted";
}

/** 4xx means the file itself was refused (not an MP3, too large): retrying will not help. */
function isRefused(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    "status" in error &&
    typeof error.status === "number" &&
    error.status >= 400 &&
    error.status < 500
  );
}

/** Uploaded, and waiting for the server's background check to finish. */
export function isChecking(item: QueueItem): boolean {
  return item.state === "done" && item.result?.status === "processing";
}

/** Still moving: waiting, uploading, or being checked on the server. */
export function isUnsettled(item: QueueItem): boolean {
  return item.state === "queued" || item.state === "uploading" || isChecking(item);
}

let sequence = 0;
const nextId = () => `q${Date.now().toString(36)}${(sequence++).toString(36)}`;

export class UploadQueue {
  private items: QueueItem[] = [];
  private readonly listeners = new Set<Listener>();
  private readonly controllers = new Map<string, AbortController>();

  constructor(
    private readonly upload: UploadFn,
    private readonly concurrency = 3,
  ) {}

  subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  getSnapshot = (): QueueItem[] => this.items;

  /** Adds chapters in the order given. Files that fail validation are shown but never sent. */
  add(uploads: NewUpload[], { bookId, bookTitle }: BookInfo = {}): void {
    const added = uploads.map(({ file, chapterNumber, chapterTitle }): QueueItem => {
      const error = validateFile(file);
      return {
        id: nextId(),
        file,
        bookId: bookId || undefined,
        bookTitle: bookTitle || undefined,
        chapterNumber,
        chapterTitle: chapterTitle || undefined,
        state: error ? "invalid" : "queued",
        progress: 0,
        error,
        addedAt: Date.now(),
        finishedAt: error ? Date.now() : undefined,
      };
    });

    this.set([...this.items, ...added]);
    this.pump();
  }

  /** Sends an exact copy of another book's audio again, to add it to this book as well. */
  addToBookAnyway(id: string): void {
    this.patch(id, {
      allowOtherBook: true,
      state: "queued",
      progress: 0,
      result: undefined,
      error: undefined,
      finishedAt: undefined,
    });
    this.pump();
  }

  retry(id: string): void {
    this.patch(id, { state: "queued", progress: 0, error: undefined, finishedAt: undefined });
    this.pump();
  }

  cancel(id: string): void {
    const controller = this.controllers.get(id);
    if (controller) {
      controller.abort();
      return;
    }
    const item = this.items.find((i) => i.id === id);
    if (item?.state === "queued") this.patch(id, { state: "cancelled", finishedAt: Date.now() });
  }

  remove(id: string): void {
    this.cancel(id);
    this.set(this.items.filter((i) => i.id !== id));
  }

  clearFinished(): void {
    this.set(this.items.filter((i) => i.state === "queued" || i.state === "uploading" || isChecking(i)));
  }

  /** Swaps in the newer result of an upload once its background check has finished. */
  applyResult(result: UploadResult): void {
    const item = this.items.find((i) => i.result?.upload_id === result.upload_id);
    if (item) this.patch(item.id, { result, finishedAt: result.status === "processing" ? undefined : Date.now() });
  }

  /** Upload ids whose background check (duplicates, chapter decision) is still running. */
  checkingIds(): string[] {
    return this.items.filter(isChecking).map((i) => i.result?.upload_id as string);
  }

  cancelAll(): void {
    for (const controller of this.controllers.values()) controller.abort();
  }

  private set(items: QueueItem[]): void {
    this.items = items;
    for (const listener of this.listeners) listener();
  }

  private patch(id: string, patch: Partial<QueueItem>): void {
    this.set(this.items.map((item) => (item.id === id ? { ...item, ...patch } : item)));
  }

  private pump(): void {
    let active = this.controllers.size;
    for (const item of this.items) {
      if (active >= this.concurrency) break;
      if (item.state === "queued") {
        this.start(item);
        active += 1;
      }
    }
  }

  private start(item: QueueItem): void {
    const controller = new AbortController();
    this.controllers.set(item.id, controller);
    this.patch(item.id, { state: "uploading", progress: 0, error: undefined });

    // Re-render at most once per whole percent, not on every progress event.
    let lastPercent = 0;
    const onProgress = (fraction: number) => {
      const percent = Math.floor(fraction * 100);
      if (percent === lastPercent) return;
      lastPercent = percent;
      this.patch(item.id, { progress: fraction });
    };

    this.upload(item.file, {
      fields: {
        bookId: item.bookId,
        bookTitle: item.bookTitle,
        chapterNumber: item.chapterNumber,
        chapterTitle: item.chapterTitle,
        allowOtherBook: item.allowOtherBook,
      },
      onProgress,
      signal: controller.signal,
    })
      .then((result) =>
        this.patch(item.id, {
          state: "done",
          progress: 1,
          result,
          finishedAt: result.status === "processing" ? undefined : Date.now(),
        }),
      )
      .catch((error: unknown) => {
        if (isAbort(error)) {
          this.patch(item.id, { state: "cancelled", progress: 0, finishedAt: Date.now() });
        } else if (isRefused(error)) {
          this.patch(item.id, {
            state: "invalid",
            error: error instanceof Error ? error.message : undefined,
            finishedAt: Date.now(),
          });
        } else {
          this.patch(item.id, {
            state: "failed",
            error: error instanceof Error ? error.message : "The upload failed.",
            finishedAt: Date.now(),
          });
        }
      })
      .finally(() => {
        this.controllers.delete(item.id);
        this.pump();
      });
  }
}
