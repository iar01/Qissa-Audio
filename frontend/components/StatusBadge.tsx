import {
  Archive,
  Ban,
  CircleCheck,
  Clock,
  Copy,
  GitCompareArrows,
  LoaderCircle,
  OctagonX,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";
import { cn } from "@/lib/cn";
import type { Tone } from "@/lib/verdict";

const TONE_CLASSES: Record<Tone, string> = {
  pass: "bg-pass-soft text-pass",
  warn: "bg-warn-soft text-warn",
  fail: "bg-fail-soft text-fail",
  neutral: "bg-paper-sunken text-ink-muted",
};

const LABEL_ICONS: Record<string, LucideIcon> = {
  Ready: CircleCheck,
  Kept: CircleCheck,
  "Meets spec": CircleCheck,
  Duplicate: Copy,
  "Needs your choice": GitCompareArrows,
  "Below retail spec": OctagonX,
  "Unusual length": TriangleAlert,
  Waiting: Clock,
  Checking: LoaderCircle,
  Cancelled: Ban,
  Failed: OctagonX,
  "Not accepted": Ban,
  "Not kept": Ban,
  Replaced: Archive,
};

interface StatusBadgeProps {
  tone: Tone;
  label: string;
  className?: string;
}

export function StatusBadge({ tone, label, className }: StatusBadgeProps) {
  const Icon = LABEL_ICONS[label];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-sm px-1.5 py-0.5 text-xs font-medium whitespace-nowrap",
        TONE_CLASSES[tone],
        className,
      )}
    >
      {Icon && (
        <Icon
          aria-hidden
          className={cn("size-3.5", label === "Checking" && "motion-safe:animate-spin")}
          strokeWidth={2}
        />
      )}
      {label}
    </span>
  );
}
