"use client";

import { Pause, Play } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { audioSrc } from "@/lib/api";
import { formatDuration } from "@/lib/format";

interface ComparePlayerProps {
  src: string;
  durationS: number;
  /** Names the file for screen readers, e.g. "new upload". */
  label: string;
  /** Asks the player to jump to a point and play. A new `key` repeats the same point. */
  cue?: { at: number; key: number } | null;
}

/**
 * A compact player for comparing two takes. Starting one pauses any other audio on the
 * page, so the two files are never heard on top of each other.
 */
export function ComparePlayer({ src, durationS, label, cue }: ComparePlayerProps) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState(false);
  const [position, setPosition] = useState(0);
  const [length, setLength] = useState(durationS);

  useEffect(() => {
    const audio = audioRef.current;
    if (!audio || !cue) return;
    audio.currentTime = cue.at;
    void audio.play();
  }, [cue]);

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

  return (
    <div className="flex items-center gap-3">
      <audio
        ref={audioRef}
        src={audioSrc(src)}
        preload="metadata"
        onPlay={(event) => {
          setPlaying(true);
          const self = event.currentTarget;
          document.querySelectorAll("audio").forEach((other) => {
            if (other !== self) other.pause();
          });
        }}
        onPause={() => setPlaying(false)}
        onEnded={() => setPlaying(false)}
        onTimeUpdate={(event) => setPosition(event.currentTarget.currentTime)}
        onLoadedMetadata={(event) => {
          const { duration } = event.currentTarget;
          if (Number.isFinite(duration)) setLength(duration);
        }}
      />
      <button
        type="button"
        onClick={toggle}
        aria-label={playing ? `Pause ${label}` : `Play ${label}`}
        className="inline-flex size-10 shrink-0 items-center justify-center bg-ink text-paper transition-colors hover:bg-accent"
      >
        {playing ? <Pause aria-hidden className="size-4" /> : <Play aria-hidden className="size-4 translate-x-px" />}
      </button>
      <input
        type="range"
        min={0}
        max={length || 0}
        step={0.5}
        value={Math.min(position, length || 0)}
        onChange={(event) => seek(Number(event.currentTarget.value))}
        aria-label={`Seek ${label}`}
        aria-valuetext={`${formatDuration(position)} of ${formatDuration(length)}`}
        className="h-1 min-w-0 flex-1 cursor-pointer accent-ink"
      />
      <span className="shrink-0 font-mono text-xs text-ink-muted tabular-nums">
        {formatDuration(position)} / {formatDuration(length)}
      </span>
    </div>
  );
}
