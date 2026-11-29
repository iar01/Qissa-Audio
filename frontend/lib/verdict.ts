import { formatDateTime } from "./format";
import { matchName, originalName } from "./matchName";
import type { ChapterMatch, UploadResult } from "./types";

export type Tone = "pass" | "warn" | "fail" | "neutral";

export interface Verdict {
  tone: Tone;
  label: string;
}

/** One summary line per checked chapter, worst problem first. */
export function verdictFor(result: UploadResult): Verdict {
  if (result.duplicate.match_type === "exact") return { tone: "fail", label: "Duplicate" };
  if (result.status === "processing") return { tone: "neutral", label: "Checking" };
  if (result.review.required) return { tone: "warn", label: "Needs your choice" };
  if (!result.quality.meets_retail_spec) return { tone: "fail", label: "Below retail spec" };
  if (result.duration.is_outlier) return { tone: "warn", label: "Unusual length" };
  return { tone: "pass", label: "Ready" };
}

export function scoreTone(score: number): Tone {
  if (score >= 8) return "pass";
  if (score >= 5) return "warn";
  return "fail";
}

/** Every problem found for one upload, in plain language, for the status tooltip. */
export function problemsFor(result: UploadResult): string[] {
  const problems: string[] = [];
  const { duplicate, review, duration, quality } = result;

  if (duplicate.match_type === "exact" && duplicate.original_filename && duplicate.original_uploaded_at) {
    const elsewhere =
      duplicate.original_book_id && duplicate.original_book_id !== result.book_id
        ? ` in ${duplicate.original_book_title ?? duplicate.original_book_id}`
        : "";
    problems.push(
      `The same audio as ${originalName(duplicate)}${elsewhere}, uploaded ${formatDateTime(duplicate.original_uploaded_at)}.`,
    );
  }
  if (review.reason === "chapter_slot_taken") {
    problems.push(`Chapter ${result.chapter_number} of this book already has a file. Choose which one to keep.`);
  } else if (review.reason === "near_duplicate" && duplicate.original_filename) {
    const percent = Math.round((duplicate.similarity ?? 0) * 100);
    problems.push(
      duplicate.match_type === "retake"
        ? `Possibly reads the same text as ${originalName(duplicate)} (score ${percent}, experimental). Listen to both and choose which one to keep.`
        : `Sounds like ${originalName(duplicate)} (${percent}% match). Choose which one to keep.`,
    );
  }
  if (result.status === "processing") {
    problems.push("Stored and analysed. Now comparing it with the book's other chapters.");
  }
  problems.push(...quality.issues);
  if (duration.is_outlier && duration.outlier_reason) problems.push(duration.outlier_reason);
  return problems;
}

/** True while the background check for this upload has not finished. */
export function isChecking(result: UploadResult | undefined): boolean {
  return result?.status === "processing";
}

/** One line naming the chapter a waiting file was matched against, and how. */
export function matchSentence(match: ChapterMatch): string {
  const other = matchName(match);
  if (match.reason === "chapter_slot_taken") return `Same chapter number as ${other}.`;
  if (match.match_type === "retake") return `Possibly reads the same text as ${other}.`;
  if (match.match_type === "partial") return `A revised version of ${other}.`;
  return `The same recording as ${other}.`;
}

interface ChapterLike {
  status: string;
  matches?: ChapterMatch | null;
  chapter_number: number | null;
  meets_retail_spec: boolean;
  issues: string[];
  is_outlier: boolean;
  outlier_reason: string | null;
}

/** The verdict and its reasons for a chapter already stored in a book. */
export function chapterVerdict(chapter: ChapterLike): Verdict & { problems: string[] } {
  const problems: string[] = [];
  if (chapter.status === "pending_review" && chapter.matches) {
    problems.push(`${matchSentence(chapter.matches)} Choose which one to keep.`);
  } else if (chapter.status === "pending_review") {
    problems.push(
      chapter.chapter_number == null
        ? "Waiting for you to choose which upload to keep."
        : `Chapter ${chapter.chapter_number} has another file too. Choose which one to keep.`,
    );
  }
  problems.push(...chapter.issues);
  if (chapter.is_outlier && chapter.outlier_reason) problems.push(chapter.outlier_reason);

  if (chapter.status === "pending_review") return { tone: "warn", label: "Needs your choice", problems };
  if (!chapter.meets_retail_spec) return { tone: "fail", label: "Below retail spec", problems };
  if (chapter.is_outlier) return { tone: "warn", label: "Unusual length", problems };
  return { tone: "pass", label: "Ready", problems };
}

/** The badge for a past upload: what happened to it, then what was found. */
export function historyVerdict(result: UploadResult): Verdict {
  switch (result.status) {
    case "superseded":
      return { tone: "neutral", label: "Replaced" };
    case "rejected":
      return { tone: "neutral", label: "Not kept" };
    case "pending_review":
      return { tone: "warn", label: "Needs your choice" };
    default:
      return verdictFor(result);
  }
}

/** Why a past upload has its badge, for the tooltip. */
export function historyProblems(result: UploadResult): string[] {
  const lead =
    result.status === "superseded"
      ? ["A newer file was chosen for this chapter. This one is kept on disk."]
      : result.status === "rejected"
        ? ["The other file was kept for this chapter. This one is kept on disk."]
        : [];
  return [...lead, ...problemsFor(result)];
}
