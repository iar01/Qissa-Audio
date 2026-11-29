import { formatChapter } from "@/lib/format";
import type { KeepChoice, Review } from "@/lib/types";

/** "Chapter 01 of The Silent River" */
export function reviewSubject(review: Review): string {
  const book = review.book_title ?? review.book_id ?? "an untitled book";
  return review.chapter_number == null ? book : `Chapter ${formatChapter(review.chapter_number)} of ${book}`;
}

export function reasonLabel(review: Review): string {
  if (review.reason === "chapter_slot_taken") return "Same chapter";
  const percent = Math.round((review.similarity ?? 0) * 100);
  if (review.match_type === "retake") return `Possibly read again (score ${percent}, experimental)`;
  return review.match_type === "partial" ? `Revised version (${percent}% same)` : `Same recording (${percent}%)`;
}

export const KEEP_LABELS: Record<KeepChoice, string> = {
  new: "Keep new upload",
  existing: "Keep current file",
  both: "Keep both",
};

export const DECISION_LABELS: Record<KeepChoice, string> = {
  new: "Kept the new upload",
  existing: "Kept the current file",
  both: "Kept both",
};

/** The paragraph under the review's heading. */
export function reviewIntro(review: Review): string {
  if (review.reason === "chapter_slot_taken") {
    return "This chapter already had a file when a different recording was uploaded for it. Listen to both and keep one. The other stays on disk but leaves the book.";
  }
  const percent = Math.round((review.similarity ?? 0) * 100);
  if (review.match_type === "retake") {
    const target = review.can_keep_both
      ? review.existing.chapter_number == null
        ? "a file already in the book"
        : `chapter ${review.existing.chapter_number}`
      : "this chapter's current file";
    return `The new upload may be a new recording of the same text as ${target}: the two voices line up with a score of ${percent} out of 100, where different texts score close to 0. Spotting a re-read is experimental. It was tuned on a few takes by one narrator, so trust your ears over the score: listen to both and keep the better reading.`;
  }
  if (review.match_type === "partial") {
    const target = review.can_keep_both
      ? review.existing.chapter_number == null
        ? "a file already in the book"
        : `chapter ${review.existing.chapter_number}`
      : "this chapter's current file";
    return `The new upload is a revised version of ${target}: ${percent}% of the audio is the same. The map below shows what changed and where. Keep the version that should ship.`;
  }
  const how = "the same recording as";
  if (!review.can_keep_both) {
    return `The new upload is ${how} this chapter's current file, re-exported or re-encoded (${percent}% match). Keep the better one.`;
  }
  const newChapter =
    review.new.chapter_number == null ? "The new upload" : `The new upload for chapter ${review.new.chapter_number}`;
  const existingChapter =
    review.existing.chapter_number == null ? "a file already in the book" : `chapter ${review.existing.chapter_number}`;
  return `${newChapter} is ${how} ${existingChapter} (${percent}% match). It may have been given the wrong chapter number. Keep one, or keep both if they really are different chapters.`;
}

export function reviewHeading(review: Review): string {
  if (review.reason === "chapter_slot_taken") return "Two recordings for one chapter";
  if (review.match_type === "retake") return "Possibly the same chapter, read twice";
  return review.match_type === "partial" ? "A revised version of a chapter" : "The same recording, twice";
}
