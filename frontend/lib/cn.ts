import { clsx, type ClassValue } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

// tailwind-merge needs to know our custom colour names so that, for example,
// "text-ink" and "text-ink-muted" are treated as conflicting text colours.
const twMerge = extendTailwindMerge({
  override: {
    theme: {
      color: [
        "white",
        "transparent",
        "paper",
        "paper-raised",
        "paper-sunken",
        "ink",
        "ink-muted",
        "ink-faint",
        "rule",
        "rule-strong",
        "accent",
        "accent-hover",
        "pass",
        "pass-soft",
        "warn",
        "warn-soft",
        "fail",
        "fail-soft",
      ],
    },
  },
});

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
