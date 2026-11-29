"use client";

import { useState, type DragEvent } from "react";

// Marks a row drag, so a file drop zone on the same page can ignore it.
export const ROW_DRAG_TYPE = "application/x-qissa-row";

/**
 * Drag-and-drop reordering for a list of rows. Spread `rowProps(index, onMove)` on each row and
 * make the row `draggable`; `dropLine(index)` gives the class that draws where it will land.
 */
export function useRowDrag() {
  const [dragIndex, setDragIndex] = useState<number | null>(null);
  const [overIndex, setOverIndex] = useState<number | null>(null);

  const end = () => {
    setDragIndex(null);
    setOverIndex(null);
  };

  const rowProps = (index: number, onMove: (from: number, to: number) => void) => ({
    onDragStart: (event: DragEvent) => {
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData(ROW_DRAG_TYPE, String(index));
      setDragIndex(index);
    },
    onDragOver: (event: DragEvent) => {
      if (dragIndex === null) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "move";
      if (overIndex !== index) setOverIndex(index);
    },
    onDrop: (event: DragEvent) => {
      if (dragIndex === null) return;
      event.preventDefault();
      if (dragIndex !== index) onMove(dragIndex, index);
      end();
    },
    onDragEnd: end,
  });

  /** A rule above or below the row the dragged one will take the place of. */
  const dropLine = (index: number): string | false => {
    if (dragIndex === null || overIndex !== index || dragIndex === index) return false;
    return dragIndex < index ? "shadow-[inset_0_-2px_0_var(--color-ink)]" : "shadow-[inset_0_2px_0_var(--color-ink)]";
  };

  return { rowProps, dropLine, draggingIndex: dragIndex };
}
