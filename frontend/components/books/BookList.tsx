"use client";

import { ChevronRight, Library, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { LoadError, Loading } from "@/components/LoadState";
import { ShowMore } from "@/components/ShowMore";
import { StatusBadge } from "@/components/StatusBadge";
import { bookQueryKey, createBook, fetchAuthors, fetchBookPage, PAGE_SIZE, type BookQuery } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { Book, BookSort } from "@/lib/types";
import { useFetch } from "@/lib/useFetch";
import { useDebouncedValue } from "@/lib/useDebouncedValue";
import { useLiveRefresh } from "@/lib/useLive";
import { BookCover } from "./BookCover";
import { QuickCreate } from "./QuickCreate";

const GRID =
  "grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-4 md:grid-cols-[2.5rem_minmax(0,1fr)_5.5rem_5.5rem_11rem_9rem_1rem]";

const SORTS: { value: BookSort; label: string }[] = [
  { value: "recent", label: "Recent activity" },
  { value: "title", label: "Title, A to Z" },
  { value: "created", label: "Newest added" },
];

const CONTROL =
  "h-9 border border-rule-strong bg-paper-raised px-2 text-sm text-ink transition-colors hover:border-ink focus-visible:border-ink";

export function BookList() {
  const router = useRouter();
  const [query, setQueryState] = useState<BookQuery>({ q: "", author: "", sort: "recent" });
  const [limit, setLimit] = useState(PAGE_SIZE);
  // A new search, author or order starts again from the first page.
  const setQuery = (next: BookQuery) => {
    setQueryState(next);
    setLimit(PAGE_SIZE);
  };
  const q = useDebouncedValue(query.q);
  const {
    data: page,
    error,
    loading,
    reload,
    refresh,
  } = useFetch(bookQueryKey({ ...query, q, limit }), fetchBookPage, {
    keepPrevious: true,
  });
  const books = page?.items;
  const { data: authors, refresh: refreshAuthors } = useFetch("authors", fetchAuthors);
  useLiveRefresh(() => {
    refresh();
    refreshAuthors();
  });

  const filtered = query.q.trim() !== "" || query.author !== "";

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-rule pb-4">
        <div className="flex flex-wrap items-center gap-3">
          <label className="relative">
            <span className="sr-only">Search by title or author</span>
            <Search aria-hidden className="pointer-events-none absolute top-2.5 left-2.5 size-4 text-ink-faint" />
            <input
              type="search"
              value={query.q}
              placeholder="Title or author"
              onChange={(event) => setQuery({ ...query, q: event.target.value })}
              className={`${CONTROL} w-56 pl-8 placeholder:text-ink-faint`}
            />
          </label>
          {authors && authors.length > 0 && (
            <label>
              <span className="sr-only">Author</span>
              <select
                value={query.author}
                onChange={(event) => setQuery({ ...query, author: event.target.value })}
                className={CONTROL}
              >
                <option value="">All authors</option>
                {authors.map((a) => (
                  <option key={a.author_id} value={a.author_id}>
                    {a.name} ({a.book_count})
                  </option>
                ))}
              </select>
            </label>
          )}
          <label>
            <span className="sr-only">Sort</span>
            <select
              value={query.sort}
              onChange={(event) => setQuery({ ...query, sort: event.target.value as BookSort })}
              className={CONTROL}
            >
              {SORTS.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="flex flex-wrap items-start gap-3">
          <QuickCreate
            primary
            label="New book"
            field="Book title"
            placeholder="Book title"
            onCreate={async (title) => {
              const created = await createBook({ title });
              router.push(`/books/${created.book_id}`);
            }}
          />
        </div>
      </div>

      {loading ? (
        <Loading label="Loading books" />
      ) : error ? (
        <LoadError message={error} onRetry={reload} />
      ) : !books || books.length === 0 ? (
        <div className="flex items-start gap-3 py-10 text-sm text-ink-muted">
          <Library aria-hidden className="mt-0.5 size-4 shrink-0" />
          <p className="max-w-xl leading-relaxed">
            {filtered
              ? "No books match. Try part of the title or the author's name."
              : "No books yet. Create one with New book, or upload chapters with a book title and the book is made for you."}
          </p>
        </div>
      ) : (
        <>
          <BookTable books={books} />
          <ShowMore
            shown={books.length}
            total={page?.total ?? 0}
            busy={books.length < Math.min(limit, page?.total ?? 0)}
            onMore={() => setLimit(limit + PAGE_SIZE)}
            noun="books"
          />
        </>
      )}
    </div>
  );
}

export function BookTable({ books }: { books: Book[] }) {
  return (
    <>
      <div
        aria-hidden
        className={`${GRID} hidden border-b border-rule py-2 text-xs tracking-[0.08em] text-ink-faint uppercase md:grid`}
      >
        <span />
        <span>Book</span>
        <span>Chapters</span>
        <span>Length</span>
        <span>Status</span>
        <span>Last upload</span>
        <span />
      </div>
      <ul>
        {books.map((book) => (
          <BookRow key={book.book_id} book={book} />
        ))}
      </ul>
    </>
  );
}

function BookRow({ book }: { book: Book }) {
  const attention = book.needs_attention + book.pending_reviews;
  const title = book.title ?? book.book_id;

  return (
    <li className="border-b border-rule">
      <Link href={`/books/${book.book_id}`} className={`${GRID} group py-3 transition-colors hover:bg-paper-raised`}>
        <BookCover title={title} coverUrl={book.cover_url} />
        <span className="min-w-0">
          <span className="block truncate font-serif text-lg leading-snug text-ink">{title}</span>
          <span className="block truncate text-xs text-ink-muted">{book.author || book.book_id}</span>
        </span>
        <span className="hidden font-mono text-sm tabular-nums md:block">{book.chapter_count}</span>
        <span className="hidden font-mono text-sm tabular-nums md:block">
          {book.chapter_count ? book.total_duration : "--"}
        </span>
        <span className="hidden md:block">
          {book.chapter_count === 0 ? (
            <StatusBadge tone="neutral" label="No chapters yet" />
          ) : attention > 0 ? (
            <StatusBadge tone="warn" label={`${attention} need${attention === 1 ? "s" : ""} attention`} />
          ) : (
            <StatusBadge tone="pass" label="Ready" />
          )}
        </span>
        <span className="hidden text-sm text-ink-muted md:block">
          {book.last_upload_at ? formatDateTime(book.last_upload_at) : "--"}
        </span>
        <ChevronRight
          aria-hidden
          className="size-4 text-ink-faint transition-transform group-hover:translate-x-0.5 group-hover:text-ink"
        />
      </Link>
    </li>
  );
}
