import { PEAK_LIMIT_DB, type Level } from "@/lib/audioLevel";
import { cn } from "@/lib/cn";

const FLOOR_DB = -60;

/** Where a level sits on the meter, from 0 (FLOOR_DB or quieter) to 100 (0 dBFS). */
function position(db: number): number {
  return Math.min(100, Math.max(0, ((db - FLOOR_DB) / -FLOOR_DB) * 100));
}

/** A horizontal level meter: average level as the bar, the latest peak as a tick, and a red
 * line at the retailers' peak limit. Drawn in SVG so its widths need no inline style. */
export function LevelMeter({ level, className }: { level: Level; className?: string }) {
  const limit = position(PEAK_LIMIT_DB);
  return (
    <div className={className}>
      <svg
        viewBox="0 0 100 10"
        preserveAspectRatio="none"
        role="meter"
        aria-label="Microphone level"
        aria-valuemin={FLOOR_DB}
        aria-valuemax={0}
        aria-valuenow={Math.round(level.peakDb)}
        aria-valuetext={`Peak ${Math.round(level.peakDb)} dB`}
        className="h-3 w-full border border-rule-strong bg-paper-sunken"
      >
        <rect
          x={0}
          y={0}
          height={10}
          width={position(level.rmsDb)}
          className={level.clipped ? "fill-fail" : "fill-pass"}
        />
        <rect x={Math.max(0, position(level.peakDb) - 0.6)} y={0} height={10} width={0.6} className="fill-ink" />
        <rect x={limit} y={0} height={10} width={0.5} className="fill-fail" />
      </svg>
      <div className="mt-1 flex justify-between font-mono text-[0.6875rem] text-ink-faint tabular-nums">
        <span>{FLOOR_DB} dB</span>
        <span className={cn(level.clipped && "text-fail")}>
          {level.clipped ? "Too loud" : `peak ${Math.round(level.peakDb)} dB`}
        </span>
        <span>0</span>
      </div>
    </div>
  );
}
