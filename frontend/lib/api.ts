import { mockUpload } from "./mock";
import type {
  ApiErrorBody,
  Author,
  AuthorDetail,
  Book,
  BookDetail,
  BookSort,
  HistoryStatus,
  KeepChoice,
  Delivery,
  DeliveryRow,
  DeliveryStatus,
  Readiness,
  RetailerSlug,
  Recording,
  Review,
  ReviewSummary,
  SignedInUser,
  UploadFields,
  UploadPage,
  UploadResult,
} from "./types";

// Empty by default: the browser calls /api on the same origin and Next.js
// rewrites it to FastAPI (see next.config.ts). Set it to talk to the API directly.
const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";
const USE_MOCK = process.env.NEXT_PUBLIC_API_MOCK === "1";

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** Where the sign-in page is. Kept here so proxy.ts and the API client agree. */
export const LOGIN_PATH = "/login";

/**
 * The session ended (signed out in another tab, or it expired): go to the sign-in page and
 * come back here afterwards. Not on the sign-in page itself, which shows its own errors.
 */
function redirectToLogin(): void {
  if (typeof window === "undefined" || window.location.pathname === LOGIN_PATH) return;
  // A full page load, not router.push: this runs outside React, and every part of the page
  // should start again once the visitor is signed back in.
  const target = new URL(LOGIN_PATH, window.location.origin);
  target.searchParams.set("next", window.location.pathname + window.location.search);
  window.location.assign(target.href);
}

/** Upload attempts that wait out a 429 before the error is shown. */
const MAX_RATE_LIMIT_WAITS = 10;

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        reject(new ApiError("aborted", "Upload cancelled.", 0));
      },
      { once: true },
    );
  });
}

export interface UploadOptions {
  fields?: UploadFields;
  onProgress?: (fraction: number) => void;
  signal?: AbortSignal;
}

export type UploadFn = (file: File, options?: UploadOptions) => Promise<UploadResult>;

/**
 * POST /api/upload. Uses XMLHttpRequest rather than fetch because fetch
 * cannot report upload progress.
 *
 * Over the per-user upload limit the server answers 429 before it reads the
 * file; this waits for the Retry-After it gives and sends the file again, so a
 * whole book dropped in at once slows down instead of failing.
 */
export const uploadChapter: UploadFn = async (file, options = {}) => {
  if (USE_MOCK) return mockUpload(file, options);
  for (let attempt = 0; ; attempt++) {
    try {
      return await sendUpload(file, options);
    } catch (error) {
      if (!(error instanceof RateLimited) || attempt >= MAX_RATE_LIMIT_WAITS) {
        throw error instanceof RateLimited ? error.apiError : error;
      }
      options.onProgress?.(0);
      await sleep(error.retryAfterSeconds * 1000, options.signal);
    }
  }
};

class RateLimited extends Error {
  constructor(
    readonly apiError: ApiError,
    readonly retryAfterSeconds: number,
  ) {
    super(apiError.message);
  }
}

function sendUpload(file: File, options: UploadOptions): Promise<UploadResult> {
  const { fields = {}, onProgress, signal } = options;

  return new Promise<UploadResult>((resolve, reject) => {
    if (signal?.aborted) {
      reject(new ApiError("aborted", "Upload cancelled.", 0));
      return;
    }

    const form = new FormData();
    form.append("file", file);
    if (fields.bookId) form.append("book_id", fields.bookId);
    if (fields.bookTitle) form.append("book_title", fields.bookTitle);
    if (fields.chapterNumber !== undefined) form.append("chapter_number", String(fields.chapterNumber));
    if (fields.chapterTitle) form.append("chapter_title", fields.chapterTitle);
    if (fields.allowOtherBook) form.append("allow_other_book", "true");

    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}/api/upload`);
    xhr.responseType = "json";

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress?.(event.loaded / event.total);
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(xhr.response as UploadResult);
        return;
      }
      const body = xhr.response as Partial<ApiErrorBody> | null;
      const error = new ApiError(
        body?.error?.code ?? "http_error",
        body?.error?.message ?? `The server answered with status ${xhr.status}.`,
        xhr.status,
      );
      if (xhr.status === 401) redirectToLogin();
      if (xhr.status === 429) {
        const wait = Number(xhr.getResponseHeader("Retry-After"));
        reject(new RateLimited(error, Number.isFinite(wait) && wait > 0 ? Math.min(wait, 120) : 5));
        return;
      }
      reject(error);
    };

    xhr.onerror = () =>
      reject(new ApiError("network_error", "Could not reach the server. Check that the API is running.", 0));
    xhr.onabort = () => reject(new ApiError("aborted", "Upload cancelled.", 0));

    signal?.addEventListener("abort", () => xhr.abort(), { once: true });
    xhr.send(form);
  });
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (await request<T>(path, init)).body;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<{ body: T; headers: Headers }> {
  const { signal } = init;
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { Accept: "application/json", ...(init.body ? { "Content-Type": "application/json" } : {}) },
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ApiError("network_error", "Could not reach the server. Check that the API is running.", 0);
  }
  const body = (await response.json().catch(() => null)) as unknown;
  if (!response.ok) {
    const err = (body as Partial<ApiErrorBody> | null)?.error;
    if (response.status === 401 && err?.code === "not_signed_in") redirectToLogin();
    throw new ApiError(
      err?.code ?? "http_error",
      err?.message ?? `The server answered with status ${response.status}.`,
      response.status,
    );
  }
  return { body: body as T, headers: response.headers };
}

function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  return requestJson<T>(path, { signal });
}

/** One page of a list route, and how many items match in all (its X-Total-Count header). */
export interface Page<T> {
  items: T[];
  total: number;
}

/** How many rows a list page shows first, and how many more "Show more" adds. */
export const PAGE_SIZE = 50;
/** The most a list route returns at once; enough for every picker on the site. */
const MAX_PAGE = 500;

async function getPage<T>(path: string, signal?: AbortSignal): Promise<Page<T>> {
  const { body, headers } = await request<T[]>(path, { signal });
  const total = Number(headers.get("X-Total-Count"));
  return { items: body, total: Number.isFinite(total) && total > 0 ? total : body.length };
}

export interface BookQuery {
  q: string;
  /** An author_id, or "" for every author. */
  author: string;
  sort: BookSort;
  /** How many to load (PAGE_SIZE, then more each time "Show more" is pressed). */
  limit?: number;
}

/** Stable string key for a book list query, for useFetch. */
export function bookQueryKey(query: BookQuery): string {
  return JSON.stringify(query);
}

function bookParams(query: Partial<BookQuery>, limit: number): string {
  const params = new URLSearchParams({ sort: query.sort ?? "recent", limit: String(limit) });
  if (query.q?.trim()) params.set("q", query.q.trim());
  if (query.author) params.set("author_id", query.author);
  return params.toString();
}

/** GET /api/books, for pickers: up to 500 books, most recent first. The key is "books". */
export function fetchBooks(_key: string, signal?: AbortSignal): Promise<Book[]> {
  if (USE_MOCK) return Promise.resolve([]);
  return getJson<Book[]>(`/api/books?${bookParams({}, MAX_PAGE)}`, signal);
}

/** GET /api/books for the book list: the first `limit` matches and the total. Key: bookQueryKey. */
export function fetchBookPage(key: string, signal?: AbortSignal): Promise<Page<Book>> {
  if (USE_MOCK) return Promise.resolve({ items: [], total: 0 });
  const query = JSON.parse(key) as BookQuery;
  return getPage<Book>(`/api/books?${bookParams(query, query.limit ?? PAGE_SIZE)}`, signal);
}

/** GET /api/authors, A to Z. */
export function fetchAuthors(_key: string, signal?: AbortSignal): Promise<Author[]> {
  if (USE_MOCK) return Promise.resolve([]);
  return getJson<Author[]>("/api/authors", signal);
}

/** GET /api/authors/{authorId}: details and books. */
export function fetchAuthor(authorId: string, signal?: AbortSignal): Promise<AuthorDetail> {
  return getJson<AuthorDetail>(`/api/authors/${encodeURIComponent(authorId)}`, signal);
}

export interface AuthorChanges {
  name?: string;
  bio?: string | null;
  website?: string | null;
}

/** PATCH /api/authors/{authorId}. A new name is shown on every one of the author's books. */
export function updateAuthor(authorId: string, changes: AuthorChanges): Promise<AuthorDetail> {
  return requestJson<AuthorDetail>(`/api/authors/${encodeURIComponent(authorId)}`, {
    method: "PATCH",
    body: JSON.stringify(changes),
  });
}

/** PUT /api/books/{bookId}/chapters/order: every chapter, first to last; they are renumbered. */
export function reorderChapters(bookId: string, uploadIds: string[]): Promise<BookDetail> {
  return requestJson<BookDetail>(`/api/books/${encodeURIComponent(bookId)}/chapters/order`, {
    method: "PUT",
    body: JSON.stringify({ upload_ids: uploadIds }),
  });
}

/** DELETE /api/books/{bookId}: the book and every chapter, for good. */
export function deleteBook(bookId: string): Promise<null> {
  return requestJson<null>(`/api/books/${encodeURIComponent(bookId)}`, { method: "DELETE" });
}

/** PATCH /api/books/{bookId}/chapters/{uploadId}: an empty title removes it. */
export function renameChapter(bookId: string, uploadId: string, title: string): Promise<BookDetail> {
  return requestJson<BookDetail>(`/api/books/${encodeURIComponent(bookId)}/chapters/${encodeURIComponent(uploadId)}`, {
    method: "PATCH",
    body: JSON.stringify({ chapter_title: title.trim() || null }),
  });
}

/** POST .../chapters/{uploadId}/restore-previous: undo an addition, bringing back the earlier version. */
export function restorePreviousChapter(bookId: string, uploadId: string): Promise<BookDetail> {
  return requestJson<BookDetail>(
    `/api/books/${encodeURIComponent(bookId)}/chapters/${encodeURIComponent(uploadId)}/restore-previous`,
    { method: "POST" },
  );
}

/** DELETE /api/books/{bookId}/chapters/{uploadId}: later chapters move up a number. */
export function deleteChapter(bookId: string, uploadId: string): Promise<BookDetail> {
  return requestJson<BookDetail>(`/api/books/${encodeURIComponent(bookId)}/chapters/${encodeURIComponent(uploadId)}`, {
    method: "DELETE",
  });
}

export interface NewBook {
  title: string;
  author?: string;
}

/** POST /api/books. Only the title is required; the ID is made from it. */
export function createBook(book: NewBook): Promise<Book> {
  return requestJson<Book>("/api/books", { method: "POST", body: JSON.stringify(book) });
}

export interface BookChanges {
  title?: string;
  author?: string | null;
  narrator?: string | null;
  publisher?: string | null;
  language?: string;
  isbn?: string | null;
}

export interface Language {
  /** BCP 47, as stored on the book. */
  code: string;
  name: string;
}

/** GET /api/languages: the languages a book can be in. */
export function fetchLanguages(_key: string, signal?: AbortSignal): Promise<Language[]> {
  if (USE_MOCK) return Promise.resolve([{ code: "en", name: "English" }]);
  return getJson<Language[]>("/api/languages", signal);
}

/** PATCH /api/books/{bookId}. Send only what changes. */
export function updateBook(bookId: string, changes: BookChanges): Promise<Book> {
  return requestJson<Book>(`/api/books/${encodeURIComponent(bookId)}`, {
    method: "PATCH",
    body: JSON.stringify(changes),
  });
}

/** PUT /api/books/{bookId}/cover with a JPEG, PNG or WebP image. */
export async function uploadCover(bookId: string, file: File): Promise<Book> {
  const form = new FormData();
  form.append("file", file);
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/books/${encodeURIComponent(bookId)}/cover`, {
      method: "PUT",
      body: form,
    });
  } catch {
    throw new ApiError("network_error", "Could not reach the server. Check that the API is running.", 0);
  }
  const body = (await response.json().catch(() => null)) as unknown;
  if (!response.ok) {
    const err = (body as Partial<ApiErrorBody> | null)?.error;
    throw new ApiError(err?.code ?? "http_error", err?.message ?? "The cover was not saved.", response.status);
  }
  return body as Book;
}

/** DELETE /api/books/{bookId}/cover */
export function removeCover(bookId: string): Promise<Book> {
  return requestJson<Book>(`/api/books/${encodeURIComponent(bookId)}/cover`, { method: "DELETE" });
}

/** GET /api/books/{bookId} */
export function fetchBook(bookId: string, signal?: AbortSignal): Promise<BookDetail> {
  if (USE_MOCK) return Promise.reject(new ApiError("book_not_found", "The mock backend has no books.", 404));
  return getJson<BookDetail>(`/api/books/${encodeURIComponent(bookId)}`, signal);
}

/** Audio URLs from the API are root-relative; prefix them when the API is on another origin. */
export function audioSrc(path: string): string {
  return `${API_BASE}${path}`;
}

export type ReviewFilter = "open" | "resolved";

/** GET /api/reviews?status=open|resolved. The key is the filter. */
export function fetchReviews(status: string, signal?: AbortSignal): Promise<Review[]> {
  if (USE_MOCK) return Promise.resolve([]);
  return getJson<Review[]>(`/api/reviews?status=${encodeURIComponent(status)}`, signal);
}

/** GET /api/reviews/{reviewId} */
export function fetchReview(reviewId: string, signal?: AbortSignal): Promise<Review> {
  if (USE_MOCK) return Promise.reject(new ApiError("review_not_found", "The mock backend has no reviews.", 404));
  return getJson<Review>(`/api/reviews/${encodeURIComponent(reviewId)}`, signal);
}

/** POST /api/reviews/{reviewId}/resolve. Returns the review with both files' new statuses. */
export function resolveReview(reviewId: string, keep: KeepChoice): Promise<Review> {
  return requestJson<Review>(`/api/reviews/${encodeURIComponent(reviewId)}/resolve`, {
    method: "POST",
    body: JSON.stringify({ keep }),
  });
}

/** GET /api/reviews/summary: open decisions and uploads still being checked. */
export function fetchReviewSummary(signal?: AbortSignal): Promise<ReviewSummary> {
  if (USE_MOCK) return Promise.resolve({ open: 0, processing: 0 });
  return getJson<ReviewSummary>("/api/reviews/summary", signal);
}

/** GET /api/uploads/{uploadId}: one upload with its current status. */
export function fetchUpload(uploadId: string, signal?: AbortSignal): Promise<UploadResult> {
  return getJson<UploadResult>(`/api/uploads/${encodeURIComponent(uploadId)}`, signal);
}

/** Where the browser opens the live event stream (see app/api/events/route.ts). */
export const EVENTS_URL = `${API_BASE}/api/events`;
export const LIVE_EVENTS_ENABLED = !USE_MOCK;

export interface HistoryQuery {
  bookId: string;
  status: HistoryStatus;
}

/** Stable string key for a history query, for useFetch. */
export function historyKey(query: HistoryQuery): string {
  return JSON.stringify(query);
}

/** GET /api/uploads. One page, newest first; pass the previous page's next_cursor for more. */
export function fetchUploads(query: HistoryQuery, cursor: string | null, signal?: AbortSignal): Promise<UploadPage> {
  if (USE_MOCK) return Promise.resolve({ items: [], next_cursor: null });
  const params = new URLSearchParams({ limit: "25", status: query.status });
  if (query.bookId) params.set("book_id", query.bookId);
  if (cursor) params.set("cursor", cursor);
  return getJson<UploadPage>(`/api/uploads?${params.toString()}`, signal);
}

/** First page of the history, keyed by historyKey(query). */
export function fetchFirstUploadPage(key: string, signal?: AbortSignal): Promise<UploadPage> {
  return fetchUploads(JSON.parse(key) as HistoryQuery, null, signal);
}

// Recording in the browser -------------------------------------------------------------------

export interface NewRecording {
  bookId: string;
  mimeType: string;
  channels?: 1 | 2;
  chapterNumber?: number;
  chapterTitle?: string;
  /** Add to the end of this finished chapter instead of making a new one. */
  extendsUploadId?: string;
}

export function startRecording(recording: NewRecording): Promise<Recording> {
  return requestJson<Recording>("/api/recordings", {
    method: "POST",
    body: JSON.stringify({
      book_id: recording.bookId,
      mime_type: recording.mimeType,
      channels: recording.channels ?? 1,
      chapter_number: recording.chapterNumber ?? null,
      chapter_title: recording.chapterTitle || null,
      extends_upload_id: recording.extendsUploadId ?? null,
    }),
  });
}

export function fetchRecording(recordingId: string, signal?: AbortSignal): Promise<Recording> {
  return getJson<Recording>(`/api/recordings/${encodeURIComponent(recordingId)}`, signal);
}

export function fetchBookRecordings(bookId: string, signal?: AbortSignal): Promise<Recording[]> {
  return getJson<Recording[]>(`/api/recordings?book_id=${encodeURIComponent(bookId)}`, signal);
}

/** PUT one chunk as raw bytes. Sending the same position again is harmless. */
export async function sendRecordingChunk(
  recordingId: string,
  segment: number,
  seq: number,
  chunk: Blob,
  elapsedMs: number,
): Promise<Recording> {
  let response: Response;
  try {
    response = await fetch(
      `${API_BASE}/api/recordings/${encodeURIComponent(recordingId)}/segments/${segment}/chunks/${seq}?elapsed_ms=${Math.round(elapsedMs)}`,
      {
        method: "PUT",
        body: chunk,
        headers: { Accept: "application/json", "Content-Type": "application/octet-stream" },
      },
    );
  } catch {
    throw new ApiError("network_error", "Could not reach the server.", 0);
  }
  const body = (await response.json().catch(() => null)) as unknown;
  if (!response.ok) {
    const err = (body as Partial<ApiErrorBody> | null)?.error;
    throw new ApiError(err?.code ?? "http_error", err?.message ?? `Status ${response.status}.`, response.status);
  }
  return body as Recording;
}

export function finishRecording(
  recordingId: string,
  chunksPerSegment: number[],
  elapsedMs: number,
): Promise<Recording> {
  return requestJson<Recording>(`/api/recordings/${encodeURIComponent(recordingId)}/finish`, {
    method: "POST",
    body: JSON.stringify({ chunks_per_segment: chunksPerSegment, elapsed_ms: Math.round(elapsedMs) }),
  });
}

/** PATCH /api/recordings/{id}: names the chapter; once finished, the chapter it became too. */
export function renameRecording(recordingId: string, title: string): Promise<Recording> {
  return requestJson<Recording>(`/api/recordings/${encodeURIComponent(recordingId)}`, {
    method: "PATCH",
    body: JSON.stringify({ chapter_title: title.trim() || null }),
  });
}

/** POST /api/recordings/{id}/trim: keep what is saved up to the checkpoint, drop what follows a lost piece. */
export function trimRecording(recordingId: string): Promise<Recording> {
  return requestJson<Recording>(`/api/recordings/${encodeURIComponent(recordingId)}/trim`, { method: "POST" });
}

/** GET /api/recordings/{id}/tail: the last seconds of saved audio, as MP3. */
export function recordingTailUrl(recordingId: string, seconds = 5): string {
  return `${API_BASE}/api/recordings/${encodeURIComponent(recordingId)}/tail?seconds=${seconds}&t=${Date.now()}`;
}

export function reopenRecording(recordingId: string): Promise<Recording> {
  return requestJson<Recording>(`/api/recordings/${encodeURIComponent(recordingId)}/reopen`, { method: "POST" });
}

export function discardRecording(recordingId: string): Promise<null> {
  return requestJson<null>(`/api/recordings/${encodeURIComponent(recordingId)}`, { method: "DELETE" });
}

/** Key for fetchReadiness: the book and the retailer. */
export function readinessKey(bookId: string, retailer: RetailerSlug): string {
  return `${bookId}|${retailer}`;
}

/** GET /api/books/{bookId}/readiness?retailer=. The key comes from readinessKey. */
export function fetchReadiness(key: string, signal?: AbortSignal): Promise<Readiness> {
  const [bookId, retailer] = key.split("|");
  if (USE_MOCK) return Promise.reject(new ApiError("book_not_found", "The mock backend has no books.", 404));
  return getJson<Readiness>(
    `/api/books/${encodeURIComponent(bookId)}/readiness?retailer=${encodeURIComponent(retailer)}`,
    signal,
  );
}

/** What POST /api/books/{bookId}/package answers: where to download the zip. */
export interface PreparedPackage {
  /** A one-time download link, valid for an hour. */
  url: string;
  filename: string;
  /** Checks that failed when it was made. */
  failing: number;
}

/**
 * POST /api/books/{bookId}/package: makes the zip and returns a download link. Errors come back
 * as JSON here, so the page can show them instead of the browser saving them as a file.
 */
export function preparePackage(bookId: string, retailer: RetailerSlug, acceptIssues = false): Promise<PreparedPackage> {
  const query = `retailer=${encodeURIComponent(retailer)}${acceptIssues ? "&accept_issues=true" : ""}`;
  return requestJson<PreparedPackage>(`/api/books/${encodeURIComponent(bookId)}/package?${query}`, {
    method: "POST",
  });
}

/** Starts the browser's download of a prepared package, without leaving the page. */
export function startDownload(prepared: PreparedPackage): void {
  const link = document.createElement("a");
  link.href = `${API_BASE}${prepared.url}`;
  link.download = prepared.filename;
  document.body.append(link);
  link.click();
  link.remove();
}

/** GET /api/books/{bookId}/deliveries: one entry per retailer. The key is the book ID. */
export function fetchBookDeliveries(bookId: string, signal?: AbortSignal): Promise<Delivery[]> {
  if (USE_MOCK) return Promise.resolve([]);
  return getJson<Delivery[]>(`/api/books/${encodeURIComponent(bookId)}/deliveries`, signal);
}

/** PUT /api/books/{bookId}/deliveries/{retailer}. A null status clears it; a rejection needs a note. */
export function setDeliveryStatus(
  bookId: string,
  retailer: RetailerSlug,
  status: DeliveryStatus | null,
  note: string | null = null,
): Promise<Delivery> {
  return requestJson<Delivery>(`/api/books/${encodeURIComponent(bookId)}/deliveries/${retailer}`, {
    method: "PUT",
    body: JSON.stringify({ status, note }),
  });
}

/** PUT /api/books/{bookId}/deliveries/{retailer}/steps: replaces the ticked steps. */
export function setDeliverySteps(bookId: string, retailer: RetailerSlug, done: number[]): Promise<Delivery> {
  return requestJson<Delivery>(`/api/books/${encodeURIComponent(bookId)}/deliveries/${retailer}/steps`, {
    method: "PUT",
    body: JSON.stringify({ done }),
  });
}

/** Stable key for a deliveries query: a status ("none", or "" for all) and how many to load. */
export function deliveriesKey(status: string, limit: number): string {
  return JSON.stringify({ status, limit });
}

/** GET /api/deliveries?status=: the most recently changed rows first, and the total. */
export function fetchDeliveries(key: string, signal?: AbortSignal): Promise<Page<DeliveryRow>> {
  if (USE_MOCK) return Promise.resolve({ items: [], total: 0 });
  const { status, limit } = JSON.parse(key) as { status: string; limit: number };
  const params = new URLSearchParams({ limit: String(limit) });
  if (status) params.set("status", status);
  return getPage<DeliveryRow>(`/api/deliveries?${params.toString()}`, signal);
}

/** POST /api/auth/login. Sets the session cookie; the API never shows it to page scripts. */
export function signIn(email: string, password: string): Promise<SignedInUser> {
  return requestJson<SignedInUser>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

/** POST /api/auth/logout. Ends this browser's session. */
export async function signOut(): Promise<void> {
  await fetch(`${API_BASE}/api/auth/logout`, { method: "POST" }).catch(() => undefined);
}

/** GET /api/auth/me: who is signed in. */
export function fetchMe(signal?: AbortSignal): Promise<SignedInUser> {
  return getJson<SignedInUser>("/api/auth/me", signal);
}
