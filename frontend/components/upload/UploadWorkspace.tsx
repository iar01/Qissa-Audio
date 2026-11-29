"use client";

import { X } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { createBook, fetchBooks } from "@/lib/api";
import { batchHeadline, batchStats } from "@/lib/batch";
import { slugify, slugifyWhileTyping } from "@/lib/slug";
import { moveItem, sortByFilename, stageFiles, type StagedFile } from "@/lib/staging";
import { toast } from "@/lib/toasts";
import { validateFile } from "@/lib/uploadQueue";
import { useFetch } from "@/lib/useFetch";
import { useLiveRefresh } from "@/lib/useLive";
import { UPLOAD_RESET_EVENT } from "@/lib/uploadReset";
import { useUploadQueue } from "@/lib/useUploadQueue";
import { BatchSummary } from "./BatchSummary";
import { BookFields, NEW_BOOK } from "./BookFields";
import { DuplicateDialog } from "./DuplicateDialog";
import { DropZone } from "./DropZone";
import { StagingList } from "./StagingList";
import { UploadQueueList } from "./UploadQueueList";

interface Skipped {
  name: string;
  reason: string;
}

export function UploadWorkspace() {
  const { queue, items } = useUploadQueue();
  const router = useRouter();

  // A new book by default. ?book=<id> (from a book's "Add chapters" button) picks that book
  // instead, until the person chooses.
  const preset = useSearchParams().get("book");
  const [opening, setOpening] = useState(false);
  const [recordError, setRecordError] = useState<string | null>(null);
  const { data: books, refresh: refreshBooks } = useFetch("books", fetchBooks);
  useLiveRefresh(refreshBooks, (message) => message.type !== "review.resolved");
  const [chosen, setChosen] = useState<string | null>(null);
  const choice = chosen ?? (preset && books?.some((b) => b.book_id === preset) ? preset : NEW_BOOK);
  const existing = books?.find((b) => b.book_id === choice);

  const [bookTitle, setBookTitle] = useState("");
  const [bookId, setBookId] = useState("");
  // Once the ID is edited by hand, the title stops overwriting it.
  const [bookIdEdited, setBookIdEdited] = useState(false);
  // Set when Upload is pressed for a new book that has no title yet.
  const [titleMissing, setTitleMissing] = useState(false);
  // Null until typed: an existing book suggests the number after its last chapter.
  const [typedFirst, setTypedFirst] = useState<string | null>(null);
  const firstChapter = typedFirst ?? (existing ? String(existing.next_chapter_number) : "");

  const [staged, setStaged] = useState<StagedFile[]>([]);
  const [skipped, setSkipped] = useState<Skipped[]>([]);

  const resetForm = () => {
    setChosen(null);
    setBookTitle("");
    setBookId("");
    setBookIdEdited(false);
    setTitleMissing(false);
    setTypedFirst(null);
  };

  // Arriving from a book's "Add chapters" (or leaving it for plain "/") starts that choice afresh.
  const [seenPreset, setSeenPreset] = useState(preset);
  if (preset !== seenPreset) {
    setSeenPreset(preset);
    resetForm();
  }

  // Upload or the Qissa name in the header: a fresh page. Files still uploading or being
  // checked carry on; only finished ones are cleared.
  useEffect(() => {
    const onReset = () => {
      resetForm();
      setStaged([]);
      setSkipped([]);
      queue.clearFinished();
    };
    window.addEventListener(UPLOAD_RESET_EVENT, onReset);
    return () => window.removeEventListener(UPLOAD_RESET_EVENT, onReset);
  });

  const stats = batchStats(items);

  // Each finished upload can change a book's next chapter number: fetch the books again.
  const doneCount = items.filter((item) => item.state === "done").length;
  const refreshBooksRef = useRef(refreshBooks);
  useEffect(() => {
    refreshBooksRef.current = refreshBooks;
  });
  useEffect(() => {
    if (doneCount > 0) refreshBooksRef.current();
  }, [doneCount]);

  // One notification when the batch has fully settled, including the background checks.
  const wasSettled = useRef(true);
  useEffect(() => {
    const finished = stats.settled && stats.total > 0;
    if (finished && !wasSettled.current) {
      const { tone, title, body } = batchHeadline(stats);
      const action =
        stats.reviewIds.length > 0
          ? {
              label: stats.reviewIds.length === 1 ? "Make the choice" : `Make ${stats.reviewIds.length} choices`,
              href: stats.reviewIds.length === 1 ? `/reviews/${stats.reviewIds[0]}` : "/reviews",
            }
          : stats.bookIds.length === 1
            ? { label: "Open the book", href: `/books/${stats.bookIds[0]}` }
            : undefined;
      toast({ tone, title, body, action });
    }
    wasSettled.current = stats.settled;
  });

  const parsedFirst = Number.parseInt(firstChapter, 10);
  const startAt = Number.isInteger(parsedFirst) && parsedFirst >= 1 ? parsedFirst : 1;

  const handleBookTitleChange = (value: string) => {
    setBookTitle(value);
    setTitleMissing(false);
    if (!bookIdEdited) setBookId(slugify(value));
  };

  const handleBookIdChange = (value: string) => {
    setBookId(slugifyWhileTyping(value));
    setBookIdEdited(true);
  };

  const handleChoiceChange = (value: string) => {
    setChosen(value);
    setTypedFirst(null);
    setTitleMissing(false);
  };

  const handleFiles = (files: File[]) => {
    const accepted: File[] = [];
    const rejected: Skipped[] = [];
    for (const file of files) {
      const reason = validateFile(file);
      if (reason) rejected.push({ name: file.name, reason });
      else accepted.push(file);
    }
    setSkipped(rejected);
    setStaged((current) => stageFiles(current, accepted));
  };

  /** Recording happens in the studio page of a book, so a new book is created first. */
  const handleRecord = async () => {
    setRecordError(null);
    if (choice === NEW_BOOK && !bookTitle.trim()) {
      setTitleMissing(true);
      return;
    }
    if (!existing && choice !== NEW_BOOK) {
      setRecordError("A recording belongs to a book. Pick a book or start a new one.");
      return;
    }
    setOpening(true);
    try {
      const target = existing ?? (await createBook({ title: bookTitle.trim() }));
      router.push(`/books/${encodeURIComponent(target.book_id)}/record?chapter=${startAt}`);
    } catch (error) {
      setRecordError(error instanceof Error ? error.message : "Could not create the book.");
      setOpening(false);
    }
  };

  const handleUpload = () => {
    // Without a title the files would quietly go in as loose files; ask for one instead.
    if (choice === NEW_BOOK && !slugify(bookId)) {
      setTitleMissing(true);
      return;
    }
    queue.add(
      staged.map((item, index) => ({
        file: item.file,
        chapterNumber: startAt + index,
        chapterTitle: item.title.trim(),
      })),
      existing
        ? { bookId: existing.book_id }
        : choice === NEW_BOOK
          ? { bookId: slugify(bookId), bookTitle: bookTitle.trim() }
          : {},
    );
    // The next batch carries on from the last chapter number. For a book that already exists
    // the server says which number is next once these files land, so files that turn out to
    // be duplicates (and never become chapters) leave no gap.
    if (existing) setTypedFirst(null);
    else if (choice === NEW_BOOK) setTypedFirst(String(startAt + staged.length));
    setStaged([]);
    setSkipped([]);
  };

  return (
    <>
      <div className="mt-10 max-w-3xl">
        <div className="space-y-6">
          <BookFields
            books={books}
            choice={choice}
            bookTitle={bookTitle}
            bookId={bookId}
            bookIdEdited={bookIdEdited}
            titleMissing={titleMissing}
            firstChapter={firstChapter}
            onChoiceChange={handleChoiceChange}
            onBookTitleChange={handleBookTitleChange}
            onBookIdChange={handleBookIdChange}
            onBookIdEdit={() => setBookIdEdited(true)}
            onFirstChapterChange={setTypedFirst}
          />

          <DropZone onFiles={handleFiles} onRecord={() => void handleRecord()} recordBusy={opening} />
          {recordError && (
            <p role="alert" className="-mt-3 text-sm text-fail">
              {recordError}
            </p>
          )}

          {skipped.length > 0 && (
            <div role="status" className="flex items-start justify-between gap-4 bg-warn-soft px-4 py-3 text-sm">
              <div>
                <p className="font-medium text-warn">
                  {skipped.length === 1 ? "1 file was skipped" : `${skipped.length} files were skipped`}
                </p>
                <ul className="mt-1 space-y-0.5 text-ink-muted">
                  {skipped.map((s) => (
                    <li key={s.name}>
                      <span className="font-mono text-[0.8125rem] text-ink">{s.name}</span>: {s.reason}
                    </li>
                  ))}
                </ul>
              </div>
              <button
                type="button"
                aria-label="Dismiss"
                onClick={() => setSkipped([])}
                className="inline-flex size-7 shrink-0 items-center justify-center text-ink-muted hover:text-ink"
              >
                <X aria-hidden className="size-4" />
              </button>
            </div>
          )}

          {staged.length > 0 && (
            <StagingList
              items={staged}
              firstChapter={startAt}
              onTitleChange={(id, title) =>
                setStaged((current) => current.map((s) => (s.id === id ? { ...s, title } : s)))
              }
              onMove={(from, to) => setStaged((current) => moveItem(current, from, to))}
              onRemove={(id) => setStaged((current) => current.filter((s) => s.id !== id))}
              onSortByFilename={() => setStaged((current) => sortByFilename(current))}
              onClear={() => setStaged([])}
              onUpload={handleUpload}
              onAddFiles={handleFiles}
            />
          )}
        </div>
      </div>

      <DuplicateDialog items={items} onAddAnyway={(id) => queue.addToBookAnyway(id)} />

      <BatchSummary
        stats={stats}
        onRetryFailed={() => {
          for (const item of items) if (item.state === "failed") queue.retry(item.id);
        }}
      />

      <UploadQueueList
        items={items}
        onCancel={(id) => queue.cancel(id)}
        onRetry={(id) => queue.retry(id)}
        onRemove={(id) => queue.remove(id)}
        onClearFinished={() => queue.clearFinished()}
      />
    </>
  );
}
