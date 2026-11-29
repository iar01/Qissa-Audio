"use client";

import { ImagePlus, LoaderCircle, Trash2Icon } from "lucide-react";
import { useRef, useState, type FormEvent } from "react";
import { fetchLanguages, removeCover, updateBook, uploadCover, type BookChanges } from "@/lib/api";
import { ISBN_EXAMPLE, isbnProblem, keepDashes, withDashes } from "@/lib/isbn";
import type { Book } from "@/lib/types";
import { useFetch } from "@/lib/useFetch";
import { BookCover } from "./BookCover";

const INPUT =
  "mt-1.5 h-10 w-full border border-rule-strong bg-paper-raised px-3 text-sm text-ink placeholder:text-ink-faint transition-colors hover:border-ink-muted";

/** Everything about a book except its chapters. All of it is optional and can change any time. */
export function EditBookPanel({ book, onSaved, onClose }: { book: Book; onSaved: () => void; onClose: () => void }) {
  const { data: languages } = useFetch("languages", fetchLanguages);
  const [title, setTitle] = useState(book.title ?? "");
  const [author, setAuthor] = useState(book.author ?? "");
  const [narrator, setNarrator] = useState(book.narrator ?? "");
  const [publisher, setPublisher] = useState(book.publisher ?? "");
  const [language, setLanguage] = useState(book.language);
  const [isbn, setIsbn] = useState(book.isbn ?? "");
  // True once the person types or pastes a dash: then their dashes are kept as they are.
  const [ownDashes, setOwnDashes] = useState(Boolean(book.isbn));
  const [isbnTouched, setIsbnTouched] = useState(false);
  const isbnError = isbnProblem(isbn);
  const [saving, setSaving] = useState(false);
  const [coverBusy, setCoverBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const changes: BookChanges = {};
      if (title.trim() && title.trim() !== book.title) changes.title = title.trim();
      if (author.trim() !== (book.author ?? "")) changes.author = author.trim() || null;
      if (narrator.trim() !== (book.narrator ?? "")) changes.narrator = narrator.trim() || null;
      if (publisher.trim() !== (book.publisher ?? "")) changes.publisher = publisher.trim() || null;
      if (isbnError) throw new Error(`ISBN: ${isbnError}`);
      if (language !== book.language) changes.language = language;
      if (isbn.trim() !== (book.isbn ?? "")) changes.isbn = isbn.trim() || null;
      if (Object.keys(changes).length > 0) await updateBook(book.book_id, changes);
      onSaved();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the changes.");
    } finally {
      setSaving(false);
    }
  };

  const changeIsbn = (value: string, addedDash: boolean) => {
    const own = value.trim() !== "" && (ownDashes || addedDash);
    setOwnDashes(own);
    setIsbn(own ? keepDashes(value) : withDashes(value));
  };

  const changeCover = async (file: File | undefined) => {
    if (!file) return;
    setCoverBusy(true);
    setError(null);
    try {
      await uploadCover(book.book_id, file);
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the cover.");
    } finally {
      setCoverBusy(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  };

  const dropCover = async () => {
    setCoverBusy(true);
    try {
      await removeCover(book.book_id);
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove the cover.");
    } finally {
      setCoverBusy(false);
    }
  };

  return (
    <form
      onSubmit={(event) => void save(event)}
      aria-label="Book details"
      className="mt-8 grid gap-8 border border-rule bg-paper-raised p-6 md:grid-cols-[8rem_minmax(0,1fr)]"
    >
      <div className="flex flex-col items-start gap-3">
        <BookCover title={title || book.book_id} coverUrl={book.cover_url} size="lg" />
        <input
          ref={fileInput}
          type="file"
          accept="image/jpeg,image/png,image/webp"
          className="sr-only"
          id="cover-file"
          onChange={(event) => void changeCover(event.target.files?.[0])}
        />
        <label
          htmlFor="cover-file"
          className="inline-flex items-center gap-1.5 text-sm text-ink underline decoration-rule-strong underline-offset-4 hover:decoration-ink"
        >
          {coverBusy ? (
            <LoaderCircle aria-hidden className="size-4 animate-spin" />
          ) : (
            <ImagePlus aria-hidden className="size-4" />
          )}
          {book.cover_url ? "Change cover" : "Add cover"}
        </label>
        {book.cover_url && (
          <button
            type="button"
            onClick={() => void dropCover()}
            className="inline-flex items-center gap-1.5 text-sm text-ink-muted hover:text-fail"
          >
            <Trash2Icon aria-hidden className="size-4" />
            Remove
          </button>
        )}
        <p className="text-xs text-ink-faint">JPEG, PNG or WebP, up to 5 MB.</p>
      </div>

      <div className="grid content-start gap-5 sm:grid-cols-2">
        <label className="block">
          <span className="text-sm text-ink">Title</span>
          <input
            type="text"
            value={title}
            maxLength={200}
            required
            onChange={(e) => setTitle(e.target.value)}
            className={INPUT}
          />
        </label>
        <label className="block">
          <span className="text-sm text-ink">Author</span>
          <input
            type="text"
            value={author}
            maxLength={200}
            placeholder="Who wrote it"
            onChange={(e) => setAuthor(e.target.value)}
            className={INPUT}
          />
        </label>

        <p className="border-t border-rule pt-5 text-xs tracking-[0.08em] text-ink-faint uppercase sm:col-span-2">
          For retailers
        </p>
        <label className="block">
          <span className="text-sm text-ink">Narrator</span>
          <input
            type="text"
            value={narrator}
            maxLength={200}
            placeholder="Who reads it"
            onChange={(e) => setNarrator(e.target.value)}
            className={INPUT}
          />
        </label>
        <label className="block">
          <span className="text-sm text-ink">Publisher</span>
          <input
            type="text"
            value={publisher}
            maxLength={200}
            placeholder="Optional"
            onChange={(e) => setPublisher(e.target.value)}
            className={INPUT}
          />
        </label>
        <label className="block">
          <span className="text-sm text-ink">Language</span>
          <select value={language} onChange={(e) => setLanguage(e.target.value)} className={INPUT}>
            {!languages?.some((l) => l.code === language) && <option value={language}>{language}</option>}
            {languages?.map((l) => (
              <option key={l.code} value={l.code}>
                {l.name}
              </option>
            ))}
          </select>
        </label>
        <label className="block">
          <span className="text-sm text-ink">ISBN</span>
          <input
            type="text"
            inputMode="numeric"
            autoComplete="off"
            value={isbn}
            maxLength={17}
            placeholder={ISBN_EXAMPLE}
            aria-invalid={isbnTouched && isbnError ? true : undefined}
            aria-describedby="isbn-help"
            onChange={(e) => changeIsbn(e.target.value, dashCount(e.target.value) > dashCount(isbn))}
            onBlur={() => setIsbnTouched(true)}
            className={`${INPUT} font-mono tabular-nums aria-invalid:border-fail`}
          />
          <span
            id="isbn-help"
            className={`mt-1.5 block text-xs ${isbnTouched && isbnError ? "text-fail" : "text-ink-faint"}`}
          >
            {isbnTouched && isbnError
              ? isbnError
              : "13 digits. Dashes are added as you type; pasted dashes are kept. Apple Books needs one."}
          </span>
        </label>

        <div className="flex flex-wrap items-center gap-4 sm:col-span-2">
          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-2 bg-ink px-4 py-2 text-sm font-medium text-paper transition-colors hover:bg-accent disabled:opacity-60"
          >
            {saving && <LoaderCircle aria-hidden className="size-4 animate-spin" />}
            Save details
          </button>
          <button type="button" onClick={onClose} className="text-sm text-ink-muted hover:text-ink">
            Cancel
          </button>
          {error && <p className="text-sm text-fail">{error}</p>}
        </div>
      </div>
    </form>
  );
}

function dashCount(text: string): number {
  return text.split("-").length - 1;
}
