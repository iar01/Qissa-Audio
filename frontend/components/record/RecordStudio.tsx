"use client";

import {
  ArrowLeft,
  ArrowRight,
  CircleCheck,
  CloudOff,
  LoaderCircle,
  RotateCcw,
  Scissors,
  ListPlus,
  Mic,
  MicOff,
  Pause,
  PencilLine,
  Play,
  Square,
  Trash,
  TriangleAlert,
  Undo2,
  Waves,
} from "lucide-react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useEffectEvent, useRef, useState, type ReactNode } from "react";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { LoadError, Loading } from "@/components/LoadState";
import {
  ApiError,
  discardRecording,
  fetchBook,
  fetchRecording,
  fetchUpload,
  finishRecording,
  recordingTailUrl,
  renameRecording,
  reopenRecording,
  restorePreviousChapter,
  startRecording,
  trimRecording,
} from "@/lib/api";
import { measureNoiseFloor, NOISE_FLOOR_LIMIT_DB, useAudioLevel } from "@/lib/audioLevel";
import { cn } from "@/lib/cn";
import { formatChapter, formatDuration } from "@/lib/format";
import { ChunkSender, openMicrophone, pickMimeType, SegmentRecorder, type RecorderSnapshot } from "@/lib/recorder";
import { forgetRecording, unsentChunks } from "@/lib/recordingStore";
import { toast } from "@/lib/toasts";
import type { Recording } from "@/lib/types";
import { useFetch } from "@/lib/useFetch";
import { useLiveMessages, useLiveRefresh } from "@/lib/useLive";
import { DuplicateSummary } from "@/components/upload/ResultDetails";
import { LevelMeter } from "./LevelMeter";

const INPUT =
  "mt-1.5 h-10 w-full border border-rule-strong bg-paper-raised px-3 text-sm text-ink placeholder:text-ink-faint transition-colors hover:border-ink-muted disabled:opacity-60";

/** setup: choosing the chapter and checking the microphone. sending: the last chunks are on
 * their way. finishing: the server is making the MP3. */
type Phase = "setup" | "recording" | "sending" | "finishing" | "done" | "failed";

type RoomCheck = { state: "idle" } | { state: "measuring" } | { state: "done"; db: number };

/** True while the stream still has a working audio track. */
function isLive(stream: MediaStream): boolean {
  return stream.active && stream.getAudioTracks().some((track) => track.readyState === "live");
}

function message(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

export function RecordStudio() {
  const { bookId } = useParams<{ bookId: string }>();
  const search = useSearchParams();
  const resumeId = search.get("recording");
  // ?chapter=<n> from the home page; otherwise the book's next free number.
  const chapterParam = search.get("chapter");
  // ?extend=<upload id> adds to the end of that finished chapter.
  const extendParam = search.get("extend");
  const router = useRouter();
  const { data: book, error: bookError, loading, reload, refresh: refreshBook } = useFetch(bookId, fetchBook);

  const [recording, setRecording] = useState<Recording | null>(null);
  const [phase, setPhase] = useState<Phase>("setup");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [stream, setStream] = useState<MediaStream | null>(null);
  // The same stream for the recorder, which takes it over; state is only for rendering.
  const streamRef = useRef<MediaStream | null>(null);
  const [micError, setMicError] = useState<string | null>(null);
  const [room, setRoom] = useState<RoomCheck>({ state: "idle" });
  const [numberText, setNumberText] = useState("");
  const [chapterTitle, setChapterTitle] = useState("");
  const [snapshot, setSnapshot] = useState<RecorderSnapshot | null>(null);
  const [recovering, setRecovering] = useState(0);
  const [discarding, setDiscarding] = useState(false);
  // Finishing found pieces the server never got and this browser no longer has.
  const [incomplete, setIncomplete] = useState(false);
  // Play the last seconds before continuing, so the narrator picks up where they stopped.
  const [playTail, setPlayTail] = useState(true);
  const [cueing, setCueing] = useState(false);
  // The microphone went away mid-recording; what was saved is kept.
  const [micLost, setMicLost] = useState(false);
  const cueRef = useRef<{ audio: HTMLAudioElement; done: () => void } | null>(null);
  const recorderRef = useRef<SegmentRecorder | null>(null);
  const wakeLock = useRef<WakeLockSentinel | null>(null);
  const level = useAudioLevel(stream);

  // The chapter number starts at the book's next free one.
  const [numberFor, setNumberFor] = useState<string | null>(null);
  if (book && numberFor !== book.book_id) {
    setNumberFor(book.book_id);
    setNumberText(chapterParam && /^\d+$/.test(chapterParam) ? chapterParam : String(book.next_chapter_number));
  }

  // Opening ?recording=<id> picks up a recording from an earlier visit: first any chunks this
  // browser still holds, then a new segment.
  const loadedResume = useRef<string | null>(null);
  useEffect(() => {
    if (!resumeId || loadedResume.current === resumeId) return;
    loadedResume.current = resumeId;
    let cancelled = false;
    void (async () => {
      try {
        let found = await fetchRecording(resumeId);
        if (found.status === "recording") {
          const left = await unsentChunks(resumeId);
          if (left.length > 0 && !cancelled) {
            setRecovering(left.length);
            const sender = new ChunkSender(() => {});
            left.forEach((chunk) => sender.push(chunk));
            await sender.idle();
            found = await fetchRecording(resumeId);
          }
        }
        if (cancelled) return;
        setRecovering(0);
        setRecording(found);
        setNumberText(found.chapter_number ? String(found.chapter_number) : "");
        setChapterTitle(found.chapter_title ?? "");
        setPhase(
          found.status === "finished"
            ? "done"
            : found.status === "failed"
              ? "failed"
              : found.status === "finishing"
                ? "finishing"
                : "setup",
        );
        if (found.status === "failed") setProblem(found.error);
      } catch (error) {
        if (!cancelled) setProblem(message(error, "Could not open this recording."));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [resumeId]);

  // While recording, refresh the clock a few times a second.
  useEffect(() => {
    if (phase !== "recording") return;
    const timer = setInterval(() => recorderRef.current && setSnapshot(recorderRef.current.snapshot()), 250);
    return () => clearInterval(timer);
  }, [phase]);

  // Space pauses and resumes while recording, except while typing in a field.
  useEffect(() => {
    if (phase !== "recording") return;
    const onKey = (event: KeyboardEvent) => {
      if (event.code !== "Space" || event.repeat || event.altKey || event.ctrlKey || event.metaKey) return;
      const target = event.target as HTMLElement | null;
      if (target?.closest("input, textarea, select, [contenteditable='true']")) return;
      event.preventDefault();
      // A focused button would also be pressed by the space when it is released.
      if (target instanceof HTMLButtonElement) target.blur();
      const recorder = recorderRef.current;
      if (recorder?.snapshot().state === "paused") recorder.resume();
      else recorder?.pause();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [phase]);

  // Ask before leaving while audio is still only in this tab.
  useEffect(() => {
    if (phase !== "recording" && phase !== "sending") return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [phase]);

  // The server makes the MP3 in the background: hear about it live, and poll as a fallback.
  const recordingId = recording?.recording_id ?? null;
  const settle = (latest: Recording) => {
    setRecording(latest);
    if (latest.status === "finished") {
      setPhase("done");
      void forgetRecording(latest.recording_id);
      toast({ tone: "pass", title: "Chapter saved", body: "The recording is now a chapter of the book." });
    } else if (latest.status === "failed") {
      setPhase("failed");
      setProblem(latest.error);
    }
  };
  useLiveMessages((event) => {
    if (phase !== "finishing" || !recordingId) return;
    if (
      (event.type === "recording.finished" || event.type === "recording.failed") &&
      event.recording_id === recordingId
    ) {
      void fetchRecording(recordingId).then(settle);
    }
  });
  const onPolled = useEffectEvent((latest: Recording) => settle(latest));
  useEffect(() => {
    if (phase !== "finishing" || !recordingId) return;
    const timer = setInterval(
      () =>
        void fetchRecording(recordingId)
          .then(onPolled)
          .catch(() => {}),
      3_000,
    );
    return () => clearInterval(timer);
  }, [phase, recordingId]);

  // Release the microphone when leaving the page.
  useEffect(() => () => stream?.getTracks().forEach((track) => track.stop()), [stream]);

  if (loading)
    return (
      <Shell>
        <Loading label="Loading book" />
      </Shell>
    );
  if (bookError || !book)
    return (
      <Shell>
        <LoadError message={bookError ?? "Book not found."} onRetry={reload} />
      </Shell>
    );

  const title = book.title ?? book.book_id;
  // The chapter an addition goes to the end of, from the recording once it exists.
  const extendId = recording ? recording.extends_upload_id : extendParam;
  const extendChapter = extendId ? book.chapters.find((c) => c.upload_id === extendId) : undefined;
  const chapterNumber = Number.parseInt(numberText, 10);
  const numberValid = Number.isInteger(chapterNumber) && chapterNumber >= 1;
  const locked = recording != null;
  const elapsedMs = snapshot?.elapsedMs ?? (recording?.saved_seconds ?? 0) * 1000;
  const state = snapshot?.state;

  const allowMicrophone = async () => {
    setMicError(null);
    try {
      keepStream(await openMicrophone());
    } catch (error) {
      setMicError(
        error instanceof DOMException && error.name === "NotAllowedError"
          ? "The browser was not allowed to use the microphone. Allow it in the address bar, then try again."
          : "No microphone was found. Connect one, then try again.",
      );
    }
  };

  const checkRoom = async () => {
    if (!stream) return;
    setRoom({ state: "measuring" });
    setRoom({ state: "done", db: await measureNoiseFloor(stream) });
  };

  const keepStream = (media: MediaStream) => {
    streamRef.current = media;
    setStream(media);
  };

  const reopenMicrophone = async (): Promise<MediaStream> => {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    const fresh = await openMicrophone();
    keepStream(fresh);
    return fresh;
  };

  /** Plays the end of what is saved, and resolves when it ends, fails or is skipped. */
  const playCue = (recordingId: string) =>
    new Promise<void>((resolve) => {
      const audio = new Audio(recordingTailUrl(recordingId));
      const done = () => {
        audio.pause();
        cueRef.current = null;
        setCueing(false);
        resolve();
      };
      cueRef.current = { audio, done };
      audio.onended = done;
      audio.onerror = done;
      setCueing(true);
      audio.play().catch(done);
    });

  /** The microphone was unplugged or taken by another app: stop this segment, keep everything
   * the server has, and let the narrator continue once it is back. */
  const onMicLost = async (recordingId: string) => {
    const recorder = recorderRef.current;
    if (!recorder) return;
    recorderRef.current = null;
    setMicLost(true);
    await recorder.stop().catch(() => 0);
    void wakeLock.current?.release().catch(() => {});
    setSnapshot(null);
    setPhase("setup");
    const latest = await fetchRecording(recordingId).catch(() => null);
    if (latest) setRecording(latest);
  };

  const begin = async () => {
    if (!stream) return;
    setMicLost(false);
    const mimeType = pickMimeType();
    if (!mimeType) {
      setProblem("This browser cannot record audio. Use a current Chrome, Edge, Firefox or Safari.");
      return;
    }
    setBusy(true);
    setProblem(null);
    try {
      let current = recording;
      if (!current) {
        current = await startRecording({
          bookId: book.book_id,
          mimeType,
          chapterNumber: !extendId && numberValid ? chapterNumber : undefined,
          chapterTitle: chapterTitle.trim(),
          extendsUploadId: extendId ?? undefined,
        });
        setRecording(current);
        // A reload of the page now resumes this recording instead of starting over.
        loadedResume.current = current.recording_id;
        router.replace(`/books/${encodeURIComponent(book.book_id)}/record?recording=${current.recording_id}`);
      }
      const target = current;
      if (playTail && (target.checkpoint_seconds > 0 || target.extends_upload_id)) {
        await playCue(target.recording_id);
      }
      const startOn = (media: MediaStream) => {
        const recorder = new SegmentRecorder(
          target.recording_id,
          target.next_segment,
          media,
          mimeType,
          () => setSnapshot(recorder.snapshot()),
          target.checkpoint_seconds * 1000,
          () => void onMicLost(target.recording_id),
        );
        recorder.start();
        return recorder;
      };
      // The microphone may have been released meanwhile (the page was left and opened again,
      // or the device changed): then ask for it again rather than fail.
      let recorder: SegmentRecorder;
      try {
        const media = streamRef.current;
        recorder = startOn(media && isLive(media) ? media : await reopenMicrophone());
      } catch {
        recorder = startOn(await reopenMicrophone());
      }
      recorderRef.current = recorder;
      setPhase("recording");
      wakeLock.current = (await navigator.wakeLock?.request("screen").catch(() => null)) ?? null;
    } catch (error) {
      setProblem(message(error, "Could not start recording."));
    } finally {
      setBusy(false);
    }
  };

  /** Chunks per segment for the finish call: the server's count for earlier segments, ours for this one. */
  const expectedChunks = (latest: Recording, segment: number | null, count: number): number[] => {
    const last = Math.max(segment ?? -1, ...latest.segments.map((s) => s.segment));
    return Array.from({ length: last + 1 }, (_, i) =>
      i === segment ? count : (latest.segments.find((s) => s.segment === i)?.chunks ?? 0),
    );
  };

  const finish = async () => {
    if (!recording) return;
    setBusy(true);
    setProblem(null);
    setPhase("sending");
    try {
      const recorder = recorderRef.current;
      let segment: number | null = null;
      let count = 0;
      let total = recording.saved_seconds * 1000;
      if (recorder) {
        count = await recorder.stop();
        const final = recorder.snapshot();
        setSnapshot(final);
        if (final.halted) {
          // Stopped without waiting for the connection: keep what the server has, the rest
          // waits in this browser and is sent when the recording is opened again.
          recorderRef.current = null;
          void wakeLock.current?.release().catch(() => {});
          setRecording(await fetchRecording(recording.recording_id).catch(() => recording));
          setSnapshot(null);
          setPhase("setup");
          toast({
            tone: "neutral",
            title: `Saved up to ${formatDuration(final.savedMs / 1000)}`,
            body: "The rest is kept in this browser and sent when you open this recording again.",
          });
          return;
        }
        if (final.fatal) throw new Error(final.fatal);
        segment = recording.next_segment;
        total = final.elapsedMs;
      }
      void wakeLock.current?.release().catch(() => {});
      let latest = await fetchRecording(recording.recording_id);
      let result: Recording;
      try {
        result = await finishRecording(recording.recording_id, expectedChunks(latest, segment, count), total);
      } catch (error) {
        if (!(error instanceof ApiError && error.code === "recording_incomplete")) throw error;
        // Send what this browser still holds, then try once more.
        const sender = new ChunkSender(() => {});
        (await unsentChunks(recording.recording_id)).forEach((chunk) => sender.push(chunk));
        await sender.idle();
        latest = await fetchRecording(recording.recording_id);
        try {
          result = await finishRecording(recording.recording_id, expectedChunks(latest, segment, count), total);
        } catch (again) {
          if (again instanceof ApiError && again.code === "recording_incomplete") setIncomplete(true);
          throw again;
        }
      }
      recorderRef.current = null;
      setRecording(result);
      if (result.status === "finishing") setPhase("finishing");
      else settle(result);
    } catch (error) {
      setPhase("setup");
      recorderRef.current = null;
      setSnapshot(null);
      setProblem(message(error, "Could not finish the recording."));
      if (recording)
        void fetchRecording(recording.recording_id)
          .then(setRecording)
          .catch(() => {});
    } finally {
      setBusy(false);
    }
  };

  /** Keeps what reached the server up to its checkpoint, so the recording can go on from there. */
  const keepSaved = async () => {
    if (!recording) return;
    setBusy(true);
    try {
      setRecording(await trimRecording(recording.recording_id));
      setIncomplete(false);
      setProblem(null);
    } catch (error) {
      setProblem(message(error, "Could not keep the saved part."));
    } finally {
      setBusy(false);
    }
  };

  const retry = async () => {
    if (!recording) return;
    setBusy(true);
    try {
      const reopened = await reopenRecording(recording.recording_id);
      setRecording(reopened);
      setProblem(null);
      setPhase("setup");
    } catch (error) {
      setProblem(message(error, "Could not reopen the recording."));
    } finally {
      setBusy(false);
    }
  };

  /** Saves the title on the server once a recording exists; before that it goes with the start. */
  const saveTitle = async () => {
    if (!recording || chapterTitle.trim() === (recording.chapter_title ?? "")) return;
    try {
      setRecording(await renameRecording(recording.recording_id, chapterTitle));
    } catch (error) {
      setProblem(message(error, "Could not save the title."));
    }
  };

  const recordNext = (extend?: string) => {
    const next = recording?.extends_upload_id
      ? book.next_chapter_number
      : (recording?.chapter_number ?? chapterNumber) + 1;
    setRecording(null);
    setSnapshot(null);
    setProblem(null);
    setIncomplete(false);
    setPhase("setup");
    setChapterTitle("");
    setNumberText(Number.isFinite(next) ? String(next) : "");
    loadedResume.current = null;
    if (extend) refreshBook();
    router.replace(`/books/${encodeURIComponent(book.book_id)}/record${extend ? `?extend=${extend}` : ""}`);
  };

  return (
    <Shell>
      <Link
        href={`/books/${encodeURIComponent(book.book_id)}`}
        className="inline-flex items-center gap-1.5 text-sm text-ink-muted transition-colors hover:text-ink"
      >
        <ArrowLeft aria-hidden className="size-4" />
        {title}
      </Link>

      <header className="mt-6">
        <p className="text-xs tracking-[0.08em] text-ink-muted uppercase">Recording studio</p>
        <h1 className="mt-1 font-serif text-4xl leading-[1.1] tracking-tight">
          {extendId
            ? `Adding to ${extendChapter?.chapter_number ? `chapter ${formatChapter(extendChapter.chapter_number)}` : "a chapter"}`
            : locked && recording.chapter_number
              ? `Chapter ${formatChapter(recording.chapter_number)}`
              : "Record a chapter"}
        </h1>
        <p className="mt-3 max-w-2xl text-sm leading-relaxed text-ink-muted">
          The recording is saved to the server every few seconds while you read, so a closed tab or a lost connection
          costs you a few seconds at most. When you finish, it becomes a 192 kbps MP3 chapter and gets the same checks
          as an uploaded file.
        </p>
      </header>

      {micLost && phase === "setup" && recording && (
        <Notice tone="fail" icon={<MicOff aria-hidden className="size-4" />}>
          The microphone was disconnected, so recording stopped. Everything up to{" "}
          {formatDuration(recording.checkpoint_seconds)} is saved. Plug it back in (or choose it again in the browser),
          then press Continue recording.
        </Notice>
      )}
      {recovering > 0 && (
        <Notice tone="neutral" icon={<LoaderCircle aria-hidden className="size-4 animate-spin" />}>
          Sending {recovering} {recovering === 1 ? "piece" : "pieces"} of audio this browser kept from your last visit.
        </Notice>
      )}
      {problem && !(recording?.has_gaps || incomplete) && (
        <Notice tone="fail" icon={<TriangleAlert aria-hidden className="size-4" />}>
          {problem}
        </Notice>
      )}
      {recording && phase === "setup" && recovering === 0 && (recording.has_gaps || incomplete) && (
        <section role="alert" className="mt-6 border border-warn bg-warn-soft px-5 py-4 text-sm text-warn">
          <p className="flex items-start gap-2 font-medium">
            <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
            Part of this recording never reached the server, and this browser no longer has it.
          </p>
          <p className="mt-1 pl-6 text-ink-muted">
            Everything up to{" "}
            <span className="font-mono text-ink tabular-nums">{formatDuration(recording.checkpoint_seconds)}</span> is
            safe.
            {recording.lost_seconds > 0 && (
              <>
                {" "}
                About <span className="font-mono tabular-nums">{formatDuration(recording.lost_seconds)}</span> after
                that cannot be used and will be dropped.
              </>
            )}{" "}
            Keep the saved part, then continue recording from there or finish the chapter.
          </p>
          <button
            type="button"
            disabled={busy}
            onClick={() => void keepSaved()}
            className="mt-3 ml-6 inline-flex h-10 items-center gap-2 bg-ink px-4 text-sm font-medium text-paper transition-colors hover:bg-accent disabled:opacity-60"
          >
            <Scissors aria-hidden className="size-4" />
            Keep what is saved up to {formatDuration(recording.checkpoint_seconds)}
          </button>
        </section>
      )}

      {phase === "done" && recording ? (
        <SavedRecording
          recording={recording}
          bookId={book.book_id}
          onRenamed={setRecording}
          onRecordNext={() => recordNext()}
          onAddMore={() => recordNext(recording.upload_id ?? undefined)}
          onUndo={
            recording.extends_upload_id
              ? async () => {
                  await restorePreviousChapter(book.book_id, recording.upload_id ?? "");
                  toast({ tone: "pass", title: "Earlier version restored" });
                  router.push(`/books/${encodeURIComponent(book.book_id)}`);
                }
              : undefined
          }
        />
      ) : (
        <div className="mt-10 grid gap-8 lg:grid-cols-[minmax(0,20rem)_minmax(0,1fr)]">
          <section aria-label="Before you start" className="grid content-start gap-6">
            {extendId ? (
              <div className="border border-rule bg-paper-raised px-4 py-3 text-sm">
                <p className="flex items-center gap-2 text-ink">
                  <ListPlus aria-hidden className="size-4 shrink-0" />
                  Adding to the end of{" "}
                  {extendChapter
                    ? extendChapter.chapter_title ||
                      (extendChapter.chapter_number
                        ? `chapter ${formatChapter(extendChapter.chapter_number)}`
                        : extendChapter.filename)
                    : "the chapter"}
                </p>
                <p className="mt-1 text-xs leading-relaxed text-ink-muted">
                  {extendChapter && (
                    <>
                      It runs <span className="font-mono tabular-nums">{extendChapter.duration}</span> now.{" "}
                    </>
                  )}
                  What you record is joined after it, and the longer chapter replaces it. The current version is kept,
                  so you can go back to it from the book page.
                </p>
              </div>
            ) : (
              <div className="grid grid-cols-[6rem_minmax(0,1fr)] gap-4">
                <label className="block">
                  <span className="text-sm text-ink">Chapter</span>
                  <input
                    type="number"
                    min={1}
                    inputMode="numeric"
                    value={numberText}
                    disabled={locked}
                    onChange={(e) => setNumberText(e.target.value)}
                    className={cn(INPUT, "font-mono tabular-nums")}
                  />
                </label>
                <label className="block">
                  <span className="text-sm text-ink">
                    Title <span className="text-ink-faint">(optional)</span>
                  </span>
                  <input
                    type="text"
                    value={chapterTitle}
                    maxLength={200}
                    placeholder="Name it now or later"
                    disabled={phase === "sending" || phase === "finishing"}
                    onChange={(e) => setChapterTitle(e.target.value)}
                    onBlur={() => void saveTitle()}
                    className={INPUT}
                  />
                </label>
              </div>
            )}

            <div className="border-t border-rule pt-6">
              <h2 className="text-sm font-medium">Microphone</h2>
              {stream ? (
                <>
                  <LevelMeter level={level} className="mt-3" />
                  <p className="mt-2 text-xs text-ink-muted">
                    Speak at your reading voice. The bar should stay left of the red line; peaks past it turn red.
                  </p>
                </>
              ) : (
                <>
                  <p className="mt-1 text-sm text-ink-muted">
                    The browser asks once. Echo and noise filters are turned off, because retailers want your voice as
                    it is.
                  </p>
                  <button
                    type="button"
                    onClick={() => void allowMicrophone()}
                    className="mt-3 inline-flex h-10 items-center gap-2 border border-ink px-4 text-sm text-ink transition-colors hover:bg-ink hover:text-paper"
                  >
                    <Mic aria-hidden className="size-4" />
                    Allow microphone
                  </button>
                  {micError && <p className="mt-2 text-sm text-fail">{micError}</p>}
                </>
              )}
            </div>

            <div className="border-t border-rule pt-6">
              <h2 className="text-sm font-medium">Room check</h2>
              <p className="mt-1 text-sm text-ink-muted">
                Stay silent for 5 seconds. Retailers ask for background noise of {NOISE_FLOOR_LIMIT_DB} dB or quieter.
              </p>
              <button
                type="button"
                disabled={!stream || room.state === "measuring" || phase === "recording"}
                onClick={() => void checkRoom()}
                className="mt-3 inline-flex h-10 items-center gap-2 border border-rule-strong px-4 text-sm text-ink hover:border-ink disabled:opacity-50"
              >
                {room.state === "measuring" ? (
                  <LoaderCircle aria-hidden className="size-4 animate-spin" />
                ) : (
                  <Waves aria-hidden className="size-4" />
                )}
                {room.state === "measuring" ? "Listening" : room.state === "done" ? "Check again" : "Check the room"}
              </button>
              {room.state === "done" && (
                <p className={cn("mt-2 text-sm", room.db <= NOISE_FLOOR_LIMIT_DB ? "text-pass" : "text-warn")}>
                  <span className="font-mono tabular-nums">{room.db.toFixed(0)} dB</span>{" "}
                  {room.db <= NOISE_FLOOR_LIMIT_DB
                    ? "Quiet enough."
                    : "Too much background noise. Turn off fans or move somewhere quieter, or the chapter may be rejected."}
                </p>
              )}
            </div>
          </section>

          <section aria-label="Recorder" className="border border-ink">
            <div className="flex flex-wrap items-end justify-between gap-4 border-b border-rule px-6 py-5">
              <div>
                <p className="text-xs tracking-[0.08em] text-ink-muted uppercase">Recorded</p>
                <p className="mt-1 font-mono text-5xl tabular-nums">{formatDuration(elapsedMs / 1000)}</p>
              </div>
              <RecorderStatus phase={phase} snapshot={snapshot} recording={recording} />
            </div>

            <div className="flex flex-wrap items-center gap-3 px-6 py-5">
              {phase === "recording" ? (
                <>
                  {state === "paused" ? (
                    <button
                      type="button"
                      onClick={() => recorderRef.current?.resume()}
                      className="inline-flex h-11 items-center gap-2 bg-ink px-5 text-sm font-medium text-paper transition-colors hover:bg-accent"
                    >
                      <Play aria-hidden className="size-4" />
                      Resume
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => recorderRef.current?.pause()}
                      className="inline-flex h-11 items-center gap-2 border border-ink px-5 text-sm text-ink transition-colors hover:bg-ink hover:text-paper"
                    >
                      <Pause aria-hidden className="size-4" />
                      Pause
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void finish()}
                    className="inline-flex h-11 items-center gap-2 bg-ink px-5 text-sm font-medium text-paper transition-colors hover:bg-accent disabled:opacity-60"
                  >
                    <Square aria-hidden className="size-4" />
                    Finish chapter
                  </button>
                </>
              ) : phase === "sending" || phase === "finishing" ? (
                <>
                  <p className="inline-flex items-center gap-2 text-sm text-ink-muted">
                    <LoaderCircle aria-hidden className="size-4 animate-spin" />
                    {phase === "sending" ? "Sending the last seconds" : "Making the MP3 and adding it to the book"}
                  </p>
                  {phase === "sending" && snapshot?.retrying && (
                    <button
                      type="button"
                      onClick={() => void recorderRef.current?.halt()}
                      className="inline-flex h-11 items-center gap-2 border border-ink px-5 text-sm text-ink transition-colors hover:bg-ink hover:text-paper"
                    >
                      Stop here and send the rest later
                    </button>
                  )}
                </>
              ) : cueing ? (
                <>
                  <p className="inline-flex items-center gap-2 text-sm text-ink-muted">
                    <RotateCcw aria-hidden className="size-4" />
                    Playing the last 5 seconds. Recording starts when it ends.
                  </p>
                  <button
                    type="button"
                    onClick={() => cueRef.current?.done()}
                    className="inline-flex h-11 items-center gap-2 border border-ink px-5 text-sm text-ink transition-colors hover:bg-ink hover:text-paper"
                  >
                    Skip
                  </button>
                </>
              ) : phase === "failed" ? (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void retry()}
                  className="inline-flex h-11 items-center gap-2 bg-ink px-5 text-sm font-medium text-paper transition-colors hover:bg-accent disabled:opacity-60"
                >
                  Reopen the recording
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    disabled={
                      !stream ||
                      busy ||
                      (!locked && !extendId && !numberValid) ||
                      recovering > 0 ||
                      recording?.has_gaps ||
                      incomplete
                    }
                    onClick={() => void begin()}
                    className="inline-flex h-11 items-center gap-2 bg-fail px-5 text-sm font-medium text-paper transition-colors hover:bg-accent-hover disabled:opacity-50"
                  >
                    {busy ? (
                      <LoaderCircle aria-hidden className="size-4 animate-spin" />
                    ) : (
                      <Mic aria-hidden className="size-4" />
                    )}
                    {locked && (recording.segments.length > 0 || recording.saved_seconds > 0)
                      ? "Continue recording"
                      : "Start recording"}
                  </button>
                  {locked && recording.segments.length > 0 && (
                    <button
                      type="button"
                      disabled={busy || recording.has_gaps || incomplete}
                      onClick={() => void finish()}
                      className="inline-flex h-11 items-center gap-2 border border-ink px-5 text-sm text-ink transition-colors hover:bg-ink hover:text-paper disabled:opacity-60"
                    >
                      <Square aria-hidden className="size-4" />
                      Finish as it is
                    </button>
                  )}
                  {!stream && <p className="text-sm text-ink-muted">Allow the microphone first.</p>}
                  {((locked && recording.checkpoint_seconds > 0) || extendId) && (
                    <label className="flex w-full items-center gap-2 text-sm text-ink-muted">
                      <input
                        type="checkbox"
                        checked={playTail}
                        onChange={(e) => setPlayTail(e.target.checked)}
                        className="size-4 accent-ink"
                      />
                      Play the last 5 seconds before recording on
                    </label>
                  )}
                </>
              )}
              {locked && phase !== "sending" && phase !== "finishing" && (
                <button
                  type="button"
                  onClick={() => setDiscarding(true)}
                  className="ml-auto inline-flex h-11 items-center gap-2 px-3 text-sm text-fail hover:bg-fail-soft"
                >
                  <Trash aria-hidden className="size-4" />
                  Discard
                </button>
              )}
            </div>

            <p className="border-t border-rule bg-paper-raised px-6 py-4 text-xs leading-relaxed text-ink-muted">
              Pausing keeps everything in one chapter; Space pauses and resumes too. If you close this page, open the
              book and choose Continue on the unfinished recording; the next part is added after what is already saved.
            </p>
          </section>
        </div>
      )}

      <ConfirmDialog
        open={discarding}
        title="Discard this recording?"
        confirmLabel="Discard recording"
        onClose={() => setDiscarding(false)}
        onConfirm={async () => {
          if (!recording) return;
          if (recorderRef.current) {
            await recorderRef.current.stop().catch(() => 0);
            recorderRef.current = null;
          }
          await discardRecording(recording.recording_id);
          await forgetRecording(recording.recording_id);
          setDiscarding(false);
          toast({ tone: "neutral", title: "Recording discarded" });
          router.push(`/books/${encodeURIComponent(book.book_id)}`);
        }}
      >
        <p>
          Everything recorded so far ({formatDuration(elapsedMs / 1000)}) will be deleted from the server and this
          browser. The book is not changed.
        </p>
      </ConfirmDialog>
    </Shell>
  );
}

function RecorderStatus({
  phase,
  snapshot,
  recording,
}: {
  phase: Phase;
  snapshot: RecorderSnapshot | null;
  recording: Recording | null;
}) {
  if (phase === "recording" && snapshot) {
    const paused = snapshot.state === "paused";
    return (
      <div className="text-right text-sm">
        <p className={cn("inline-flex items-center gap-2 font-medium", paused ? "text-ink-muted" : "text-fail")}>
          <span
            aria-hidden
            className={cn("size-2.5 rounded-full", paused ? "bg-ink-faint" : "animate-pulse bg-fail")}
          />
          {paused ? (
            <>
              Paused{" "}
              <span className="font-mono font-normal tabular-nums">{formatDuration(snapshot.pausedMs / 1000)}</span>
            </>
          ) : (
            "Recording"
          )}
        </p>
        <p className="mt-1 text-xs text-ink-muted">
          {snapshot.retrying ? (
            <span className="inline-flex items-center gap-1 text-warn">
              <CloudOff aria-hidden className="size-3.5" />
              Offline. {snapshot.unsent} {snapshot.unsent === 1 ? "piece" : "pieces"} kept in this browser
            </span>
          ) : snapshot.unsent > 0 ? (
            "Saving"
          ) : (
            "Saved"
          )}
        </p>
        <p className="mt-0.5 text-xs text-ink-faint">
          Saved up to <span className="font-mono tabular-nums">{formatDuration(snapshot.savedMs / 1000)}</span>
        </p>
      </div>
    );
  }
  if (recording && recording.segments.length > 0 && phase === "setup") {
    return (
      <p className="text-right text-sm text-ink-muted">
        Saved up to <span className="font-mono tabular-nums">{formatDuration(recording.checkpoint_seconds)}</span> on
        the server
      </p>
    );
  }
  return null;
}

function Notice({ tone, icon, children }: { tone: "fail" | "neutral"; icon: ReactNode; children: ReactNode }) {
  return (
    <p
      role={tone === "fail" ? "alert" : "status"}
      className={cn(
        "mt-6 flex items-start gap-2 border px-4 py-3 text-sm",
        tone === "fail" ? "border-fail bg-fail-soft text-fail" : "border-rule bg-paper-raised text-ink-muted",
      )}
    >
      <span className="mt-0.5 shrink-0">{icon}</span>
      <span>{children}</span>
    </p>
  );
}

function Shell({ children }: { children: ReactNode }) {
  return <div className="mx-auto w-full max-w-6xl px-6 py-12">{children}</div>;
}

/**
 * After a recording is saved: what was saved, its title, what the checks found, and what to
 * do next. One summary card, so it reads the same for a new chapter and for an addition.
 */
function SavedRecording({
  recording,
  bookId,
  onRenamed,
  onRecordNext,
  onAddMore,
  onUndo,
}: {
  recording: Recording;
  bookId: string;
  onRenamed: (recording: Recording) => void;
  onRecordNext: () => void;
  /** Record more at the end of this chapter. */
  onAddMore: () => void;
  /** For an addition: go back to the chapter as it was before. */
  onUndo?: () => Promise<void>;
}) {
  const uploadId = recording.upload_id ?? "";
  const { data: result, refresh } = useFetch(uploadId, fetchUpload);
  useLiveRefresh(refresh, (event) => event.type === "upload.processed" && event.upload_id === uploadId);
  const [error, setError] = useState<string | null>(null);
  const [confirmUndo, setConfirmUndo] = useState(false);

  const isAddition = recording.extends_upload_id != null;
  const chapter = recording.chapter_number ? `Chapter ${formatChapter(recording.chapter_number)}` : "The chapter";
  const recorded = formatDuration(recording.saved_seconds);

  return (
    <section className="mt-10 border border-rule bg-paper-raised">
      <div className="flex items-start gap-4 p-6 sm:p-8">
        <CircleCheck aria-hidden className="mt-1 size-7 shrink-0 text-pass" />
        <div className="min-w-0">
          <h2 className="font-serif text-2xl">{isAddition ? `${chapter} is longer now` : `${chapter} is saved`}</h2>
          <p className="mt-1 text-sm text-ink-muted">
            {isAddition ? (
              <>
                {recorded} was added to the end
                {result && (
                  <>
                    . It now runs <span className="font-mono tabular-nums">{result.duration.formatted}</span>
                  </>
                )}
                . The version before it is kept, so you can undo this.
              </>
            ) : (
              <>
                {recorded} recorded and saved as a 192 kbps MP3
                {result && (
                  <>
                    {" "}
                    (<span className="font-mono tabular-nums">{result.duration.formatted}</span>)
                  </>
                )}
                .
              </>
            )}
          </p>
        </div>
      </div>

      <dl className="border-t border-rule px-6 text-sm sm:px-8">
        <div className="grid gap-1 border-b border-rule py-4 sm:grid-cols-[10rem_minmax(0,1fr)] sm:gap-4">
          <dt className="text-ink-muted">Title</dt>
          <dd>
            <TitleField recording={recording} onSaved={onRenamed} onError={(message) => setError(message)} />
          </dd>
        </div>
        <div className="grid gap-1 py-4 sm:grid-cols-[10rem_minmax(0,1fr)] sm:gap-4">
          <dt className="text-ink-muted">Duplicate check</dt>
          <dd>
            {isAddition ? (
              <p className="text-ink-muted">Not needed: the new part joins this chapter, it is not a new chapter.</p>
            ) : result ? (
              <DuplicateSummary result={result} />
            ) : (
              <p className="flex items-center gap-1.5 text-ink-muted">
                <LoaderCircle aria-hidden className="size-4 motion-safe:animate-spin" />
                Checking
              </p>
            )}
          </dd>
        </div>
      </dl>

      {error && (
        <p role="alert" className="px-6 pb-2 text-sm text-fail sm:px-8">
          {error}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-3 border-t border-rule bg-paper px-6 py-4 sm:px-8">
        <button
          type="button"
          onClick={onRecordNext}
          className="inline-flex h-10 items-center gap-2 bg-ink px-4 text-sm font-medium text-paper transition-colors hover:bg-accent"
        >
          <Mic aria-hidden className="size-4" />
          Record the next chapter
        </button>
        <Link
          href={`/books/${encodeURIComponent(bookId)}`}
          className="inline-flex h-10 items-center gap-2 border border-rule-strong px-4 text-sm text-ink hover:border-ink"
        >
          Back to the book
          <ArrowRight aria-hidden className="size-4" />
        </Link>
        {result?.status === "active" && (
          <span className="flex flex-wrap items-center gap-4 text-sm sm:ml-auto">
            <button
              type="button"
              onClick={onAddMore}
              className="inline-flex items-center gap-1.5 text-ink-muted hover:text-ink"
            >
              <ListPlus aria-hidden className="size-4" />
              Add more to this chapter
            </button>
            {onUndo && (
              <button
                type="button"
                onClick={() => setConfirmUndo(true)}
                className="inline-flex items-center gap-1.5 text-ink-muted hover:text-ink"
              >
                <Undo2 aria-hidden className="size-4" />
                Undo
              </button>
            )}
          </span>
        )}
      </div>

      {onUndo && (
        <ConfirmDialog
          open={confirmUndo}
          title="Undo this addition?"
          confirmLabel="Undo the addition"
          onConfirm={onUndo}
          onClose={() => setConfirmUndo(false)}
        >
          The chapter goes back to how it was before you recorded the last {recorded}.
        </ConfirmDialog>
      )}
    </section>
  );
}

/** The chapter's title as text, with a Rename button that turns it into a field. */
function TitleField({
  recording,
  onSaved,
  onError,
}: {
  recording: Recording;
  onSaved: (recording: Recording) => void;
  onError: (message: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(recording.chapter_title ?? "");
  const [saving, setSaving] = useState(false);

  const save = async () => {
    const next = value.trim();
    if (next === (recording.chapter_title ?? "")) {
      setEditing(false);
      return;
    }
    setSaving(true);
    try {
      onSaved(await renameRecording(recording.recording_id, next));
      setEditing(false);
    } catch (error) {
      onError(message(error, "Could not save the title."));
    } finally {
      setSaving(false);
    }
  };

  if (!editing) {
    return (
      <span className="flex flex-wrap items-baseline gap-3">
        <span className={recording.chapter_title ? "text-ink" : "text-ink-faint"}>
          {recording.chapter_title || "No title yet"}
        </span>
        <button
          type="button"
          onClick={() => {
            setValue(recording.chapter_title ?? "");
            setEditing(true);
          }}
          className="inline-flex items-center gap-1 text-ink-muted underline decoration-rule-strong underline-offset-4 hover:text-ink"
        >
          <PencilLine aria-hidden className="size-3.5" />
          {recording.chapter_title ? "Rename" : "Add a title"}
        </button>
      </span>
    );
  }

  return (
    <form
      className="flex max-w-lg flex-wrap gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <input
        type="text"
        value={value}
        maxLength={200}
        autoFocus
        placeholder="Name this chapter"
        aria-label="Chapter title"
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && setEditing(false)}
        className={cn(INPUT, "mt-0 min-w-0 flex-1")}
      />
      <button
        type="submit"
        disabled={saving}
        className="inline-flex h-10 items-center bg-ink px-4 text-sm font-medium text-paper hover:bg-accent disabled:opacity-60"
      >
        Save
      </button>
      <button
        type="button"
        onClick={() => setEditing(false)}
        className="inline-flex h-10 items-center border border-rule-strong px-4 text-sm text-ink hover:border-ink"
      >
        Cancel
      </button>
    </form>
  );
}
