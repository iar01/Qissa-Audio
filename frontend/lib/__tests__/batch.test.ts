import { describe, expect, it } from "vitest";
import { batchHeadline, batchStats, formatElapsed } from "../batch";
import type { QueueItem } from "../uploadQueue";
import { makeResult } from "./fixtures";

let n = 0;
function item(overrides: Partial<QueueItem>): QueueItem {
  n += 1;
  return {
    id: `i${n}`,
    file: new File([new Uint8Array(1)], `ch${n}.mp3`),
    bookId: "river",
    state: "done",
    progress: 1,
    addedAt: 1_000,
    finishedAt: 5_000,
    ...overrides,
  };
}

describe("batchStats", () => {
  it("is not settled while a file is still being checked on the server", () => {
    const stats = batchStats([
      item({ result: makeResult() }),
      item({ result: makeResult({ status: "processing" }), finishedAt: undefined }),
    ]);

    expect(stats.settled).toBe(false);
    expect(stats.checking).toBe(1);
    expect(stats.ready).toBe(1);
    expect(stats.elapsedMs).toBeNull();
  });

  it("counts each outcome and collects the decisions to make", () => {
    const stats = batchStats([
      item({ result: makeResult() }),
      item({ result: makeResult({ review: { required: true, review_id: "r1", reason: "near_duplicate" } }) }),
      item({ result: makeResult({ quality: { meets_retail_spec: false } }) }),
      item({ result: makeResult({ duplicate: { is_duplicate: true, match_type: "exact" } }) }),
      item({ state: "failed", result: undefined, finishedAt: 9_000 }),
    ]);

    expect(stats).toMatchObject({
      total: 5,
      ready: 1,
      needsChoice: 1,
      belowSpec: 1,
      duplicates: 1,
      failed: 1,
      settled: true,
      reviewIds: ["r1"],
      bookIds: ["river"],
      elapsedMs: 8_000,
    });
  });

  it("weights progress so checking counts as almost done", () => {
    const stats = batchStats([
      item({ state: "uploading", progress: 0, result: undefined, finishedAt: undefined }),
      item({ result: makeResult({ status: "processing" }), finishedAt: undefined }),
    ]);
    expect(stats.progress).toBeCloseTo(0.45);
  });
});

describe("batchHeadline", () => {
  it("says all is well only when it is", () => {
    const good = batchHeadline(batchStats([item({ result: makeResult() }), item({ result: makeResult() })]));
    expect(good).toEqual({ tone: "pass", title: "2 chapters checked", body: "All ready for the book." });
  });

  it("leads with what needs attention", () => {
    const headline = batchHeadline(
      batchStats([
        item({ result: makeResult() }),
        item({ result: makeResult({ review: { required: true, review_id: "r1", reason: "chapter_slot_taken" } }) }),
      ]),
    );
    expect(headline).toEqual({ tone: "warn", title: "2 chapters checked", body: "1 ready, 1 needs your choice." });
  });
});

describe("formatElapsed", () => {
  it("reads like a stopwatch", () => {
    expect(formatElapsed(300)).toBe("1 s");
    expect(formatElapsed(42_000)).toBe("42 s");
    expect(formatElapsed(125_000)).toBe("2 min 5 s");
  });
});
