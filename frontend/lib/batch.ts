/**
 * What a set of uploads amounts to: counts for the summary panel and the
 * one-line result for the notification. Pure functions, unit-tested.
 */
import { isChecking, isUnsettled, type QueueItem } from "./uploadQueue";
import { verdictFor, type Tone } from "./verdict";

export interface BatchStats {
  total: number;
  waiting: number;
  uploading: number;
  checking: number;
  ready: number;
  needsChoice: number;
  belowSpec: number;
  unusualLength: number;
  duplicates: number;
  failed: number;
  notAccepted: number;
  cancelled: number;
  /** Nothing is waiting, uploading or being checked. */
  settled: boolean;
  /** 0 to 1 across the whole batch: uploading counts most of a file, checking nearly all of it. */
  progress: number;
  /** The decisions to make, in queue order. */
  reviewIds: string[];
  /** Books the batch went into. */
  bookIds: string[];
  /** Milliseconds from the first file added to the last one finished, once settled. */
  elapsedMs: number | null;
}

export function batchStats(items: QueueItem[]): BatchStats {
  const stats: BatchStats = {
    total: items.length,
    waiting: 0,
    uploading: 0,
    checking: 0,
    ready: 0,
    needsChoice: 0,
    belowSpec: 0,
    unusualLength: 0,
    duplicates: 0,
    failed: 0,
    notAccepted: 0,
    cancelled: 0,
    settled: !items.some(isUnsettled),
    progress: 0,
    reviewIds: [],
    bookIds: [],
    elapsedMs: null,
  };
  const books = new Set<string>();
  let weight = 0;

  for (const item of items) {
    if (item.bookId) books.add(item.bookId);
    switch (item.state) {
      case "queued":
        stats.waiting += 1;
        break;
      case "uploading":
        stats.uploading += 1;
        weight += 0.85 * item.progress;
        break;
      case "failed":
        stats.failed += 1;
        weight += 1;
        break;
      case "invalid":
        stats.notAccepted += 1;
        weight += 1;
        break;
      case "cancelled":
        stats.cancelled += 1;
        weight += 1;
        break;
      case "done": {
        if (!item.result) break;
        if (isChecking(item)) {
          stats.checking += 1;
          weight += 0.9;
          break;
        }
        weight += 1;
        if (item.result.review.required && item.result.review.review_id) {
          stats.reviewIds.push(item.result.review.review_id);
        }
        const { label } = verdictFor(item.result);
        if (label === "Ready") stats.ready += 1;
        else if (label === "Needs your choice") stats.needsChoice += 1;
        else if (label === "Below retail spec") stats.belowSpec += 1;
        else if (label === "Unusual length") stats.unusualLength += 1;
        else if (label === "Duplicate") stats.duplicates += 1;
        break;
      }
    }
  }

  stats.progress = items.length ? weight / items.length : 0;
  stats.bookIds = [...books];
  if (stats.settled && items.length) {
    const start = Math.min(...items.map((i) => i.addedAt));
    const end = Math.max(...items.map((i) => i.finishedAt ?? i.addedAt));
    stats.elapsedMs = Math.max(0, end - start);
  }
  return stats;
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** The batch's outcome in one line, worst news first. */
export function batchHeadline(stats: BatchStats): { tone: Tone; title: string; body: string } {
  const checked = stats.total - stats.failed - stats.notAccepted - stats.cancelled;
  const title = `${plural(checked, "chapter", "chapters")} checked`;

  const problems: string[] = [];
  if (stats.needsChoice) problems.push(`${stats.needsChoice} need${stats.needsChoice === 1 ? "s" : ""} your choice`);
  if (stats.belowSpec) problems.push(`${stats.belowSpec} below retail spec`);
  if (stats.unusualLength) problems.push(`${stats.unusualLength} with an unusual length`);
  if (stats.duplicates) problems.push(plural(stats.duplicates, "duplicate", "duplicates"));
  if (stats.failed) problems.push(`${stats.failed} failed to upload`);
  if (stats.notAccepted) problems.push(`${stats.notAccepted} not accepted`);

  if (problems.length === 0) {
    return { tone: "pass", title, body: checked === 1 ? "Ready for the book." : "All ready for the book." };
  }
  const tone: Tone = stats.failed || stats.belowSpec ? "fail" : "warn";
  const body = `${stats.ready} ready, ${problems.join(", ")}.`;
  return { tone, title, body };
}

export function formatElapsed(ms: number): string {
  const seconds = Math.round(ms / 1000);
  if (seconds < 60) return `${Math.max(seconds, 1)} s`;
  const minutes = Math.floor(seconds / 60);
  return `${minutes} min ${seconds % 60} s`;
}
