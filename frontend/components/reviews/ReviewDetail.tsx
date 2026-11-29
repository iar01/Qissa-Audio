"use client";

import { ArrowLeft, ArrowRight, CircleCheck, LoaderCircle, Star, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { InfoTip } from "@/components/InfoTip";
import { LoadError, Loading } from "@/components/LoadState";
import { QualityMeter } from "@/components/QualityMeter";
import { StatusBadge } from "@/components/StatusBadge";
import { ApiError, fetchReview, resolveReview } from "@/lib/api";
import { cn } from "@/lib/cn";
import { formatBytes, formatChapter, formatDateTime, formatSampleRate } from "@/lib/format";
import type { KeepChoice, Review, ReviewSide } from "@/lib/types";
import { toast } from "@/lib/toasts";
import { useFetch } from "@/lib/useFetch";
import { useLiveRefresh } from "@/lib/useLive";
import { ChangeMap, type ListenSide } from "./ChangeMap";
import { ComparePlayer } from "./ComparePlayer";
import { DECISION_LABELS, reviewHeading, reviewIntro, reviewSubject } from "./reviewText";

const STATUS_WORDS: Record<ReviewSide["status"], string> = {
  processing: "still being checked",
  active: "the chapter's file",
  pending_review: "waiting",
  superseded: "kept on disk as replaced",
  rejected: "kept on disk as not chosen",
  duplicate: "a duplicate",
};

export function ReviewDetail() {
  const { reviewId } = useParams<{ reviewId: string }>();
  const { data, error, loading, reload, refresh } = useFetch(reviewId, fetchReview);
  // Someone else may decide this review in another tab; show their decision at once.
  useLiveRefresh(refresh, (message) => message.type === "review.resolved" && message.review_id === reviewId);
  const [updated, setUpdated] = useState<Review | null>(null);
  const [saving, setSaving] = useState<KeepChoice | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  // Keeping the new upload takes the current file out of the book, so it is confirmed first.
  const [confirmingNew, setConfirmingNew] = useState(false);
  // A "Listen" click on the change map: which player jumps where.
  const [cue, setCue] = useState<{ side: ListenSide; at: number; key: number } | null>(null);

  if (loading)
    return (
      <Shell>
        <Loading label="Loading review" />
      </Shell>
    );
  if (error || !data)
    return (
      <Shell>
        <LoadError message={error ?? "Review not found."} onRetry={reload} />
      </Shell>
    );

  const review = updated?.review_id === data.review_id ? updated : data;
  const open = review.status === "open";

  const choose = async (keep: KeepChoice) => {
    setConfirmingNew(false);
    setSaving(keep);
    setSaveError(null);
    try {
      setUpdated(await resolveReview(review.review_id, keep));
      toast({
        tone: "pass",
        title: "Choice saved",
        body: keep === "both" ? "Both files stay in the book." : "The book now uses the file you chose.",
      });
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Could not save your choice.");
      // Someone else decided first: show what they chose.
      if (err instanceof ApiError && err.code === "review_already_resolved") reload();
    } finally {
      setSaving(null);
    }
  };

  const recommendedName = review.recommended_keep === "new" ? "the new upload" : "the current file";
  const listen = (side: ListenSide, at: number) => setCue({ side, at, key: Date.now() });
  const cueFor = (side: ListenSide) => (cue?.side === side ? { at: cue.at, key: cue.key } : null);

  return (
    <Shell>
      <Link
        href="/reviews"
        className="inline-flex items-center gap-1.5 text-sm text-ink-muted transition-colors hover:text-ink"
      >
        <ArrowLeft aria-hidden className="size-4" />
        All reviews
      </Link>

      <header className="mt-6 max-w-3xl">
        <p className="text-xs tracking-[0.08em] text-ink-faint uppercase">
          {review.book_id ? (
            <Link href={`/books/${review.book_id}`} className="hover:text-ink">
              {reviewSubject(review)}
            </Link>
          ) : (
            reviewSubject(review)
          )}
        </p>
        <h1 className="mt-2 font-serif text-4xl leading-[1.1] tracking-tight">{reviewHeading(review)}</h1>
        <p className="mt-4 text-base leading-relaxed text-ink-muted">{reviewIntro(review)}</p>
      </header>

      {open ? (
        <p className="mt-8 flex max-w-3xl items-start gap-2 border-l-2 border-accent bg-paper-raised px-4 py-3 text-sm leading-relaxed">
          <Star aria-hidden className="mt-0.5 size-4 shrink-0 text-accent" />
          <span>
            Suggested: keep {recommendedName}. <span className="text-ink-muted">{review.recommendation_reason}</span>
          </span>
        </p>
      ) : (
        <div
          role="status"
          className="mt-8 flex max-w-3xl items-start gap-2 border-l-2 border-pass bg-pass-soft px-4 py-3 text-sm leading-relaxed"
        >
          <CircleCheck aria-hidden className="mt-0.5 size-4 shrink-0 text-pass" />
          <p>
            <span className="font-medium">{review.decision ? DECISION_LABELS[review.decision] : "Decided"}</span>
            {review.resolved_at && <span className="text-ink-muted">, {formatDateTime(review.resolved_at)}</span>}
            {review.resolved_by && <span className="text-ink-muted"> by {review.resolved_by}</span>}.{" "}
            <span className="text-ink-muted">
              {review.new.filename} is {STATUS_WORDS[review.new.status]}, and {review.existing.filename} is{" "}
              {STATUS_WORDS[review.existing.status]}.
            </span>
            {review.book_id && (
              <Link
                href={`/books/${review.book_id}`}
                className="ml-2 inline-flex items-center gap-1 text-ink underline decoration-rule-strong underline-offset-4"
              >
                Open the book
                <ArrowRight aria-hidden className="size-3.5" />
              </Link>
            )}
          </p>
        </div>
      )}

      {saveError && (
        <p role="alert" className="mt-4 flex items-center gap-2 text-sm text-fail">
          <TriangleAlert aria-hidden className="size-4" />
          {saveError}
        </p>
      )}

      {review.comparison && <ChangeMap comparison={review.comparison} onListen={listen} />}

      <div className="mt-8 grid gap-px border border-rule bg-rule md:grid-cols-2">
        <SideCard
          heading="Current file"
          side={review.existing}
          recommended={open && review.recommended_keep === "existing"}
          kept={review.decision === "existing" || review.decision === "both"}
          decided={!open}
          cue={cueFor("existing")}
          action={
            open && (
              <KeepButton
                primary={review.recommended_keep === "existing"}
                busy={saving === "existing"}
                disabled={saving != null}
                onClick={() => void choose("existing")}
              >
                Keep the current file
              </KeepButton>
            )
          }
        />
        <SideCard
          heading="New upload"
          side={review.new}
          recommended={open && review.recommended_keep === "new"}
          kept={review.decision === "new" || review.decision === "both"}
          decided={!open}
          cue={cueFor("new")}
          action={
            open &&
            (confirmingNew ? (
              <div role="alert" className="border-l-2 border-fail bg-fail-soft px-4 py-3 text-sm">
                <p className="flex items-center gap-2 font-medium text-ink">
                  <TriangleAlert aria-hidden className="size-4 shrink-0 text-fail" />
                  This action would remove the older chapter.
                </p>
                <p className="mt-1 text-ink-muted">
                  {review.existing.filename} leaves the book. It stays on disk, marked as replaced.
                </p>
                <div className="mt-3 flex flex-wrap gap-2">
                  <KeepButton
                    primary
                    busy={saving === "new"}
                    disabled={saving != null}
                    onClick={() => void choose("new")}
                  >
                    Keep the new upload
                  </KeepButton>
                  <KeepButton
                    primary={false}
                    busy={false}
                    disabled={saving != null}
                    onClick={() => setConfirmingNew(false)}
                  >
                    Cancel
                  </KeepButton>
                </div>
              </div>
            ) : (
              <KeepButton
                primary={review.recommended_keep === "new"}
                busy={saving === "new"}
                disabled={saving != null}
                onClick={() => (review.existing.status === "active" ? setConfirmingNew(true) : void choose("new"))}
              >
                Keep the new upload
              </KeepButton>
            ))
          }
        />
      </div>

      {open && (
        <div className="mt-6 text-sm text-ink-muted">
          {review.can_keep_both ? (
            <KeepButton
              primary={false}
              busy={saving === "both"}
              disabled={saving != null}
              onClick={() => void choose("both")}
            >
              Keep both
            </KeepButton>
          ) : (
            <p>Keeping both is not offered here, because a chapter ships with exactly one file.</p>
          )}
        </div>
      )}
    </Shell>
  );
}

interface SideCardProps {
  heading: string;
  side: ReviewSide;
  recommended: boolean;
  kept: boolean;
  decided: boolean;
  cue?: { at: number; key: number } | null;
  action: ReactNode;
}

function SideCard({ heading, side, recommended, kept, decided, cue, action }: SideCardProps) {
  return (
    <section aria-label={heading} className={cn("flex flex-col bg-paper p-6", decided && !kept && "opacity-70")}>
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-xs tracking-[0.08em] text-ink-faint uppercase">{heading}</h2>
        {recommended && (
          <span className="inline-flex items-center gap-1 text-xs font-medium text-accent">
            <Star aria-hidden className="size-3.5 fill-current" />
            Suggested
          </span>
        )}
        {decided && <StatusBadge tone={kept ? "pass" : "neutral"} label={kept ? "Kept" : "Not kept"} />}
      </div>

      <p className="mt-3 truncate font-serif text-2xl leading-snug" title={side.filename}>
        {side.chapter_title ?? side.filename}
      </p>
      <p className="truncate font-mono text-xs text-ink-faint">
        {[
          side.chapter_number == null ? null : `Chapter ${formatChapter(side.chapter_number)}`,
          side.chapter_title && side.filename,
        ]
          .filter(Boolean)
          .join(" / ") || "\u00a0"}
      </p>

      <div className="mt-5">
        <ComparePlayer src={side.audio_url} durationS={side.duration_s} label={heading.toLowerCase()} cue={cue} />
      </div>

      <dl className="mt-6 grid grid-cols-[8rem_minmax(0,1fr)] gap-y-2.5 text-sm">
        <Row term="Quality">
          <QualityMeter score={side.quality_score} />
        </Row>
        <Row term="Retail spec">
          {side.meets_retail_spec ? (
            <StatusBadge tone="pass" label="Meets spec" />
          ) : (
            <StatusBadge tone="fail" label="Below retail spec" />
          )}
        </Row>
        <Row term="Length">
          <span className="inline-flex items-center gap-1.5 font-mono tabular-nums">
            {side.duration}
            {side.is_outlier && (
              <InfoTip
                icon={TriangleAlert}
                label="Unusual length"
                text={side.outlier_reason ?? "This chapter's length is unusual."}
                className="text-warn hover:bg-warn-soft"
              />
            )}
          </span>
        </Row>
        <Row term="Bitrate">
          <span className="font-mono tabular-nums">
            {side.bitrate_kbps} kbps {side.bitrate_mode}
          </span>
        </Row>
        <Row term="Sample rate">
          <span className="font-mono tabular-nums">{formatSampleRate(side.sample_rate_hz)}</span>
        </Row>
        <Row term="Channels">{side.channels === 1 ? "Mono" : side.channels === 2 ? "Stereo" : side.channels}</Row>
        <Row term="Size">
          <span className="font-mono tabular-nums">{formatBytes(side.size_bytes)}</span>
        </Row>
        <Row term="Uploaded">{formatDateTime(side.uploaded_at)}</Row>
      </dl>

      <div className="mt-6 border-t border-rule pt-4 text-sm">
        {side.issues.length === 0 ? (
          <p className="flex items-center gap-2 text-ink-muted">
            <CircleCheck aria-hidden className="size-4 text-pass" />
            No problems found.
          </p>
        ) : (
          <ul className="space-y-1.5">
            {side.issues.map((issue) => (
              <li key={issue} className="flex items-start gap-2 text-ink-muted">
                <TriangleAlert aria-hidden className="mt-0.5 size-3.5 shrink-0 text-warn" />
                {issue}
              </li>
            ))}
          </ul>
        )}
      </div>

      {action && <div className="mt-auto pt-6">{action}</div>}
    </section>
  );
}

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-ink-muted">{term}</dt>
      <dd className="min-w-0">{children}</dd>
    </>
  );
}

interface KeepButtonProps {
  primary: boolean;
  busy: boolean;
  disabled: boolean;
  onClick: () => void;
  children: ReactNode;
}

function KeepButton({ primary, busy, disabled, onClick, children }: KeepButtonProps) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={cn(
        "inline-flex items-center gap-2 px-4 py-2.5 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-60",
        primary ? "bg-ink text-paper hover:bg-accent" : "border border-rule-strong text-ink hover:border-ink",
      )}
    >
      {busy && <LoaderCircle aria-hidden className="size-4 animate-spin" />}
      {children}
    </button>
  );
}

function Shell({ children }: { children: ReactNode }) {
  return <div className="mx-auto w-full max-w-6xl px-6 py-12">{children}</div>;
}
