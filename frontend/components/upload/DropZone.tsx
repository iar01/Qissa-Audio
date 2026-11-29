"use client";

import { CloudUpload, LoaderCircle, Mic } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { cn } from "@/lib/cn";

interface DropZoneProps {
  onFiles: (files: File[]) => void;
  /** Shows a second way in: recording the chapter in the browser. */
  onRecord?: () => void;
  recordBusy?: boolean;
}

export function DropZone({ onFiles, onRecord, recordBusy = false }: DropZoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  // dragenter and dragleave also fire for child elements, so count them.
  const depth = useRef(0);
  const [dragging, setDragging] = useState(false);

  // Only react to files from the desktop, not to chapter rows being reordered.
  const hasFiles = (event: DragEvent) => event.dataTransfer.types.includes("Files");

  const handleDragEnter = (event: DragEvent) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    depth.current += 1;
    setDragging(true);
  };

  const handleDragLeave = (event: DragEvent) => {
    if (!hasFiles(event)) return;
    depth.current = Math.max(0, depth.current - 1);
    if (depth.current === 0) setDragging(false);
  };

  const handleDrop = (event: DragEvent) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    depth.current = 0;
    setDragging(false);
    const files = Array.from(event.dataTransfer.files);
    if (files.length > 0) onFiles(files);
  };

  return (
    <div
      onDragEnter={handleDragEnter}
      onDragOver={(event) => {
        if (hasFiles(event)) event.preventDefault();
      }}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className={cn(
        "flex flex-col items-center justify-center gap-3 border border-dashed border-rule-strong bg-paper-raised px-6 py-14 text-center transition-colors",
        dragging && "border-ink bg-paper-sunken",
      )}
    >
      <CloudUpload aria-hidden className="size-7 text-ink-muted" strokeWidth={1.5} />
      <p className="text-sm text-ink">
        Drop MP3 files here, or{" "}
        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          className="font-medium underline decoration-rule-strong underline-offset-4 transition-colors hover:decoration-ink"
        >
          choose files
        </button>
      </p>
      <p className="text-xs text-ink-faint">
        One file per chapter, up to 300 MB each. You can arrange and name them before uploading.
      </p>
      {onRecord && (
        <>
          <p aria-hidden className="mt-2 flex w-full max-w-xs items-center gap-3 text-xs text-ink-faint">
            <span className="h-px flex-1 bg-rule" />
            or
            <span className="h-px flex-1 bg-rule" />
          </p>
          <button
            type="button"
            disabled={recordBusy}
            onClick={onRecord}
            className="inline-flex h-10 items-center gap-2 border border-rule-strong px-4 text-sm text-ink transition-colors hover:border-ink disabled:opacity-60"
          >
            {recordBusy ? (
              <LoaderCircle aria-hidden className="size-4 animate-spin" />
            ) : (
              <Mic aria-hidden className="size-4" />
            )}
            Record a chapter
          </button>
        </>
      )}
      <input
        ref={inputRef}
        type="file"
        accept=".mp3,audio/mpeg"
        multiple
        tabIndex={-1}
        className="sr-only"
        onChange={(event) => {
          const files = Array.from(event.target.files ?? []);
          if (files.length > 0) onFiles(files);
          event.target.value = "";
        }}
      />
    </div>
  );
}
