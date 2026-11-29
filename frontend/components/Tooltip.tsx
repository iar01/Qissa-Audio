"use client";

import { useId, type KeyboardEvent, type ReactNode } from "react";
import { cn } from "@/lib/cn";

interface TooltipProps {
  /** What the tooltip says. */
  content: ReactNode;
  /** The visible trigger, rendered inside a focusable button. */
  children: ReactNode;
  /** Screen-reader name for the trigger when it has no visible text (an icon). */
  label?: string;
  className?: string;
  /** "bottom" for triggers near the top of the page (the header), where above would be off-screen. */
  placement?: "top" | "bottom";
  /** "end" lines the tip up with the trigger's right edge, for triggers near the right of the page. */
  align?: "center" | "end";
}

const PLACEMENT = {
  top: { tip: "bottom-full mb-2", arrow: "top-full border-t-ink" },
  bottom: { tip: "top-full mt-2", arrow: "bottom-full border-b-ink" },
} as const;

const ALIGN = {
  center: { tip: "left-1/2 -translate-x-1/2", arrow: "left-1/2 -translate-x-1/2" },
  end: { tip: "right-0", arrow: "right-3" },
} as const;

/**
 * Shows `content` above the trigger on hover and on keyboard focus.
 * Escape hides it again. Pure CSS (group-hover / group-focus-within), no state.
 */
export function Tooltip({ content, children, label, className, placement = "top", align = "center" }: TooltipProps) {
  const id = useId();

  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === "Escape") event.currentTarget.blur();
  };

  return (
    <span className="group relative inline-flex">
      <button
        type="button"
        aria-label={label}
        aria-describedby={id}
        onKeyDown={handleKeyDown}
        className={cn("inline-flex cursor-help items-center rounded-sm", className)}
      >
        {children}
      </button>
      <span
        role="tooltip"
        id={id}
        className={cn(
          "pointer-events-none invisible absolute z-30 w-72 max-w-[calc(100vw-2rem)] bg-ink px-3",
          PLACEMENT[placement].tip,
          ALIGN[align].tip,
          "py-2 text-left font-sans text-xs leading-relaxed font-normal tracking-normal whitespace-normal text-paper opacity-0 transition-opacity duration-150 group-focus-within:visible group-focus-within:opacity-100 group-hover:visible group-hover:opacity-100",
        )}
      >
        {content}
        <span
          aria-hidden
          className={cn("absolute border-4 border-transparent", PLACEMENT[placement].arrow, ALIGN[align].arrow)}
        />
      </span>
    </span>
  );
}
