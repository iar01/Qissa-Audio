import { cn } from "@/lib/cn";
import { scoreTone } from "@/lib/verdict";

const FILL = { pass: "bg-pass", warn: "bg-warn", fail: "bg-fail", neutral: "bg-ink-muted" } as const;
const SEGMENTS = Array.from({ length: 10 }, (_, i) => i);

export function QualityMeter({ score }: { score: number }) {
  const fill = FILL[scoreTone(score)];
  return (
    <div className="flex items-center gap-2">
      <div
        role="meter"
        aria-label="Quality score"
        aria-valuemin={1}
        aria-valuemax={10}
        aria-valuenow={score}
        className="flex gap-0.5"
      >
        {SEGMENTS.map((i) => (
          <span key={i} className={cn("h-3 w-1.5", i < score ? fill : "bg-rule")} />
        ))}
      </div>
      <span className="font-mono text-sm text-ink tabular-nums">
        {score}
        <span className="text-ink-faint">/10</span>
      </span>
    </div>
  );
}
