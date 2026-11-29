// Mirrors the FastAPI response models in backend/app/api.

/** "processing": stored and analysed; the duplicate check and chapter decision are still running. */
export type UploadStatus = "processing" | "active" | "pending_review" | "superseded" | "rejected" | "duplicate";

export type MatchType = "exact" | "near" | "partial" | "retake";

export type BitrateMode = "CBR" | "VBR" | "ABR" | "UNKNOWN";

export interface QualitySignals {
  bitrate_kbps: number;
  bitrate_mode: BitrateMode;
  sample_rate_hz: number;
  channels: number;
  mpeg_version: string;
  layer: number;
  size_bytes: number;
}

export interface UploadResult {
  upload_id: string;
  filename: string;
  book_id: string | null;
  book_title: string | null;
  chapter_number: number | null;
  chapter_title: string | null;
  uploaded_at: string;
  status: UploadStatus;
  sha256: string;
  duration: {
    seconds: number;
    formatted: string;
    is_outlier: boolean;
    outlier_reason: string | null;
  };
  quality: {
    score: number;
    meets_retail_spec: boolean;
    issues: string[];
    /** False while the score covers the file format only; true once the sound levels count too. */
    sound_checked: boolean;
    signals: QualitySignals;
  };
  duplicate: {
    is_duplicate: boolean;
    match_type: MatchType | null;
    similarity: number | null;
    original_upload_id: string | null;
    original_filename: string | null;
    original_uploaded_at: string | null;
    original_chapter_number: number | null;
    original_chapter_title: string | null;
    /** The book the original is in. Exact copies are found across every book. */
    original_book_id: string | null;
    original_book_title: string | null;
  };
  review: {
    required: boolean;
    review_id: string | null;
    reason: "near_duplicate" | "chapter_slot_taken" | null;
    recommended_keep: "new" | "existing" | null;
  };
}

export interface SignedInUser {
  id: string;
  email: string;
  name: string;
  role: "admin" | "member";
  created_at: string;
  last_login_at: string | null;
}

export interface ApiErrorBody {
  error: { code: string; message: string };
}

export interface UploadFields {
  bookId?: string;
  bookTitle?: string;
  chapterNumber?: number;
  chapterTitle?: string;
  /** Add it even though the same audio is in another book (an omnibus, shared credits). */
  allowOtherBook?: boolean;
}

export interface Book {
  book_id: string;
  title: string | null;
  author: string | null;
  /** Links to the author's page. */
  author_id: string | null;
  cover_url: string | null;
  narrator: string | null;
  publisher: string | null;
  /** BCP 47, such as en or en-GB. */
  language: string;
  isbn: string | null;
  chapter_count: number;
  total_duration_s: number;
  total_duration: string;
  needs_attention: number;
  pending_reviews: number;
  /** Where a new batch of chapters should start. */
  next_chapter_number: number;
  created_at: string;
  /** Null for a book with no chapters yet. */
  last_upload_at: string | null;
}

export type BookSort = "recent" | "title" | "created";

export interface Author {
  author_id: string;
  name: string;
  bio: string | null;
  website: string | null;
  book_count: number;
}

export interface AuthorDetail extends Author {
  /** A to Z by title. */
  books: Book[];
}

export interface Chapter {
  upload_id: string;
  chapter_number: number | null;
  chapter_title: string | null;
  filename: string;
  status: UploadStatus;
  duration_s: number;
  duration: string;
  quality_score: number;
  meets_retail_spec: boolean;
  issues: string[];
  is_outlier: boolean;
  outlier_reason: string | null;
  uploaded_at: string;
  audio_url: string;
  review_id: string | null;
  /** For a file waiting for a choice: the chapter it was matched against. */
  matches: ChapterMatch | null;
  /** The earlier version this chapter grew from (audio added at its end), which can be restored. */
  replaces_upload_id: string | null;
}

export interface ChapterMatch {
  upload_id: string;
  chapter_number: number | null;
  chapter_title: string | null;
  filename: string;
  reason: "near_duplicate" | "chapter_slot_taken";
  match_type: MatchType | null;
}

export interface BookDetail extends Book {
  chapters: Chapter[];
}

export type ReviewReason = "near_duplicate" | "chapter_slot_taken";
export type KeepChoice = "new" | "existing" | "both";

export interface ReviewSide {
  upload_id: string;
  filename: string;
  chapter_number: number | null;
  chapter_title: string | null;
  status: UploadStatus;
  uploaded_at: string;
  duration_s: number;
  duration: string;
  is_outlier: boolean;
  outlier_reason: string | null;
  quality_score: number;
  meets_retail_spec: boolean;
  issues: string[];
  bitrate_kbps: number;
  bitrate_mode: BitrateMode;
  sample_rate_hz: number;
  channels: number;
  size_bytes: number;
  audio_url: string;
}

export type SegmentKind = "same" | "changed" | "added" | "removed";

/** A stretch of two compared recordings, in seconds into each file. */
export interface Segment {
  kind: SegmentKind;
  /** For "added", where in the old file the audio was inserted (start equals end). */
  old_start: number;
  old_end: number;
  /** For "removed", where in the new file the cut is (start equals end). */
  new_start: number;
  new_end: number;
}

export interface Comparison {
  /** Audio the files share, over their average length: 0 to 1. */
  match_ratio: number;
  old_coverage: number;
  new_coverage: number;
  old_seconds: number;
  new_seconds: number;
  /** The files in order. Empty when they share nothing. */
  segments: Segment[];
}

export interface Review {
  review_id: string;
  status: "open" | "resolved";
  reason: ReviewReason;
  similarity: number | null;
  /** For near duplicates: "near" is the same recording, "partial" is a revised version,
   * "retake" is the same text read again (a new recording). */
  match_type: "near" | "partial" | "retake" | null;
  /** Where the two files match and differ. Null when either file has no fingerprint. */
  comparison: Comparison | null;
  book_id: string | null;
  book_title: string | null;
  chapter_number: number | null;
  recommended_keep: "new" | "existing";
  recommendation_reason: string;
  can_keep_both: boolean;
  decision: KeepChoice | null;
  resolved_by: string | null;
  resolved_at: string | null;
  created_at: string;
  new: ReviewSide;
  existing: ReviewSide;
}

export interface UploadPage {
  items: UploadResult[];
  next_cursor: string | null;
}

export type HistoryStatus = "all" | UploadStatus;

/** GET /api/reviews/summary, for the header badge. */
export interface ReviewSummary {
  open: number;
  processing: number;
}

/** Events on GET /api/events (Server-Sent Events). They are hints: refetch for the full state. */
export interface UploadProcessedEvent {
  type: "upload.processed";
  upload_id: string;
  book_id: string | null;
  chapter_number: number | null;
  filename: string;
  status: UploadStatus;
  review_id: string | null;
  match_type: "near" | "partial" | "retake" | null;
}

export interface ReviewResolvedEvent {
  type: "review.resolved";
  review_id: string;
  book_id: string | null;
  chapter_number: number | null;
  decision: KeepChoice;
}

/** A book was created or edited. */
export interface BookChangedEvent {
  type: "book.changed";
  book_id: string | null;
  author_id?: string;
}

/** A recording was joined, encoded and added to its book as a chapter. */
export interface RecordingFinishedEvent {
  type: "recording.finished";
  recording_id: string;
  book_id: string;
  upload_id: string;
}

/** A recording could not be turned into a chapter. Its audio is kept. */
export interface RecordingFailedEvent {
  type: "recording.failed";
  recording_id: string;
  book_id: string;
  error: string;
}

/** A retailer status, a portal step or a package download was recorded for a book. */
export interface DeliveryChangedEvent {
  type: "delivery.changed";
  book_id: string;
  retailer: RetailerSlug;
}

export type LiveEvent =
  | UploadProcessedEvent
  | ReviewResolvedEvent
  | BookChangedEvent
  | RecordingFinishedEvent
  | RecordingFailedEvent
  | DeliveryChangedEvent;
export type LiveEventType = LiveEvent["type"];

export type RecordingStatus = "recording" | "finishing" | "finished" | "failed";

/** A chapter recorded in the browser, saved chunk by chunk (GET /api/recordings/{id}). */
export interface Recording {
  recording_id: string;
  book_id: string;
  chapter_number: number | null;
  chapter_title: string | null;
  status: RecordingStatus;
  mime_type: string;
  channels: number;
  saved_seconds: number;
  /** Recorded time saved with no gap; a new session continues from here. */
  checkpoint_seconds: number;
  /** A piece never reached the server; trimming keeps what came before it. */
  has_gaps: boolean;
  /** Recorded time after a gap, which trimming drops. */
  lost_seconds: number;
  total_bytes: number;
  segments: { segment: number; chunks: number; bytes: number; saved_chunks: number; complete: boolean }[];
  /** The segment a new browser session records into. */
  next_segment: number;
  /** The chapter upload this became, once finished. */
  upload_id: string | null;
  /** The finished chapter this adds to: the new audio is joined after it. */
  extends_upload_id: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export type RetailerSlug = "acx" | "apple" | "spotify";

export interface Retailer {
  slug: RetailerSlug;
  name: string;
  /** Where a person uploads the package. */
  portal: string;
  portal_url: string;
  note: string;
  min_bitrate_kbps: number;
  sample_rate_hz: number;
  max_chapter_minutes: number;
  peak_max_db: number;
  rms_range_db: [number, number];
  noise_floor_max_db: number;
  cover_min_px: number;
  requires_isbn: boolean;
}

export interface ReadinessChapter {
  upload_id: string;
  chapter_number: number | null;
  title: string;
  /** What is wrong with this chapter and how to fix it. */
  detail: string;
}

export interface ReadinessCheck {
  id: string;
  group: "book" | "audio";
  label: string;
  status: "pass" | "warn" | "fail";
  detail: string;
  chapters: ReadinessChapter[];
}

export type DeliveryStatus = "sent" | "in_review" | "live" | "rejected" | "needs_resend";

export interface DeliveryHistoryEntry {
  at: string;
  event: "status" | "package";
  status: DeliveryStatus | null;
  note: string | null;
  /** For a package: how many checks failed when it was made. */
  issues: number | null;
}

/** Where a book stands with one retailer (GET /api/books/{id}/deliveries). */
export interface Delivery {
  book_id: string;
  retailer: RetailerSlug;
  retailer_name: string;
  /** Null until the book is marked sent. */
  status: DeliveryStatus | null;
  /** The latest note, such as the reason for a rejection. */
  note: string | null;
  /** The retailer's portal steps, in order. */
  steps: string[];
  /** Indexes into steps that are ticked off. */
  steps_done: number[];
  sent_at: string | null;
  package_at: string | null;
  package_issues: number | null;
  /** The chapters differ from the ones last marked sent. */
  changed_since_sent: boolean;
  /** Newest first. */
  history: DeliveryHistoryEntry[];
}

/** A row of GET /api/deliveries. */
export interface DeliveryRow extends Delivery {
  book_title: string | null;
  author: string | null;
  updated_at: string;
}

export interface Readiness {
  book_id: string;
  retailer: Retailer;
  /** No check fails. Warnings do not block a package. */
  ready: boolean;
  failing: number;
  warnings: number;
  checks: ReadinessCheck[];
}
