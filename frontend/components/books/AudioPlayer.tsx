"use client";

import { Pause, Play, SkipBack, SkipForward } from "lucide-react";
import { useState, type RefObject } from "react";
import { audioSrc } from "@/lib/api";
import { formatChapter, formatDuration } from "@/lib/format";
import type { Chapter } from "@/lib/types";

interface AudioPlayerProps {
  chapter: Chapter;
  audioRef: RefObject<HTMLAudioElement | null>;
  playing: boolean;
  hasPrevious: boolean;
  hasNext: boolean;
  onPlayingChange: (playing: boolean) => void;
  onPrevious: () => void;
  onNext: () => void;
  onEnded: () => void;
}

const CONTROL =
  "inline-flex size-9 items-center justify-center text-ink-muted transition-colors hover:text-ink disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:text-ink-muted";

/** A bar fixed to the bottom of the page that plays one chapter at a time. */
export function AudioPlayer({
  chapter,
  audioRef,
  playing,
  hasPrevious,
  hasNext,
  onPlayingChange,
  onPrevious,
  onNext,
  onEnded,
}: AudioPlayerProps) {
  const [position, setPosition] = useState(0);
  const [length, setLength] = useState(chapter.duration_s);
  const [loadedFor, setLoadedFor] = useState(chapter.upload_id);

  // A new chapter starts at zero; reset during render instead of in an effect.
  if (loadedFor !== chapter.upload_id) {
    setLoadedFor(chapter.upload_id);
    setPosition(0);
    setLength(chapter.duration_s);
  }

  const toggle = () => {
    const audio = audioRef.current;
    if (!audio) return;
    if (audio.paused) void audio.play();
    else audio.pause();
  };

  const seek = (seconds: number) => {
    const audio = audioRef.current;
    if (!audio) return;
    audio.currentTime = seconds;
    setPosition(seconds);
  };

  // A tap on Previous restarts the chapter first, as audiobook apps do.
  const previous = () => {
    if (position > 3 || !hasPrevious) seek(0);
    else onPrevious();
  };

  const name = chapter.chapter_title ?? chapter.filename;

  return (
    <section
      aria-label="Player"
      className="fixed inset-x-0 bottom-0 z-30 border-t border-rule-strong bg-paper-raised/95 backdrop-blur"
    >
      <audio
        ref={audioRef}
        src={audioSrc(chapter.audio_url)}
        autoPlay
        preload="metadata"
        onPlay={() => onPlayingChange(true)}
        onPause={() => onPlayingChange(false)}
        onEnded={onEnded}
        onTimeUpdate={(event) => setPosition(event.currentTarget.currentTime)}
        onLoadedMetadata={(event) => {
          const { duration } = event.currentTarget;
          if (Number.isFinite(duration)) setLength(duration);
        }}
      />
      <div className="mx-auto flex w-full max-w-6xl flex-col gap-2 px-6 py-3 md:flex-row md:items-center md:gap-6">
        <div className="flex items-center gap-1">
          <button type="button" onClick={previous} aria-label="Previous chapter" className={CONTROL}>
            <SkipBack aria-hidden className="size-4" />
          </button>
          <button
            type="button"
            onClick={toggle}
            aria-label={playing ? "Pause" : "Play"}
            className="inline-flex size-10 items-center justify-center bg-ink text-paper transition-colors hover:bg-accent"
          >
            {playing ? (
              <Pause aria-hidden className="size-4" />
            ) : (
              <Play aria-hidden className="size-4 translate-x-px" />
            )}
          </button>
          <button type="button" onClick={onNext} disabled={!hasNext} aria-label="Next chapter" className={CONTROL}>
            <SkipForward aria-hidden className="size-4" />
          </button>
          <p className="ml-3 min-w-0 md:w-64">
            <span className="block font-mono text-xs text-ink-faint">
              {chapter.chapter_number == null ? "Unnumbered" : `Chapter ${formatChapter(chapter.chapter_number)}`}
            </span>
            <span className="block truncate font-serif text-base leading-snug text-ink">{name}</span>
          </p>
        </div>
        <div className="flex flex-1 items-center gap-3">
          <span className="w-14 text-right font-mono text-xs text-ink-muted tabular-nums">
            {formatDuration(position)}
          </span>
          <input
            type="range"
            min={0}
            max={length || 0}
            step={1}
            value={Math.min(position, length || 0)}
            onChange={(event) => seek(Number(event.currentTarget.value))}
            aria-label="Seek"
            aria-valuetext={`${formatDuration(position)} of ${formatDuration(length)}`}
            className="h-1 w-full cursor-pointer accent-ink"
          />
          <span className="w-14 font-mono text-xs text-ink-muted tabular-nums">{formatDuration(length)}</span>
        </div>
      </div>
    </section>
  );
}
