import { describe, expect, it } from "vitest";
import { chapterVerdict, historyProblems, historyVerdict, problemsFor, scoreTone, verdictFor } from "../verdict";
import { makeResult } from "./fixtures";

describe("verdictFor", () => {
  it("is Ready when nothing was found", () => {
    expect(verdictFor(makeResult())).toEqual({ tone: "pass", label: "Ready" });
  });

  it("puts the worst problem first", () => {
    const everything = makeResult({
      duplicate: { match_type: "exact", is_duplicate: true },
      review: { required: true },
      quality: { meets_retail_spec: false },
      duration: { is_outlier: true },
    });
    expect(verdictFor(everything).label).toBe("Duplicate");
    expect(verdictFor(makeResult({ review: { required: true }, quality: { meets_retail_spec: false } })).label).toBe(
      "Needs your choice",
    );
    expect(
      verdictFor(makeResult({ quality: { meets_retail_spec: false }, duration: { is_outlier: true } })).label,
    ).toBe("Below retail spec");
    expect(verdictFor(makeResult({ duration: { is_outlier: true } }))).toEqual({
      tone: "warn",
      label: "Unusual length",
    });
  });
});

describe("scoreTone", () => {
  it("splits the 1 to 10 score into three bands", () => {
    expect([10, 8, 7, 5, 4, 1].map(scoreTone)).toEqual(["pass", "pass", "warn", "warn", "fail", "fail"]);
  });
});

describe("problemsFor", () => {
  it("lists nothing for a clean upload", () => {
    expect(problemsFor(makeResult())).toEqual([]);
  });

  it("explains a near duplicate with its match percentage", () => {
    const result = makeResult({
      duplicate: { match_type: "near", similarity: 0.934, original_filename: "take1.mp3" },
      review: { required: true, reason: "near_duplicate" },
    });
    expect(problemsFor(result)).toEqual(["Sounds like take1.mp3 (93% match). Choose which one to keep."]);
  });

  it("names the chapter a copy matches", () => {
    const result = makeResult({
      duplicate: {
        match_type: "retake",
        similarity: 0.61,
        original_filename: "ford.mp3",
        original_chapter_number: 3,
        original_chapter_title: "The Ford",
      },
      review: { required: true, reason: "near_duplicate" },
    });
    expect(problemsFor(result)).toEqual([
      'Possibly reads the same text as chapter 3, "The Ford" (score 61, experimental). Listen to both and choose which one to keep.',
    ]);
  });

  it("collects the taken chapter, spec issues and the length warning", () => {
    const result = makeResult({
      chapter_number: 4,
      review: { required: true, reason: "chapter_slot_taken" },
      quality: { meets_retail_spec: false, issues: ["Bitrate is 64 kbps; the retail spec needs 192 kbps."] },
      duration: { is_outlier: true, outlier_reason: "Shorter than 1 minute." },
    });
    expect(problemsFor(result)).toEqual([
      "Chapter 4 of this book already has a file. Choose which one to keep.",
      "Bitrate is 64 kbps; the retail spec needs 192 kbps.",
      "Shorter than 1 minute.",
    ]);
  });
});

describe("historyVerdict", () => {
  it("says what happened to a file that lost a review", () => {
    expect(historyVerdict(makeResult({ status: "superseded" })).label).toBe("Replaced");
    expect(historyVerdict(makeResult({ status: "rejected" })).label).toBe("Not kept");
    expect(historyProblems(makeResult({ status: "rejected" }))[0]).toMatch(/other file was kept/);
  });

  it("falls back to the analysis for a live file", () => {
    expect(historyVerdict(makeResult({ status: "active" })).label).toBe("Ready");
  });
});

describe("chapterVerdict", () => {
  const chapter = {
    status: "active",
    chapter_number: 2,
    meets_retail_spec: true,
    issues: [] as string[],
    is_outlier: false,
    outlier_reason: null,
  };

  it("is Ready for a clean chapter", () => {
    expect(chapterVerdict(chapter)).toEqual({ tone: "pass", label: "Ready", problems: [] });
  });

  it("asks for a choice before anything else", () => {
    const waiting = chapterVerdict({ ...chapter, status: "pending_review", meets_retail_spec: false });
    expect(waiting.label).toBe("Needs your choice");
    expect(waiting.problems[0]).toBe("Chapter 2 has another file too. Choose which one to keep.");
  });
});

describe("uploads still being checked", () => {
  it("say so, unless they are already known to be exact copies", () => {
    expect(verdictFor(makeResult({ status: "processing" }))).toEqual({ tone: "neutral", label: "Checking" });
    expect(
      verdictFor(makeResult({ status: "processing", duplicate: { is_duplicate: true, match_type: "exact" } })),
    ).toEqual({ tone: "fail", label: "Duplicate" });
    expect(problemsFor(makeResult({ status: "processing" }))[0]).toMatch(/comparing it with the book/);
  });
});
