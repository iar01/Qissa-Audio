"use client";

import { ArrowDown, ArrowDownAZ, ArrowUp, GripVertical, Plus, Upload, X } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { cn } from "@/lib/cn";
import { formatBytes, formatChapter } from "@/lib/format";
import type { StagedFile } from "@/lib/staging";

// Marks a row drag so the file drop zone ignores it.
export const ROW_DRAG_TYPE = "application/x-qissa-chapter";

interface StagingListProps {
  items: StagedFile[];
  firstChapter: number;
  onTitleChange: (id: string, title: string) => void;
  onMove: (from: number, to: number) => void;
  onRemove: (id: string) => void;
  onSortByFilename: () => void;
  onClear: () => void;
  onUpload: () => void;
  /** More files chosen with "Add chapters"; they join the end of the list. */
  onAddFiles: (files: File[]) => void;
}

const iconButton =
  "inline-flex size-8 items-center justify-center text-ink-muted transition-colors hover:bg-paper-sunken hover:text-ink disabled:text-rule-strong disabled:hover:bg-transparent";

const textButton =
  "inline-flex items-center gap-1.5 text-sm text-ink-muted underline decoration-rule-strong underline-offset-4 transition-colors hover:text-ink hover:decoration-ink";

export function StagingList({
  items,
  firstChapter,
  onTitleChange,
  onMove,
  onRemove,
  onSortByFilename,
  onClear,
  onUpload,
  onAddFiles,
}: StagingListProps) {
  const pickerRef = useRef<HTMLInputElement>(null);
  // Only the grip starts a drag, so selecting text in the title field still works.
  const [armedId, setArmedId] = useState<string | null>(null);
  const [dragIndex, setDragIndex] = useState<number | null>(null);
  const [overIndex, setOverIndex] = useState<number | null>(null);

  const endDrag = () => {
    setArmedId(null);
    setDragIndex(null);
    setOverIndex(null);
  };

  const handleDragStart = (event: DragEvent, index: number) => {
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData(ROW_DRAG_TYPE, String(index));
    setDragIndex(index);
  };

  const handleDragOver = (event: DragEvent, index: number) => {
    if (dragIndex === null) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    if (overIndex !== index) setOverIndex(index);
  };

  const handleDrop = (event: DragEvent, index: number) => {
    if (dragIndex === null) return;
    event.preventDefault();
    onMove(dragIndex, index);
    endDrag();
  };

  const count = items.length;

  return (
    <section aria-labelledby="staging-heading" className="border border-rule bg-paper-raised">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-b border-rule px-4 py-3">
        <div className="flex items-baseline gap-3">
          <h2 id="staging-heading" className="font-serif text-lg">
            Arrange chapters
          </h2>
          <p className="text-sm text-ink-muted">
            {count} {count === 1 ? "file" : "files"}
          </p>
        </div>
        <p className="text-xs text-ink-faint">Drag the grip or use the arrows. Chapter numbers follow the order.</p>
      </div>

      <ol>
        {items.map((item, index) => {
          const chapter = firstChapter + index;
          const isDragging = dragIndex === index;
          const isTarget = overIndex === index && dragIndex !== null && dragIndex !== index;
          const dropsBelow = dragIndex !== null && dragIndex < index;
          return (
            <li
              key={item.id}
              draggable={armedId === item.id}
              onDragStart={(event) => handleDragStart(event, index)}
              onDragOver={(event) => handleDragOver(event, index)}
              onDrop={(event) => handleDrop(event, index)}
              onDragEnd={endDrag}
              className={cn(
                "grid grid-cols-[auto_2.25rem_minmax(0,1fr)_auto] items-center gap-x-3 border-b border-rule px-2 py-2 last:border-b-0",
                isDragging && "opacity-40",
                isTarget && dropsBelow && "shadow-[inset_0_-2px_0_var(--color-ink)]",
                isTarget && !dropsBelow && "shadow-[inset_0_2px_0_var(--color-ink)]",
              )}
            >
              <span
                aria-hidden
                onPointerDown={() => setArmedId(item.id)}
                onPointerUp={() => setArmedId(null)}
                className="flex h-8 w-6 cursor-grab items-center justify-center text-ink-faint hover:text-ink active:cursor-grabbing"
              >
                <GripVertical className="size-4" />
              </span>

              <span className="font-mono text-sm text-ink-muted tabular-nums">{formatChapter(chapter)}</span>

              <div className="min-w-0">
                <input
                  type="text"
                  value={item.title}
                  maxLength={200}
                  aria-label={`Title for chapter ${chapter}`}
                  placeholder="Chapter title"
                  onChange={(event) => onTitleChange(item.id, event.target.value)}
                  className="h-8 w-full border border-transparent bg-transparent px-2 text-sm text-ink transition-colors placeholder:text-ink-faint hover:border-rule focus:border-rule-strong focus:bg-paper"
                />
                <p className="truncate px-2 font-mono text-xs text-ink-faint" title={item.file.name}>
                  {item.file.name} · {formatBytes(item.file.size)}
                </p>
              </div>

              <span className="flex">
                <button
                  type="button"
                  aria-label={`Move chapter ${chapter} up`}
                  disabled={index === 0}
                  onClick={() => onMove(index, index - 1)}
                  className={iconButton}
                >
                  <ArrowUp aria-hidden className="size-4" />
                </button>
                <button
                  type="button"
                  aria-label={`Move chapter ${chapter} down`}
                  disabled={index === count - 1}
                  onClick={() => onMove(index, index + 1)}
                  className={iconButton}
                >
                  <ArrowDown aria-hidden className="size-4" />
                </button>
                <button
                  type="button"
                  aria-label={`Remove ${item.file.name}`}
                  onClick={() => onRemove(item.id)}
                  className={iconButton}
                >
                  <X aria-hidden className="size-4" />
                </button>
              </span>
            </li>
          );
        })}
      </ol>

      <div className="flex flex-wrap items-center justify-between gap-4 border-t border-rule px-4 py-3">
        <div className="flex flex-wrap gap-5">
          <button type="button" onClick={() => pickerRef.current?.click()} className={textButton}>
            <Plus aria-hidden className="size-4" />
            Add chapters
          </button>
          <input
            ref={pickerRef}
            type="file"
            accept=".mp3,audio/mpeg"
            multiple
            hidden
            onChange={(event) => {
              const files = Array.from(event.currentTarget.files ?? []);
              // Reset so the same file can be picked again after it was removed.
              event.currentTarget.value = "";
              if (files.length > 0) onAddFiles(files);
            }}
          />
          <button type="button" onClick={onSortByFilename} className={textButton}>
            <ArrowDownAZ aria-hidden className="size-4" />
            Sort by filename
          </button>
          <button type="button" onClick={onClear} className={textButton}>
            Clear
          </button>
        </div>
        <button
          type="button"
          onClick={onUpload}
          className="inline-flex h-10 items-center gap-2 bg-ink px-4 text-sm font-medium text-paper transition-colors hover:bg-accent"
        >
          <Upload aria-hidden className="size-4" />
          Upload {count} {count === 1 ? "chapter" : "chapters"}
        </button>
      </div>
    </section>
  );
}
