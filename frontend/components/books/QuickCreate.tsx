"use client";

import { LoaderCircle, Plus, X } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { cn } from "@/lib/cn";

interface QuickCreateProps {
  /** The button that opens the form, e.g. "New book". */
  label: string;
  /** What the field asks for, e.g. "Book title". */
  field: string;
  placeholder: string;
  /** Saves the title; a thrown Error's message is shown under the field. */
  onCreate: (title: string) => Promise<void>;
  primary?: boolean;
}

/**
 * A button that turns into a one-field form. Creating a book asks for its
 * title only; everything else can be added later on its own page.
 */
export function QuickCreate({ label, field, placeholder, onCreate, primary = false }: QuickCreateProps) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputId = useId();

  const close = () => {
    setOpen(false);
    setTitle("");
    setError(null);
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!title.trim()) return;
    setSaving(true);
    setError(null);
    try {
      await onCreate(title.trim());
      close();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create it.");
    } finally {
      setSaving(false);
    }
  };

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className={cn(
          "inline-flex items-center gap-1.5 px-3 py-2 text-sm transition-colors",
          primary
            ? "bg-ink font-medium text-paper hover:bg-accent"
            : "border border-rule-strong text-ink hover:border-ink",
        )}
      >
        <Plus aria-hidden className="size-4" />
        {label}
      </button>
    );
  }

  return (
    <form onSubmit={(event) => void submit(event)} className="flex flex-col gap-1">
      <label htmlFor={inputId} className="sr-only">
        {field}
      </label>
      <div className="flex items-stretch">
        <input
          id={inputId}
          type="text"
          value={title}
          maxLength={200}
          autoComplete="off"
          autoFocus
          placeholder={placeholder}
          onChange={(event) => setTitle(event.target.value)}
          onKeyDown={(event) => event.key === "Escape" && close()}
          className="h-9 w-64 border border-ink bg-paper-raised px-3 text-sm text-ink placeholder:text-ink-faint"
        />
        <button
          type="submit"
          disabled={saving || !title.trim()}
          className="inline-flex h-9 items-center gap-1.5 bg-ink px-3 text-sm font-medium text-paper transition-colors hover:bg-accent disabled:opacity-50"
        >
          {saving && <LoaderCircle aria-hidden className="size-4 animate-spin" />}
          Create
        </button>
        <button
          type="button"
          aria-label="Cancel"
          onClick={close}
          className="inline-flex size-9 items-center justify-center text-ink-muted hover:text-ink"
        >
          <X aria-hidden className="size-4" />
        </button>
      </div>
      {error && <p className="text-xs text-fail">{error}</p>}
    </form>
  );
}
