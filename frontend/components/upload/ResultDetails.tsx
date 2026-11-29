import { ArrowRight, CircleCheck, LoaderCircle } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { formatDateTime, formatDuration } from "@/lib/format";
import type { UploadResult } from "@/lib/types";
import { originalName } from "@/lib/matchName";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="text-xs font-medium tracking-[0.14em] text-ink-muted uppercase">{title}</h3>
      <div className="mt-2 text-sm leading-relaxed text-ink">{children}</div>
    </section>
  );
}

function Ok({ children }: { children: ReactNode }) {
  return (
    <p className="flex items-start gap-1.5 text-pass">
      <CircleCheck aria-hidden className="mt-0.5 size-4 shrink-0" />
      <span>{children}</span>
    </p>
  );
}

export function DuplicateSummary({ result }: { result: UploadResult }) {
  const { duplicate, review } = result;

  const reviewLink = review.required && review.review_id && (
    <Link
      href={`/reviews/${review.review_id}`}
      className="mt-2 inline-flex items-center gap-1.5 font-medium text-accent underline decoration-accent/40 underline-offset-4 hover:text-accent-hover"
    >
      Choose which file to keep
      <ArrowRight aria-hidden className="size-4" />
    </Link>
  );

  if (review.reason === "chapter_slot_taken") {
    return (
      <>
        <p className="text-warn">
          Chapter {result.chapter_number} of this book already has a file. This one is kept aside until you choose which
          to keep.
        </p>
        {reviewLink}
      </>
    );
  }

  if (result.status === "processing" && duplicate.match_type !== "exact") {
    return (
      <p className="flex items-start gap-1.5 text-ink-muted">
        <LoaderCircle aria-hidden className="mt-0.5 size-4 shrink-0 motion-safe:animate-spin" />
        <span>No exact copy found. Listening for re-exports of the book&apos;s other chapters now.</span>
      </p>
    );
  }

  // A near match is not a duplicate (the bytes differ), but it still names the file it sounds like.
  if (!duplicate.match_type || !duplicate.original_filename || !duplicate.original_uploaded_at) {
    return <Ok>No match among earlier uploads.</Ok>;
  }

  const named = originalName(duplicate);
  const original = (
    <>
      {named === duplicate.original_filename ? (
        <span className="font-mono text-[0.8125rem]">{named}</span>
      ) : (
        <>
          <span className="text-ink">{named}</span>{" "}
          <span className="font-mono text-[0.8125rem] text-ink-muted">({duplicate.original_filename})</span>
        </>
      )}
      , uploaded {formatDateTime(duplicate.original_uploaded_at)}
    </>
  );

  if (duplicate.match_type === "exact") {
    const otherBook =
      duplicate.original_book_id && duplicate.original_book_id !== result.book_id
        ? (duplicate.original_book_title ?? duplicate.original_book_id)
        : null;
    return (
      <p>
        The same audio as {original}
        {otherBook && <> in {otherBook}</>}. Tags aside, nothing differs, so nothing new was stored.
      </p>
    );
  }

  const percent = Math.round((duplicate.similarity ?? 0) * 100);
  return (
    <>
      {duplicate.match_type === "retake" ? (
        <p>
          Possibly the same text as {original}, read again in a new recording (score {percent} out of 100). This check
          is experimental, so listen to both before you choose.
        </p>
      ) : duplicate.match_type === "partial" ? (
        <p>
          A revised version of {original}: {percent}% of the audio is the same. The review shows what changed.
        </p>
      ) : (
        <p>
          The same recording as {original} ({percent}% match), re-exported or re-encoded.
        </p>
      )}
      {reviewLink}
    </>
  );
}

export function ResultDetails({ result }: { result: UploadResult }) {
  const { quality, duration } = result;

  return (
    <div className="grid gap-6 border-l-2 border-rule pl-4 md:grid-cols-3">
      <Section title="Retail spec">
        {quality.issues.length === 0 ? (
          <Ok>{quality.sound_checked ? "Meets the retail spec." : "The file format meets the retail spec."}</Ok>
        ) : (
          <ul className="list-disc space-y-1 pl-4 marker:text-fail">
            {quality.issues.map((issue) => (
              <li key={issue}>{issue}</li>
            ))}
          </ul>
        )}
        {!quality.sound_checked && (
          <p className="mt-2 text-ink-muted">
            {result.book_id
              ? "Loudness, peaks, noise and room tone are being measured. The score is updated when they are."
              : "Loudness, peaks, noise and room tone are measured for chapters of a book only."}
          </p>
        )}
      </Section>

      <Section title="Length">
        <p className="font-mono tabular-nums">{formatDuration(duration.seconds)}</p>
        {duration.is_outlier && duration.outlier_reason ? (
          <p className="mt-1 text-warn">{duration.outlier_reason}</p>
        ) : (
          <p className="mt-1 text-ink-muted">Within the expected range.</p>
        )}
      </Section>

      <Section title="Duplicates">
        <DuplicateSummary result={result} />
        <p className="mt-2 truncate font-mono text-xs text-ink-faint" title={result.sha256}>
          SHA-256 {result.sha256.slice(0, 16)}
        </p>
      </Section>
    </div>
  );
}
