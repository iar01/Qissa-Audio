import type { UploadResult } from "../types";

type DeepPartial<T> = { [K in keyof T]?: T[K] extends object ? DeepPartial<T[K]> : T[K] };

/** A clean upload result (meets spec, normal length, no duplicate), with overrides. */
export function makeResult(overrides: DeepPartial<UploadResult> = {}): UploadResult {
  const base: UploadResult = {
    upload_id: "u1",
    filename: "ch1.mp3",
    book_id: "river",
    book_title: "The River",
    chapter_number: 1,
    chapter_title: null,
    uploaded_at: "2026-11-28T10:00:00Z",
    status: "active",
    sha256: "a".repeat(64),
    duration: { seconds: 1800, formatted: "30:00", is_outlier: false, outlier_reason: null },
    quality: {
      score: 10,
      meets_retail_spec: true,
      issues: [],
      sound_checked: true,
      signals: {
        bitrate_kbps: 192,
        bitrate_mode: "CBR",
        sample_rate_hz: 44100,
        channels: 1,
        mpeg_version: "1",
        layer: 3,
        size_bytes: 43_200_000,
      },
    },
    duplicate: {
      is_duplicate: false,
      match_type: null,
      similarity: null,
      original_upload_id: null,
      original_filename: null,
      original_uploaded_at: null,
      original_chapter_number: null,
      original_chapter_title: null,
      original_book_id: null,
      original_book_title: null,
    },
    review: { required: false, review_id: null, reason: null, recommended_keep: null },
  };
  return {
    ...base,
    ...overrides,
    duration: { ...base.duration, ...overrides.duration },
    quality: {
      ...base.quality,
      ...overrides.quality,
      issues: (overrides.quality?.issues as string[] | undefined) ?? base.quality.issues,
      signals: { ...base.quality.signals, ...overrides.quality?.signals },
    },
    duplicate: { ...base.duplicate, ...overrides.duplicate },
    review: { ...base.review, ...overrides.review },
  } as UploadResult;
}
