"use client";

import { ArrowLeft, ExternalLink, LoaderCircle, PencilLine } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";
import { BookTable } from "@/components/books/BookList";
import { LoadError, Loading } from "@/components/LoadState";
import { fetchAuthor, updateAuthor } from "@/lib/api";
import type { AuthorDetail as Author } from "@/lib/types";
import { useFetch } from "@/lib/useFetch";
import { useLiveRefresh } from "@/lib/useLive";

const INPUT =
  "mt-1.5 w-full border border-rule-strong bg-paper-raised px-3 text-sm text-ink placeholder:text-ink-faint transition-colors hover:border-ink-muted";

/** A writer: a short bio, a link, and every book of theirs in the catalogue. */
export function AuthorDetail() {
  const { authorId } = useParams<{ authorId: string }>();
  const { data: author, error, loading, reload, refresh } = useFetch(authorId, fetchAuthor);
  useLiveRefresh(refresh);
  const [editing, setEditing] = useState(false);

  if (loading)
    return (
      <Shell>
        <Loading label="Loading author" />
      </Shell>
    );
  if (error || !author)
    return (
      <Shell>
        <LoadError message={error ?? "Author not found."} onRetry={reload} />
      </Shell>
    );

  return (
    <Shell>
      <Link
        href="/books"
        className="inline-flex items-center gap-1.5 text-sm text-ink-muted transition-colors hover:text-ink"
      >
        <ArrowLeft aria-hidden className="size-4" />
        All books
      </Link>

      <header className="mt-6 flex flex-wrap items-end justify-between gap-6">
        <div className="max-w-2xl">
          <p className="text-xs tracking-[0.08em] text-ink-faint uppercase">Author</p>
          <h1 className="mt-1 font-serif text-4xl leading-[1.1] tracking-tight">{author.name}</h1>
          {author.bio ? (
            <p className="mt-4 text-base leading-relaxed whitespace-pre-line text-ink-muted">{author.bio}</p>
          ) : (
            !editing && <p className="mt-4 text-sm text-ink-faint">No bio yet.</p>
          )}
          {author.website && (
            <a
              href={author.website}
              target="_blank"
              rel="noopener noreferrer"
              className="mt-3 inline-flex items-center gap-1.5 text-sm text-ink underline decoration-rule-strong underline-offset-4 hover:decoration-ink"
            >
              {author.website.replace(/^https?:\/\//, "").replace(/\/$/, "")}
              <ExternalLink aria-hidden className="size-3.5" />
            </a>
          )}
        </div>
        {!editing && (
          <button
            type="button"
            onClick={() => setEditing(true)}
            className="inline-flex items-center gap-2 border border-rule-strong px-4 py-2 text-sm text-ink transition-colors hover:border-ink"
          >
            <PencilLine aria-hidden className="size-4" />
            Edit details
          </button>
        )}
      </header>

      {editing && <EditAuthor author={author} onSaved={refresh} onClose={() => setEditing(false)} />}

      <h2 className="mt-12 font-serif text-xl">
        {author.book_count} {author.book_count === 1 ? "book" : "books"}
      </h2>
      <div className="mt-3 border-t-2 border-ink">
        <BookTable books={author.books} />
      </div>
    </Shell>
  );
}

function EditAuthor({ author, onSaved, onClose }: { author: Author; onSaved: () => void; onClose: () => void }) {
  const [name, setName] = useState(author.name);
  const [bio, setBio] = useState(author.bio ?? "");
  const [website, setWebsite] = useState(author.website ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    const link = website.trim();
    if (link && !/^https?:\/\/\S+$/.test(link)) {
      setError("The website should start with http:// or https://.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await updateAuthor(author.author_id, {
        ...(name.trim() && name.trim() !== author.name ? { name: name.trim() } : {}),
        bio: bio.trim() || null,
        website: link || null,
      });
      onSaved();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the changes.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form
      onSubmit={(event) => void save(event)}
      aria-label="Author details"
      className="mt-8 grid max-w-2xl gap-5 border border-rule bg-paper-raised p-6"
    >
      <label className="block">
        <span className="text-sm text-ink">Name</span>
        <input
          type="text"
          value={name}
          maxLength={200}
          required
          onChange={(e) => setName(e.target.value)}
          className={`${INPUT} h-10`}
        />
        <span className="mt-1 block text-xs text-ink-faint">A new spelling is shown on all of their books.</span>
      </label>
      <label className="block">
        <span className="text-sm text-ink">Bio</span>
        <textarea
          value={bio}
          rows={5}
          maxLength={4000}
          placeholder="A few lines about the writer"
          onChange={(e) => setBio(e.target.value)}
          className={`${INPUT} py-2 leading-relaxed`}
        />
      </label>
      <label className="block">
        <span className="text-sm text-ink">Website</span>
        <input
          type="url"
          value={website}
          maxLength={300}
          placeholder="https://"
          onChange={(e) => setWebsite(e.target.value)}
          className={`${INPUT} h-10`}
        />
      </label>
      <div className="flex flex-wrap items-center gap-4">
        <button
          type="submit"
          disabled={saving}
          className="inline-flex items-center gap-2 bg-ink px-4 py-2 text-sm font-medium text-paper transition-colors hover:bg-accent disabled:opacity-60"
        >
          {saving && <LoaderCircle aria-hidden className="size-4 animate-spin" />}
          Save details
        </button>
        <button type="button" onClick={onClose} className="text-sm text-ink-muted hover:text-ink">
          Cancel
        </button>
        {error && <p className="text-sm text-fail">{error}</p>}
      </div>
    </form>
  );
}

function Shell({ children }: { children: ReactNode }) {
  return <div className="mx-auto w-full max-w-6xl px-6 py-12">{children}</div>;
}
