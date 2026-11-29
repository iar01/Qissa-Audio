"use client";

import {
  ArrowLeft,
  ArrowRight,
  ArrowUpDown,
  AudioLines,
  Check,
  ListPlus,
  LoaderCircle,
  Mic,
  Pause,
  PencilLine,
  Play,
  Trash,
  Undo2,
  Upload,
} from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useRef, useState, type ReactNode } from "react";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { DragGrip } from "@/components/DragGrip";
import { ExplainedBadge } from "@/components/ExplainedBadge";
import { LoadError, Loading } from "@/components/LoadState";
import { QualityMeter } from "@/components/QualityMeter";
import {
  deleteBook,
  deleteChapter,
  fetchBook,
  renameChapter,
  reorderChapters,
  restorePreviousChapter,
} from "@/lib/api";
import { cn } from "@/lib/cn";
import { formatChapter } from "@/lib/format";
import { moveItem } from "@/lib/staging";
import { toast } from "@/lib/toasts";
import type { Chapter } from "@/lib/types";
import { useFetch } from "@/lib/useFetch";
import { useLiveRefresh } from "@/lib/useLive";
import { UnfinishedRecordings } from "@/components/record/UnfinishedRecordings";
import { useRowDrag } from "@/lib/useRowDrag";
import { chapterVerdict, matchSentence } from "@/lib/verdict";
import { AudioPlayer } from "./AudioPlayer";
import { BookCover } from "./BookCover";
import { DeliveryPanel } from "./DeliveryPanel";
import { EditBookPanel } from "./EditBookPanel";

const GRID =
  "grid grid-cols-[2.5rem_minmax(0,1fr)_auto] items-center gap-x-4 md:grid-cols-[2.5rem_3rem_minmax(0,1fr)_5rem_8rem_17rem]";

/** Index of the next chosen chapter after `from`, skipping files still waiting for a choice. */
function nextPlayable(chapters: Chapter[], from: number, step: 1 | -1): number | null {
  for (let i = from + step; i >= 0 && i < chapters.length; i += step) {
    if (chapters[i].status === "active") return i;
  }
  return null;
}

export function BookDetail() {
  const { bookId } = useParams<{ bookId: string }>();
  const { data: book, error, loading, reload, refresh } = useFetch(bookId, fetchBook);
  useLiveRefresh(refresh, (message) => message.type === "resync" || message.book_id === bookId);
  const audioRef = useRef<HTMLAudioElement>(null);
  const [current, setCurrent] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [editing, setEditing] = useState(false);
  const [arranging, setArranging] = useState(false);
  const [saving, setSaving] = useState(false);
  const [arrangeError, setArrangeError] = useState<string | null>(null);
  // The chapter whose title is being edited in place, and the text so far.
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null);
  // A chapter whose addition at the end is being undone.
  const [undoing, setUndoing] = useState<Chapter | null>(null);
  const drag = useRowDrag();
  const router = useRouter();
  // What the delete dialog is asking about: the whole book, or one chapter.
  const [deleting, setDeleting] = useState<{ kind: "book" } | { kind: "chapter"; chapter: Chapter } | null>(null);
  // The order just chosen, shown at once while it saves. Cleared when the book reloads.
  const [order, setOrder] = useState<string[] | null>(null);
  const [shownBook, setShownBook] = useState(book);
  if (book !== shownBook) {
    setShownBook(book);
    setOrder(null);
  }

  if (loading)
    return (
      <Shell>
        <Loading label="Loading book" />
      </Shell>
    );
  if (error || !book)
    return (
      <Shell>
        <LoadError message={error ?? "Book not found."} onRetry={reload} />
      </Shell>
    );

  const chapters = order ? order.flatMap((id) => book.chapters.filter((c) => c.upload_id === id)) : book.chapters;
  const title = book.title ?? book.book_id;
  const chapter = current == null ? null : chapters[current];
  const first = nextPlayable(chapters, -1, 1) ?? 0;
  const activeCount = chapters.filter((c) => c.status === "active").length;
  const waiting = chapters.length - activeCount;

  const playAt = (index: number) => {
    if (index === current) {
      const audio = audioRef.current;
      if (audio?.paused) void audio.play();
      else audio?.pause();
      return;
    }
    setCurrent(index);
  };

  const toggleArranging = () => {
    // Stop playback: the order is about to change under the player.
    audioRef.current?.pause();
    setCurrent(null);
    setArrangeError(null);
    setArranging((value) => !value);
  };

  /** Moves a chapter to a new place; the server renumbers every chapter from 1. */
  const reorder = async (from: number, to: number) => {
    if (saving || to < 0 || to >= chapters.length || from === to) return;
    const ids = moveItem(
      chapters.map((c) => c.upload_id),
      from,
      to,
    );
    setOrder(ids);
    setSaving(true);
    setArrangeError(null);
    try {
      await reorderChapters(book.book_id, ids);
      refresh();
    } catch (err) {
      setOrder(null);
      setArrangeError(err instanceof Error ? err.message : "Could not save the new order.");
    } finally {
      setSaving(false);
    }
  };

  const saveTitle = async () => {
    if (!renaming) return;
    const target = renaming;
    setRenaming(null);
    const before = book.chapters.find((c) => c.upload_id === target.id)?.chapter_title ?? "";
    if (target.title.trim() === before) return;
    try {
      await renameChapter(book.book_id, target.id, target.title);
      refresh();
    } catch (err) {
      toast({
        tone: "fail",
        title: "The title was not saved",
        body: err instanceof Error ? err.message : "Try again.",
      });
    }
  };

  const previous = current == null ? null : nextPlayable(chapters, current, -1);
  const next = current == null ? null : nextPlayable(chapters, current, 1);

  return (
    <Shell withPlayer={chapter != null}>
      <Link
        href="/books"
        className="inline-flex items-center gap-1.5 text-sm text-ink-muted transition-colors hover:text-ink"
      >
        <ArrowLeft aria-hidden className="size-4" />
        All books
      </Link>

      <header className="mt-6 flex flex-wrap items-end justify-between gap-6">
        <div className="flex min-w-0 items-end gap-5">
          <BookCover title={title} coverUrl={book.cover_url} size="md" />
          <div className="min-w-0">
            <h1 className="font-serif text-4xl leading-[1.1] tracking-tight">{title}</h1>
            <p className="mt-3 text-sm text-ink-muted">
              {book.author && (
                <>
                  by{" "}
                  {book.author_id ? (
                    <Link
                      href={`/authors/${book.author_id}`}
                      className="text-ink underline decoration-rule-strong underline-offset-4 hover:decoration-ink"
                    >
                      {book.author}
                    </Link>
                  ) : (
                    <span className="text-ink">{book.author}</span>
                  )}
                  <span className="mx-2 text-rule-strong">/</span>
                </>
              )}
              {activeCount} {activeCount === 1 ? "chapter" : "chapters"}
              <span className="mx-2 text-rule-strong">/</span>
              <span className="font-mono tabular-nums">{book.total_duration}</span>
              {waiting > 0 && (
                <>
                  <span className="mx-2 text-rule-strong">/</span>
                  <span className="text-warn">{waiting} waiting for your choice</span>
                </>
              )}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            aria-expanded={editing}
            onClick={() => setEditing((value) => !value)}
            className="inline-flex items-center gap-2 border border-rule-strong px-4 py-2 text-sm text-ink transition-colors hover:border-ink"
          >
            <PencilLine aria-hidden className="size-4" />
            Edit details
          </button>
          <button
            type="button"
            onClick={() => setDeleting({ kind: "book" })}
            className="inline-flex items-center gap-2 border border-rule-strong px-4 py-2 text-sm text-fail transition-colors hover:border-fail"
          >
            <Trash aria-hidden className="size-4" />
            Delete book
          </button>
          <Link
            href={`/?book=${encodeURIComponent(book.book_id)}`}
            className="inline-flex items-center gap-2 border border-ink px-4 py-2 text-sm text-ink transition-colors hover:bg-ink hover:text-paper"
          >
            <Upload aria-hidden className="size-4" />
            Add chapters
          </Link>
          <Link
            href={`/books/${encodeURIComponent(book.book_id)}/record`}
            className="inline-flex items-center gap-2 border border-ink px-4 py-2 text-sm text-ink transition-colors hover:bg-ink hover:text-paper"
          >
            <Mic aria-hidden className="size-4" />
            Record chapter
          </Link>
          {activeCount > 0 && (
            <button
              type="button"
              onClick={() => playAt(current ?? first)}
              className="inline-flex items-center gap-2 bg-ink px-4 py-2 text-sm font-medium text-paper transition-colors hover:bg-accent"
            >
              {playing ? <Pause aria-hidden className="size-4" /> : <Play aria-hidden className="size-4" />}
              {playing ? "Pause" : current == null ? "Play from the start" : "Resume"}
            </button>
          )}
        </div>
      </header>

      {editing && <EditBookPanel book={book} onSaved={refresh} onClose={() => setEditing(false)} />}

      <UnfinishedRecordings bookId={book.book_id} />

      <ConfirmDialog
        open={deleting != null}
        title={deleting?.kind === "chapter" ? "Delete this chapter?" : "Delete this book?"}
        confirmLabel={deleting?.kind === "chapter" ? "Delete chapter" : "Delete book"}
        onClose={() => setDeleting(null)}
        onConfirm={async () => {
          audioRef.current?.pause();
          setCurrent(null);
          if (deleting?.kind === "chapter") {
            const gone = deleting.chapter;
            await deleteChapter(book.book_id, gone.upload_id);
            setDeleting(null);
            refresh();
            toast({ tone: "pass", title: "Chapter deleted", body: gone.chapter_title ?? gone.filename });
          } else {
            await deleteBook(book.book_id);
            setDeleting(null);
            toast({ tone: "pass", title: "Book deleted", body: title });
            router.push("/books");
          }
        }}
      >
        {deleting?.kind === "chapter" ? (
          <p>
            Chapter {formatChapter(chapters.findIndex((c) => c.upload_id === deleting.chapter.upload_id) + 1)},{" "}
            <span className="text-ink">{deleting.chapter.chapter_title ?? deleting.chapter.filename}</span>, and its
            audio file will be deleted. The chapters after it move up one number.
          </p>
        ) : (
          <p>
            <span className="text-ink">{title}</span> and all {chapters.length}{" "}
            {chapters.length === 1 ? "file" : "files"} uploaded to it will be deleted, with their audio and any waiting
            choices. Its author stays.
          </p>
        )}
      </ConfirmDialog>

      <ConfirmDialog
        open={undoing != null}
        title="Undo the addition?"
        confirmLabel="Go back"
        onClose={() => setUndoing(null)}
        onConfirm={async () => {
          if (!undoing) return;
          audioRef.current?.pause();
          setCurrent(null);
          await restorePreviousChapter(book.book_id, undoing.upload_id);
          setUndoing(null);
          refresh();
          toast({ tone: "pass", title: "Earlier version restored", body: undoing.chapter_title ?? undoing.filename });
        }}
      >
        <p>
          <span className="text-ink">{undoing?.chapter_title ?? undoing?.filename}</span> goes back to the version
          before audio was added to its end. The longer version stays in the upload history.
        </p>
      </ConfirmDialog>

      {chapters.length === 0 && (
        <div className="mt-10 border-t-2 border-ink py-12 text-center">
          <p className="font-serif text-xl">No chapters yet</p>
          <p className="mx-auto mt-2 max-w-md text-sm leading-relaxed text-ink-muted">
            Upload the chapters whenever they are ready. Each one is checked against the retail spec and compared with
            the rest of the book.
          </p>
          <Link
            href={`/?book=${encodeURIComponent(book.book_id)}`}
            className="mt-6 inline-flex items-center gap-2 bg-ink px-4 py-2.5 text-sm font-medium text-paper transition-colors hover:bg-accent"
          >
            <Upload aria-hidden className="size-4" />
            Upload the first chapters
          </Link>
        </div>
      )}

      {activeCount > 1 && (
        <div className="mt-10 flex flex-wrap items-center justify-end gap-x-4 gap-y-1 text-sm">
          {arrangeError && <p className="text-fail">{arrangeError}</p>}
          {arranging && !arrangeError && (
            <p className="text-ink-faint">Drag a chapter to its new place. Numbers follow the order.</p>
          )}
          {waiting > 0 ? (
            <p className="text-ink-faint">Make the waiting choices first to rearrange the chapters.</p>
          ) : (
            <button
              type="button"
              aria-pressed={arranging}
              onClick={toggleArranging}
              className="inline-flex items-center gap-1.5 text-ink underline decoration-rule-strong underline-offset-4 hover:decoration-ink"
            >
              {arranging ? <Check aria-hidden className="size-4" /> : <ArrowUpDown aria-hidden className="size-4" />}
              {arranging ? "Done rearranging" : "Rearrange chapters"}
            </button>
          )}
        </div>
      )}

      <div
        className={cn("border-t-2 border-ink", activeCount > 1 ? "mt-3" : "mt-10", chapters.length === 0 && "hidden")}
      >
        <div
          aria-hidden
          className={`${GRID} hidden border-b border-rule py-2 text-xs tracking-[0.08em] text-ink-faint uppercase md:grid`}
        >
          <span />
          <span>Ch.</span>
          <span>Title</span>
          <span>Length</span>
          <span>Quality</span>
          <span>Status</span>
        </div>
        <ol>
          {chapters.map((c, index) => {
            const isCurrent = index === current;
            const verdict = chapterVerdict(c);
            const name = c.chapter_title ?? c.filename;
            return (
              <li
                key={c.upload_id}
                aria-current={isCurrent ? "true" : undefined}
                draggable={arranging && !saving}
                {...(arranging ? drag.rowProps(index, (from, to) => void reorder(from, to)) : {})}
                className={cn(
                  `${GRID} border-b border-rule py-3`,
                  isCurrent && "bg-paper-raised",
                  c.status === "pending_review" && "text-ink-muted",
                  arranging && "bg-paper-raised",
                  arranging && drag.draggingIndex === index && "opacity-40",
                  arranging && drag.dropLine(index),
                )}
              >
                {arranging ? (
                  <DragGrip
                    label={`Move ${name}`}
                    disabled={saving}
                    onStep={(step) => void reorder(index, index + step)}
                  />
                ) : (
                  <button
                    type="button"
                    onClick={() => playAt(index)}
                    aria-label={isCurrent && playing ? `Pause ${name}` : `Play ${name}`}
                    className={cn(
                      "inline-flex size-9 items-center justify-center border transition-colors",
                      isCurrent
                        ? "border-ink bg-ink text-paper hover:border-accent hover:bg-accent"
                        : "border-rule-strong text-ink-muted hover:border-ink hover:text-ink",
                    )}
                  >
                    {isCurrent && playing ? (
                      <Pause aria-hidden className="size-4" />
                    ) : (
                      <Play aria-hidden className="size-4 translate-x-px" />
                    )}
                  </button>
                )}
                <span className="hidden font-mono text-sm text-ink-faint tabular-nums md:block">
                  {/* The place in the list, so the numbers always run 1, 2, 3 with no gaps. */}
                  {formatChapter(index + 1)}
                </span>
                <span className="min-w-0">
                  {renaming?.id === c.upload_id ? (
                    <input
                      type="text"
                      autoFocus
                      aria-label={`Title of ${name}`}
                      value={renaming.title}
                      maxLength={200}
                      placeholder="Chapter title"
                      onChange={(e) => setRenaming({ id: c.upload_id, title: e.target.value })}
                      onBlur={() => void saveTitle()}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") e.currentTarget.blur();
                        if (e.key === "Escape") setRenaming(null);
                      }}
                      className="h-9 w-full border border-rule-strong bg-paper-raised px-2 font-serif text-lg text-ink"
                    />
                  ) : (
                    <span className="flex items-center gap-2">
                      {isCurrent && playing && <AudioLines aria-hidden className="size-4 shrink-0 text-accent" />}
                      <span className="truncate font-serif text-lg leading-snug text-ink">{name}</span>
                    </span>
                  )}
                  {c.chapter_title && (
                    <span className="block truncate font-mono text-xs text-ink-faint">{c.filename}</span>
                  )}
                  {c.status === "pending_review" && c.matches && (
                    <span className="block truncate text-xs text-warn">{matchSentence(c.matches)}</span>
                  )}
                </span>
                <span className="font-mono text-sm tabular-nums md:block">{c.duration}</span>
                <span className="hidden md:block">
                  <QualityMeter score={c.quality_score} />
                </span>
                {arranging ? (
                  <span className="flex items-center gap-2 text-xs text-ink-faint">
                    {saving && index === 0 ? (
                      <>
                        <LoaderCircle aria-hidden className="size-4 animate-spin" />
                        Saving the order
                      </>
                    ) : null}
                  </span>
                ) : (
                  <span className="hidden items-center gap-3 md:flex">
                    <ExplainedBadge tone={verdict.tone} label={verdict.label} problems={verdict.problems} />
                    {c.review_id && (
                      <Link
                        href={`/reviews/${c.review_id}`}
                        className="inline-flex items-center gap-1 text-sm text-ink underline decoration-rule-strong underline-offset-4 hover:decoration-ink"
                      >
                        Choose
                        <ArrowRight aria-hidden className="size-3.5" />
                      </Link>
                    )}
                    <span className="ml-auto flex">
                      {c.status === "active" && (
                        <Link
                          href={`/books/${encodeURIComponent(book.book_id)}/record?extend=${c.upload_id}`}
                          aria-label={`Add to the end of ${name}`}
                          title="Record more at the end of this chapter"
                          className="inline-flex size-8 items-center justify-center text-ink-faint transition-colors hover:bg-paper-sunken hover:text-ink"
                        >
                          <ListPlus aria-hidden className="size-4" />
                        </Link>
                      )}
                      {c.status === "active" && c.replaces_upload_id && (
                        <button
                          type="button"
                          aria-label={`Undo the addition to ${name}`}
                          title="Go back to the version before the addition"
                          onClick={() => setUndoing(c)}
                          className="inline-flex size-8 items-center justify-center text-ink-faint transition-colors hover:bg-paper-sunken hover:text-ink"
                        >
                          <Undo2 aria-hidden className="size-4" />
                        </button>
                      )}
                      <button
                        type="button"
                        aria-label={`Rename ${name}`}
                        onClick={() => setRenaming({ id: c.upload_id, title: c.chapter_title ?? "" })}
                        className="inline-flex size-8 items-center justify-center text-ink-faint transition-colors hover:bg-paper-sunken hover:text-ink"
                      >
                        <PencilLine aria-hidden className="size-4" />
                      </button>
                      {!c.review_id && c.status === "active" && (
                        <button
                          type="button"
                          aria-label={`Delete ${name}`}
                          onClick={() => setDeleting({ kind: "chapter", chapter: c })}
                          className="inline-flex size-8 items-center justify-center text-ink-faint transition-colors hover:bg-fail-soft hover:text-fail"
                        >
                          <Trash aria-hidden className="size-4" />
                        </button>
                      )}
                    </span>
                  </span>
                )}
              </li>
            );
          })}
        </ol>
      </div>

      {activeCount > 0 && <DeliveryPanel bookId={book.book_id} />}

      {chapter && (
        <AudioPlayer
          chapter={chapter}
          audioRef={audioRef}
          playing={playing}
          hasPrevious={previous != null}
          hasNext={next != null}
          onPlayingChange={setPlaying}
          onPrevious={() => previous != null && setCurrent(previous)}
          onNext={() => next != null && setCurrent(next)}
          onEnded={() => {
            if (next != null) setCurrent(next);
            else setPlaying(false);
          }}
        />
      )}
    </Shell>
  );
}

function Shell({ children, withPlayer = false }: { children: ReactNode; withPlayer?: boolean }) {
  return <div className={cn("mx-auto w-full max-w-6xl px-6 py-12", withPlayer && "pb-36")}>{children}</div>;
}
