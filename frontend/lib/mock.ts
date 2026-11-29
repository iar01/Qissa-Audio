/**
 * Development-only stand-in for the FastAPI backend, switched on with
 * NEXT_PUBLIC_API_MOCK=1. It fakes upload progress and returns a plausible
 * result so the UI can be built before the backend exists.
 *
 * Filename hints, to see each state:
 *   "dup"  -> exact duplicate
 *   "near" -> near-duplicate that needs a review
 *   "fail" -> server error
 * Otherwise the bitrate is picked from the filename, so the same file always
 * gives the same result.
 */
import type { UploadOptions } from "./api";
import type { UploadResult } from "./types";
import { formatDuration } from "./format";

const BITRATES = [192, 192, 128, 64];

function hashString(value: string): number {
  let h = 0;
  for (let i = 0; i < value.length; i += 1) h = (h * 31 + value.charCodeAt(i)) >>> 0;
  return h;
}

function fakeId(seed: number): string {
  return `${seed.toString(16).padStart(8, "0")}-0000-4000-8000-000000000000`;
}

function buildResult(file: File, options: UploadOptions): UploadResult {
  const name = file.name.toLowerCase();
  const seed = hashString(file.name + file.size);
  const bitrate = BITRATES[seed % BITRATES.length];
  const sampleRate = bitrate >= 128 ? 44100 : 22050;
  const seconds = Math.max(1, (file.size * 8) / (bitrate * 1000));

  const issues: string[] = [];
  let score = 10;
  if (bitrate < 192) {
    issues.push(`Bitrate is ${bitrate} kbps. Retailers require at least 192 kbps.`);
    score -= bitrate >= 128 ? 2 : 4;
  }
  if (sampleRate !== 44100) {
    issues.push(`Sample rate is ${sampleRate / 1000} kHz. Retailers require 44.1 kHz.`);
    score -= 3;
  }

  const isOutlier = seconds < 60 || seconds > 7200;
  const exact = name.includes("dup");
  const near = !exact && name.includes("near");

  return {
    upload_id: fakeId(seed),
    filename: file.name,
    book_id: options.fields?.bookId ?? null,
    book_title: options.fields?.bookTitle ?? null,
    chapter_number: options.fields?.chapterNumber ?? null,
    chapter_title: options.fields?.chapterTitle ?? null,
    uploaded_at: new Date().toISOString(),
    status: exact ? "duplicate" : near ? "pending_review" : "active",
    sha256: seed.toString(16).padStart(8, "0").repeat(8),
    duration: {
      seconds,
      formatted: formatDuration(seconds),
      is_outlier: isOutlier,
      outlier_reason: isOutlier
        ? seconds < 60
          ? "Shorter than 1 minute. Usually a test clip or a bad export."
          : "Longer than 120 minutes, the retail maximum for one file."
        : null,
    },
    quality: {
      score: Math.max(1, score),
      meets_retail_spec: issues.length === 0,
      issues,
      sound_checked: false,
      signals: {
        bitrate_kbps: bitrate,
        bitrate_mode: "CBR",
        sample_rate_hz: sampleRate,
        channels: 1,
        mpeg_version: "1",
        layer: 3,
        size_bytes: file.size,
      },
    },
    duplicate: {
      is_duplicate: exact,
      match_type: exact ? "exact" : near ? "near" : null,
      similarity: exact ? 1 : near ? 0.94 : null,
      original_upload_id: exact || near ? fakeId(seed + 1) : null,
      original_filename: exact || near ? "chapter-03-take1.mp3" : null,
      original_uploaded_at: exact || near ? new Date(Date.now() - 86_400_000 * 3).toISOString() : null,
      original_chapter_number: exact || near ? 3 : null,
      original_chapter_title: null,
      original_book_id: null,
      original_book_title: null,
    },
    review: {
      required: near,
      review_id: near ? fakeId(seed + 2) : null,
      reason: near ? "near_duplicate" : null,
      recommended_keep: near ? "new" : null,
    },
  };
}

export function mockUpload(file: File, options: UploadOptions = {}): Promise<UploadResult> {
  const { onProgress, signal } = options;
  // Pretend the connection moves about 8 MB per second, with a 1 to 4 second floor.
  const totalMs = Math.min(8000, Math.max(1000 + (hashString(file.name) % 3000), file.size / 8000));

  return new Promise((resolve, reject) => {
    const started = Date.now();
    const timer = setInterval(() => {
      const fraction = Math.min(1, (Date.now() - started) / totalMs);
      onProgress?.(fraction);
      if (fraction < 1) return;
      clearInterval(timer);
      if (file.name.toLowerCase().includes("fail")) {
        reject(new Error("The server could not analyse this file. (mock)"));
      } else {
        resolve(buildResult(file, options));
      }
    }, 120);

    signal?.addEventListener(
      "abort",
      () => {
        clearInterval(timer);
        reject(Object.assign(new Error("Upload cancelled."), { code: "aborted" }));
      },
      { once: true },
    );
  });
}
