import { StatusBadge } from "@/components/StatusBadge";
import { Tooltip } from "@/components/Tooltip";
import type { Tone } from "@/lib/verdict";

/** A status badge that lists what was found when hovered or focused. */
export function ExplainedBadge({ tone, label, problems }: { tone: Tone; label: string; problems: string[] }) {
  const content =
    problems.length === 0 ? (
      "Meets the retail spec, normal length, and no duplicate found."
    ) : problems.length === 1 ? (
      problems[0]
    ) : (
      <ul className="list-disc space-y-1 pl-4">
        {problems.map((problem) => (
          <li key={problem}>{problem}</li>
        ))}
      </ul>
    );

  return (
    <Tooltip content={content}>
      <StatusBadge tone={tone} label={label} />
    </Tooltip>
  );
}
