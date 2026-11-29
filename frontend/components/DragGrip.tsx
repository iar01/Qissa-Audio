"use client";

import { GripVertical } from "lucide-react";

/**
 * The handle of a draggable row. Dragging is done on the row itself; the grip shows where to
 * hold it, and doubles as the keyboard way to move: focus it and press the up or down arrow.
 */
export function DragGrip({
  label,
  disabled,
  onStep,
}: {
  /** For screen readers, e.g. "Move The Boy Who Lived". */
  label: string;
  disabled?: boolean;
  onStep: (step: -1 | 1) => void;
}) {
  return (
    <button
      type="button"
      aria-label={`${label}. Drag, or press the up and down arrows.`}
      disabled={disabled}
      onKeyDown={(event) => {
        if (event.key === "ArrowUp" || event.key === "ArrowDown") {
          event.preventDefault();
          onStep(event.key === "ArrowUp" ? -1 : 1);
        }
      }}
      className="inline-flex size-9 cursor-grab items-center justify-center text-ink-faint transition-colors hover:text-ink active:cursor-grabbing disabled:cursor-wait disabled:opacity-40"
    >
      <GripVertical aria-hidden className="size-4" />
    </button>
  );
}
