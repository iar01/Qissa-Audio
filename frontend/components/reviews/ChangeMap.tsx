"use client";

import { Headphones } from "lucide-react";
import { cn } from "@/lib/cn";
import { formatDuration } from "@/lib/format";
import type { Comparison, Segment, SegmentKind } from "@/lib/types";

export type ListenSide = "existing" | "new";

interface ChangeMapProps {
  comparison: Comparison;
  /** Plays one file from a point, so a difference can be heard in each version. */
  onListen: (side: ListenSide, seconds: number) => void;
}

const KIND_LABEL: Record<Exclude<SegmentKind, "same">, string> = {
  changed: "Changed",
  added: "Added",
  removed: "Removed",
};

// Fill colours for the map, and the matching swatch for the legend and list.
const FILL: Record<SegmentKind, string> = {
  same: "fill-ink-faint",
  changed: "fill-warn",
  added: "fill-pass",
  removed: "fill-fail",
};
const SWATCH: Record<SegmentKind, string> = {
  same: "bg-ink-faint",
  changed: "bg-warn",
  added: "bg-pass",
  removed: "bg-fail",
};

// The map is drawn in a 1000-wide box; the longer file fills it.
const WIDTH = 1000;
const BAR = 16;
const HEIGHT = 112;
// Edits shorter than this many units would vanish, so they are drawn at least this wide.
const MIN_MARK = 4;
// Start listening a moment before a difference, so it is heard in context.
const LEAD_IN = 2;

/** "4.5 s" under a minute, "2:05" above. */
export function spanLabel(seconds: number): string {
  return seconds < 60 ? `${Number(seconds.toFixed(1))} s` : formatDuration(seconds);
}

/**
 * Where two versions of a chapter match and differ. The current file runs along the top and
 * the new upload along the bottom, each to scale, with bands joining the audio they share.
 * Anything not joined is an edit: changed, added or removed.
 */
export function ChangeMap({ comparison, onListen }: ChangeMapProps) {
  const { segments, old_seconds: oldS, new_seconds: newS } = comparison;
  const differences = segments.filter((s) => s.kind !== "same");
  const longest = Math.max(oldS, newS, 1);
  const x = (seconds: number) => (seconds / longest) * WIDTH;
  const percent = Math.round(comparison.match_ratio * 100);
  const lengthChange = newS - oldS;

  const total = (kind: SegmentKind) =>
    differences
      .filter((s) => s.kind === kind)
      .reduce((sum, s) => sum + Math.max(s.old_end - s.old_start, s.new_end - s.new_start), 0);

  return (
    <section aria-labelledby="change-map-heading" className="mt-10">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 id="change-map-heading" className="font-serif text-2xl">
          What changed
        </h2>
        <Legend />
      </div>

      <dl className="mt-4 grid grid-cols-2 gap-px border border-rule bg-rule sm:grid-cols-4">
        <Figure term="In common" value={`${percent}%`} />
        <Figure term="Current file" value={formatDuration(oldS)} />
        <Figure
          term="New upload"
          value={formatDuration(newS)}
          note={
            Math.abs(lengthChange) < 0.5
              ? "same length"
              : `${lengthChange > 0 ? "+" : "-"}${spanLabel(Math.abs(lengthChange))}`
          }
        />
        <Figure
          term="Edits"
          value={String(differences.length)}
          note={
            differences.length === 0
              ? "none found"
              : (["changed", "added", "removed"] as const)
                  .filter((kind) => total(kind) > 0)
                  .map((kind) => `${spanLabel(total(kind))} ${KIND_LABEL[kind].toLowerCase()}`)
                  .join(", ")
          }
        />
      </dl>

      {segments.length === 0 ? (
        <p className="mt-6 border-l-2 border-rule-strong pl-4 text-sm text-ink-muted">
          These two recordings share no audio. They are different takes, or different chapters.
        </p>
      ) : (
        <div className="mt-6">
          <p className="text-xs text-ink-faint">Current file</p>
          <svg
            viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
            preserveAspectRatio="none"
            role="img"
            aria-label={`${percent}% of the audio is the same. ${differences.length} ${
              differences.length === 1 ? "edit" : "edits"
            }, listed below.`}
            className="my-1.5 h-28 w-full"
          >
            {segments
              .filter((s) => s.kind === "same")
              .map((s) => (
                <polygon
                  key={`band-${s.old_start}-${s.new_start}`}
                  points={`${x(s.old_start)},${BAR} ${x(s.old_end)},${BAR} ${x(s.new_end)},${HEIGHT - BAR} ${x(s.new_start)},${HEIGHT - BAR}`}
                  className="fill-rule-strong/35"
                />
              ))}
            {segments.map((s) => (
              <SegmentMarks key={`${s.kind}-${s.old_start}-${s.new_start}`} segment={s} x={x} />
            ))}
          </svg>
          <p className="text-xs text-ink-faint">New upload</p>
        </div>
      )}

      {differences.length > 0 && (
        <ol className="mt-6 border-t border-rule">
          {differences.map((s, i) => (
            <li
              key={`${s.kind}-${s.old_start}-${s.new_start}`}
              className="grid grid-cols-[1.5rem_6rem_minmax(0,1fr)_auto] items-center gap-3 border-b border-rule py-3 text-sm"
            >
              <span className="font-mono text-xs text-ink-faint tabular-nums">{String(i + 1).padStart(2, "0")}</span>
              <span className="inline-flex items-center gap-2">
                <span aria-hidden className={cn("size-2.5", SWATCH[s.kind])} />
                {KIND_LABEL[s.kind as Exclude<SegmentKind, "same">]}
              </span>
              <span className="text-ink-muted">{describe(s)}</span>
              <span className="flex gap-1.5">
                {s.kind !== "added" && (
                  <ListenButton
                    label={`Current file at ${formatDuration(s.old_start)}`}
                    onClick={() => onListen("existing", Math.max(0, s.old_start - LEAD_IN))}
                  >
                    Current
                  </ListenButton>
                )}
                {s.kind !== "removed" && (
                  <ListenButton
                    label={`New upload at ${formatDuration(s.new_start)}`}
                    onClick={() => onListen("new", Math.max(0, s.new_start - LEAD_IN))}
                  >
                    New
                  </ListenButton>
                )}
              </span>
            </li>
          ))}
        </ol>
      )}

      <p className="mt-3 text-xs leading-relaxed text-ink-faint">
        Found by lining up the two files&apos; acoustic fingerprints, about 8 per second. Edits shorter than half a
        second are not shown, and the edges of each edit are accurate to about a second.
      </p>
    </section>
  );
}

/** "0:12 to 0:16 in the current file became 0:12 to 0:15 in the new upload" and the like. */
function describe(s: Segment): string {
  const range = (a: number, b: number) => `${formatDuration(a)} to ${formatDuration(b)}`;
  if (s.kind === "added") {
    const where = s.old_start <= 0 ? "at the start" : `after ${formatDuration(s.old_start)} of the current file`;
    return `${spanLabel(s.new_end - s.new_start)} new, ${where} (new upload ${range(s.new_start, s.new_end)})`;
  }
  if (s.kind === "removed") {
    return `${spanLabel(s.old_end - s.old_start)} cut from the current file, ${range(s.old_start, s.old_end)}`;
  }
  return `Current file ${range(s.old_start, s.old_end)}, new upload ${range(s.new_start, s.new_end)} (${spanLabel(
    s.new_end - s.new_start,
  )})`;
}

function SegmentMarks({ segment: s, x }: { segment: Segment; x: (seconds: number) => number }) {
  const rect = (from: number, to: number, y: number) => {
    let left = x(from);
    let width = x(to) - left;
    if (s.kind !== "same" && width < MIN_MARK) {
      left -= (MIN_MARK - width) / 2;
      width = MIN_MARK;
    }
    return <rect x={left} y={y} width={width} height={BAR} className={FILL[s.kind]} />;
  };
  return (
    <>
      {s.kind !== "added" && rect(s.old_start, s.old_end, 0)}
      {s.kind !== "removed" && rect(s.new_start, s.new_end, HEIGHT - BAR)}
      {/* Where an insertion lands in the old file, or a cut in the new one: a thin tick. */}
      {s.kind === "added" && <rect x={x(s.old_start) - 1} y={0} width={2} height={BAR} className={FILL.added} />}
      {s.kind === "removed" && (
        <rect x={x(s.new_start) - 1} y={HEIGHT - BAR} width={2} height={BAR} className={FILL.removed} />
      )}
    </>
  );
}

function Legend() {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-muted">
      {(["same", "changed", "added", "removed"] as const).map((kind) => (
        <li key={kind} className="inline-flex items-center gap-1.5">
          <span aria-hidden className={cn("size-2.5", SWATCH[kind])} />
          {kind === "same" ? "Same" : KIND_LABEL[kind]}
        </li>
      ))}
    </ul>
  );
}

function Figure({ term, value, note }: { term: string; value: string; note?: string }) {
  return (
    <div className="bg-paper px-4 py-3">
      <dt className="text-xs text-ink-faint">{term}</dt>
      <dd className="mt-1 font-mono text-xl text-ink tabular-nums">{value}</dd>
      {note && <dd className="mt-0.5 truncate text-xs text-ink-muted">{note}</dd>}
    </div>
  );
}

function ListenButton({ label, onClick, children }: { label: string; onClick: () => void; children: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={`Listen to the ${label}`}
      className="inline-flex h-7 items-center gap-1 border border-rule-strong px-2 text-xs text-ink hover:border-ink"
    >
      <Headphones aria-hidden className="size-3" />
      {children}
    </button>
  );
}
