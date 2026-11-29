"use client";

import { BookPlus, Check, ChevronsUpDown, Files, PencilLine, Search, TriangleAlert } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { BookCover } from "@/components/books/BookCover";
import { cn } from "@/lib/cn";
import { MAX_BOOK_ID_LENGTH } from "@/lib/slug";
import type { Book } from "@/lib/types";

export const NO_BOOK = "";
export const NEW_BOOK = "__new__";

interface BookFieldsProps {
  books: Book[] | undefined;
  /** NO_BOOK, NEW_BOOK or an existing book's ID. */
  choice: string;
  bookTitle: string;
  bookId: string;
  bookIdEdited: boolean;
  /** Upload was pressed for a new book with no title. */
  titleMissing?: boolean;
  firstChapter: string;
  onChoiceChange: (value: string) => void;
  onBookTitleChange: (value: string) => void;
  onBookIdChange: (value: string) => void;
  onBookIdEdit: () => void;
  onFirstChapterChange: (value: string) => void;
}

interface Option {
  value: string;
  title: string;
  meta: string;
  art: ReactNode;
}

/**
 * Where the files go, shown as one card: the destination's cover, its name and
 * the chapter the files start at. "Change" opens a searchable list of books.
 */
export function BookFields(props: BookFieldsProps) {
  const { books, choice, onChoiceChange } = props;
  const [open, setOpen] = useState(false);
  const existing = books?.find((b) => b.book_id === choice);
  const wrapperRef = useRef<HTMLDivElement>(null);

  // Close the list on a click anywhere else.
  useEffect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent) => {
      if (!wrapperRef.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    return () => document.removeEventListener("pointerdown", onPointer);
  }, [open]);

  return (
    <div ref={wrapperRef} className="relative">
      <p className="text-xs font-medium tracking-[0.14em] text-ink-muted uppercase">Destination</p>

      <div className="mt-2 flex items-start gap-4 border border-rule bg-paper-raised p-4">
        <DestinationArt choice={choice} existing={existing} bookTitle={props.bookTitle} />
        <div className="min-w-0 flex-1">
          <Details {...props} existing={existing} />
        </div>
        <button
          type="button"
          aria-haspopup="listbox"
          aria-expanded={open}
          onClick={() => setOpen((value) => !value)}
          className="inline-flex h-8 shrink-0 items-center gap-1.5 border border-rule-strong px-2.5 text-sm text-ink hover:border-ink"
        >
          Change
          <ChevronsUpDown aria-hidden className="size-3.5 text-ink-faint" />
        </button>
      </div>

      {open && (
        <Picker
          books={books}
          choice={choice}
          onPick={(value) => {
            onChoiceChange(value);
            setOpen(false);
          }}
          onClose={() => setOpen(false)}
        />
      )}
    </div>
  );
}

function LooseArt() {
  return (
    <span className="flex h-14 w-10 shrink-0 items-center justify-center border border-dashed border-rule-strong text-ink-faint">
      <Files aria-hidden className="size-4" />
    </span>
  );
}

function NewArt() {
  return (
    <span className="flex h-14 w-10 shrink-0 items-center justify-center border border-ink text-ink">
      <BookPlus aria-hidden className="size-4" />
    </span>
  );
}

function DestinationArt({
  choice,
  existing,
  bookTitle,
}: {
  choice: string;
  existing: Book | undefined;
  bookTitle: string;
}) {
  if (existing) return <BookCover title={existing.title ?? existing.book_id} coverUrl={existing.cover_url} />;
  if (choice === NEW_BOOK) {
    // The placeholder cover fills in with the title's initials as it is typed.
    return bookTitle.trim() ? <BookCover title={bookTitle} coverUrl={null} /> : <NewArt />;
  }
  return <LooseArt />;
}

const chapterInputClass =
  "w-14 border-0 border-b border-rule-strong bg-transparent px-1 text-center font-mono text-sm text-ink tabular-nums focus-visible:border-accent focus-visible:outline-none";

function Details({
  choice,
  existing,
  bookTitle,
  bookId,
  bookIdEdited,
  titleMissing,
  firstChapter,
  onBookTitleChange,
  onBookIdChange,
  onBookIdEdit,
  onFirstChapterChange,
}: BookFieldsProps & { existing: Book | undefined }) {
  const chapterField = (
    <label className="inline-flex items-baseline gap-2 text-sm text-ink-muted">
      Starts at chapter
      <input
        type="number"
        inputMode="numeric"
        min={1}
        value={firstChapter}
        placeholder="1"
        onChange={(event) => onFirstChapterChange(event.target.value)}
        className={chapterInputClass}
      />
    </label>
  );

  if (existing) {
    const count = existing.chapter_count;
    const next = existing.next_chapter_number;
    const typed = Number.parseInt(firstChapter, 10);
    return (
      <>
        <p className="text-xs text-ink-faint">Adding to</p>
        <p className="truncate font-serif text-xl leading-snug text-ink">{existing.title ?? existing.book_id}</p>
        <div className="mt-1.5 flex flex-wrap items-baseline gap-x-4 gap-y-1">
          {chapterField}
          <span className="text-xs text-ink-faint">
            {existing.author ? `${existing.author}, ` : ""}
            {count === 0 ? "no chapters yet" : `${count} ${count === 1 ? "chapter" : "chapters"} so far`}
          </span>
        </div>
        {Number.isInteger(typed) && typed !== next && (
          <p className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-warn">
            <TriangleAlert aria-hidden className="size-3.5 shrink-0" />
            {typed > next
              ? `Chapter ${next} is next. Starting at ${typed} leaves ${
                  typed - 1 === next ? `chapter ${next}` : `chapters ${next} to ${typed - 1}`
                } empty.`
              : `Chapter ${typed} already has a file. These files would wait for you to choose which to keep.`}
            <button
              type="button"
              onClick={() => onFirstChapterChange(String(next))}
              className="text-ink underline decoration-rule-strong underline-offset-4 hover:decoration-ink"
            >
              Start at {next}
            </button>
          </p>
        )}
      </>
    );
  }

  if (choice === NEW_BOOK) {
    return (
      <>
        <p className="text-xs text-ink-faint">New book</p>
        <input
          type="text"
          aria-label="Title of the new book"
          value={bookTitle}
          maxLength={200}
          autoComplete="off"
          placeholder="Give it a title"
          aria-invalid={titleMissing || undefined}
          aria-describedby={titleMissing ? "book-title-missing" : undefined}
          onChange={(event) => onBookTitleChange(event.target.value)}
          className={cn(
            "w-full border-0 border-b bg-transparent pb-0.5 font-serif text-xl leading-snug text-ink placeholder:text-ink-faint focus-visible:border-accent focus-visible:outline-none",
            titleMissing ? "border-fail" : "border-rule-strong",
          )}
        />
        {titleMissing && (
          <p id="book-title-missing" role="alert" className="mt-1 text-xs text-fail">
            Give the new book a title, or press Change to add the files to a book you already have.
          </p>
        )}
        <div className="mt-1.5 flex flex-wrap items-baseline gap-x-4 gap-y-1">
          {chapterField}
          {bookId && (
            <span className="inline-flex items-center gap-1.5 text-xs text-ink-faint">
              ID
              {bookIdEdited ? (
                <input
                  type="text"
                  aria-label="Book ID"
                  value={bookId}
                  maxLength={MAX_BOOK_ID_LENGTH}
                  autoComplete="off"
                  spellCheck={false}
                  onChange={(event) => onBookIdChange(event.target.value)}
                  className="h-6 w-48 border-0 border-b border-rule-strong bg-transparent px-1 font-mono text-xs text-ink focus-visible:border-accent focus-visible:outline-none"
                />
              ) : (
                <>
                  <span className="font-mono">{bookId}</span>
                  <button
                    type="button"
                    onClick={onBookIdEdit}
                    aria-label="Edit the book ID"
                    className="inline-flex items-center text-ink-muted hover:text-ink"
                  >
                    <PencilLine aria-hidden className="size-3" />
                  </button>
                </>
              )}
            </span>
          )}
        </div>
      </>
    );
  }

  return (
    <>
      <p className="text-xs text-ink-faint">No book</p>
      <p className="font-serif text-xl leading-snug text-ink">Loose files</p>
      <p className="mt-1.5 text-sm text-ink-muted">
        Each file is checked on its own for quality, length and exact copies.
      </p>
    </>
  );
}

/** The list behind "Change": search, then loose files, a new book and every book. */
function Picker({
  books,
  choice,
  onPick,
  onClose,
}: {
  books: Book[] | undefined;
  choice: string;
  onPick: (value: string) => void;
  onClose: () => void;
}) {
  const listId = useId();
  const [filter, setFilter] = useState("");
  const needle = filter.trim().toLowerCase();

  const fixed: Option[] = [
    { value: NO_BOOK, title: "Loose files", meta: "No book", art: <LooseArt /> },
    { value: NEW_BOOK, title: "New book", meta: "Name it after choosing", art: <NewArt /> },
  ];
  const bookOptions: Option[] = (books ?? [])
    .filter(
      (b) =>
        !needle ||
        (b.title ?? b.book_id).toLowerCase().includes(needle) ||
        (b.author ?? "").toLowerCase().includes(needle),
    )
    .map((b) => {
      const title = b.title ?? b.book_id;
      const chapters = b.chapter_count === 0 ? "Empty" : `${b.chapter_count} ch.`;
      return {
        value: b.book_id,
        title,
        meta: b.author ? `${b.author}, ${chapters}` : chapters,
        art: <BookCover title={title} coverUrl={b.cover_url} />,
      };
    });
  const options = needle ? bookOptions : [...fixed, ...bookOptions];

  const [active, setActive] = useState(() =>
    Math.max(
      0,
      options.findIndex((o) => o.value === choice),
    ),
  );
  const current = Math.min(active, Math.max(0, options.length - 1));
  const listRef = useRef<HTMLUListElement>(null);

  useEffect(() => {
    listRef.current?.querySelector(`[data-index="${current}"]`)?.scrollIntoView({ block: "nearest" });
  }, [current]);

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive(Math.min(current + 1, options.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive(Math.max(current - 1, 0));
    } else if (event.key === "Enter") {
      event.preventDefault();
      const option = options[current];
      if (option) onPick(option.value);
    } else if (event.key === "Escape") {
      onClose();
    }
  }

  return (
    <div className="absolute inset-x-0 z-20 mt-1 border border-ink bg-paper-raised shadow-[0_12px_32px_-12px_rgb(0_0_0/0.35)]">
      <label className="flex items-center gap-2 border-b border-rule px-3">
        <Search aria-hidden className="size-4 text-ink-faint" />
        <span className="sr-only">Find a book</span>
        <input
          type="search"
          role="combobox"
          aria-expanded
          aria-controls={listId}
          aria-activedescendant={options[current] ? `${listId}-${current}` : undefined}
          autoFocus
          value={filter}
          placeholder="Find a book by title or author"
          onChange={(event) => {
            setFilter(event.target.value);
            setActive(0);
          }}
          onKeyDown={onKeyDown}
          className="h-11 flex-1 bg-transparent text-sm text-ink placeholder:text-ink-faint focus-visible:outline-none"
        />
      </label>

      <ul ref={listRef} id={listId} role="listbox" aria-label="Destination" className="max-h-80 overflow-y-auto py-1">
        {options.map((option, index) => {
          const selected = option.value === choice;
          return (
            <li
              key={option.value || "loose"}
              id={`${listId}-${index}`}
              data-index={index}
              role="option"
              aria-selected={selected}
              onPointerMove={() => setActive(index)}
              onClick={() => onPick(option.value)}
              className={cn(
                "flex cursor-pointer items-center gap-3 px-3 py-2",
                index === current && "bg-paper-sunken",
                !needle && index === fixed.length && "mt-1 border-t border-rule pt-3",
              )}
            >
              {option.art}
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm text-ink">{option.title}</span>
                <span className="block truncate text-xs text-ink-faint">{option.meta}</span>
              </span>
              {selected && <Check aria-hidden className="size-4 text-accent" />}
            </li>
          );
        })}
        {options.length === 0 && (
          <li className="px-3 py-6 text-center text-sm text-ink-faint">
            No book matches &ldquo;{filter.trim()}&rdquo;.
          </li>
        )}
      </ul>
    </div>
  );
}
