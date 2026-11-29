"use client";

import {
  CircleCheck,
  Download,
  ExternalLink,
  LoaderCircle,
  OctagonX,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";
import { useState } from "react";
import { LoadError, Loading } from "@/components/LoadState";
import { fetchBookDeliveries, fetchReadiness, preparePackage, readinessKey, startDownload } from "@/lib/api";
import { cn } from "@/lib/cn";
import { formatChapter } from "@/lib/format";
import type { ReadinessCheck, RetailerSlug } from "@/lib/types";
import { useFetch } from "@/lib/useFetch";
import { useLiveRefresh } from "@/lib/useLive";
import { DeliveryTracker } from "./DeliveryTracker";
import { DownloadWarning } from "./DownloadWarning";

const RETAILERS: { slug: RetailerSlug; label: string }[] = [
  { slug: "acx", label: "Audible (ACX)" },
  { slug: "apple", label: "Apple Books" },
  { slug: "spotify", label: "Spotify" },
];

const STATUS: Record<ReadinessCheck["status"], { icon: LucideIcon; className: string; label: string }> = {
  pass: { icon: CircleCheck, className: "text-pass", label: "Passes" },
  warn: { icon: TriangleAlert, className: "text-warn", label: "Warning" },
  fail: { icon: OctagonX, className: "text-fail", label: "Fails" },
};

/**
 * Whether the book would be accepted by a retailer, what to fix, its upload package, and where it
 * stands with the retailer. A package can be downloaded with failing checks, after a warning.
 */
export function DeliveryPanel({ bookId }: { bookId: string }) {
  const [retailer, setRetailer] = useState<RetailerSlug>("acx");
  const [showPassing, setShowPassing] = useState(false);
  const { data, error, loading, reload, refresh } = useFetch(readinessKey(bookId, retailer), fetchReadiness, {
    keepPrevious: true,
  });
  // A status change does not change readiness, so only the delivery refetches for it.
  useLiveRefresh(
    refresh,
    (message) => message.type === "resync" || (message.type !== "delivery.changed" && message.book_id === bookId),
  );
  const deliveries = useFetch(bookId, fetchBookDeliveries, { keepPrevious: true });
  useLiveRefresh(deliveries.refresh, (message) => message.type === "resync" || message.book_id === bookId);
  const [warning, setWarning] = useState(false);
  const [preparing, setPreparing] = useState(false);
  const [packageError, setPackageError] = useState<string | null>(null);

  const download = async (acceptIssues: boolean) => {
    setPreparing(true);
    setPackageError(null);
    try {
      startDownload(await preparePackage(bookId, retailer, acceptIssues));
      setWarning(false);
    } catch (err) {
      setWarning(false);
      setPackageError(err instanceof Error ? err.message : "The package could not be made. Try again.");
    } finally {
      setPreparing(false);
    }
  };
  const delivery = deliveries.data?.find((d) => d.retailer === retailer);

  const open = data?.checks.filter((c) => c.status !== "pass") ?? [];
  const passing = data?.checks.filter((c) => c.status === "pass") ?? [];
  const shown = showPassing ? [...open, ...passing] : open;

  return (
    <section aria-labelledby="delivery-heading" className="mt-14 border-t-2 border-ink pt-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 id="delivery-heading" className="font-serif text-2xl">
            Retailers
          </h2>
          <p className="mt-1 text-sm text-ink-muted">
            Checks the whole book against what each store accepts, then packages it for upload.
          </p>
        </div>
        <div role="group" aria-label="Retailer" className="flex border border-rule-strong">
          {RETAILERS.map((r) => (
            <button
              key={r.slug}
              type="button"
              aria-pressed={retailer === r.slug}
              onClick={() => {
                setRetailer(r.slug);
                setShowPassing(false);
                setWarning(false);
                setPackageError(null);
              }}
              className={cn(
                "px-3 py-1.5 text-sm transition-colors not-last:border-r not-last:border-rule-strong",
                retailer === r.slug ? "bg-ink text-paper" : "text-ink-muted hover:text-ink",
              )}
            >
              {r.label}
            </button>
          ))}
        </div>
      </div>

      {loading && !data && <Loading label="Checking the book" />}
      {error && !data && <LoadError message={error} onRetry={reload} />}

      {data && (
        <div className={cn("mt-6", loading && "opacity-60")}>
          <div className="flex flex-wrap items-center justify-between gap-4 bg-paper-raised px-5 py-4">
            <p className="text-sm">
              {data.ready ? (
                <span className="inline-flex items-center gap-2 text-pass">
                  <CircleCheck aria-hidden className="size-4" />
                  Ready for {data.retailer.name}
                  {data.warnings > 0 && (
                    <span className="text-warn">
                      , with {data.warnings} {data.warnings === 1 ? "warning" : "warnings"}
                    </span>
                  )}
                </span>
              ) : (
                <span className="inline-flex items-center gap-2 text-fail">
                  <OctagonX aria-hidden className="size-4" />
                  {data.failing} {data.failing === 1 ? "check fails" : "checks fail"}. {data.retailer.name} would reject
                  the book as it is.
                </span>
              )}
            </p>
            <div className="flex flex-wrap items-center gap-4">
              <a
                href={data.retailer.portal_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 text-sm text-ink underline decoration-rule-strong underline-offset-4 hover:decoration-ink"
              >
                {data.retailer.portal}
                <ExternalLink aria-hidden className="size-3.5" />
              </a>
              <button
                type="button"
                disabled={preparing}
                onClick={() => (data.ready ? void download(false) : setWarning(true))}
                className={cn(
                  "inline-flex items-center gap-2 px-4 py-2 text-sm font-medium transition-colors disabled:opacity-60",
                  data.ready
                    ? "bg-ink text-paper hover:bg-accent"
                    : "border border-ink text-ink hover:bg-ink hover:text-paper",
                )}
              >
                {preparing ? (
                  <LoaderCircle aria-hidden className="size-4 animate-spin" />
                ) : (
                  <Download aria-hidden className="size-4" />
                )}
                {preparing ? "Making the package" : "Download package"}
              </button>
            </div>
          </div>

          {packageError && (
            <p role="alert" className="mt-2 inline-flex items-start gap-2 text-sm text-fail">
              <OctagonX aria-hidden className="mt-0.5 size-4 shrink-0" />
              {packageError}
            </p>
          )}

          {shown.length > 0 && (
            <ul className="mt-2">
              {shown.map((check) => (
                <CheckRow key={check.id} check={check} />
              ))}
            </ul>
          )}

          <div className="mt-4 flex flex-wrap items-start justify-between gap-4 text-sm">
            {passing.length > 0 ? (
              <button
                type="button"
                aria-expanded={showPassing}
                onClick={() => setShowPassing((value) => !value)}
                className="text-ink underline decoration-rule-strong underline-offset-4 hover:decoration-ink"
              >
                {showPassing ? "Hide passing checks" : `Show ${passing.length} passing checks`}
              </button>
            ) : (
              <span />
            )}
            <p className="max-w-xl text-ink-faint">
              {data.retailer.note} There is no public upload API, so the package is uploaded in the portal. Its
              UPLOAD-STEPS.txt says how.
            </p>
          </div>

          {delivery && (
            <DeliveryTracker key={retailer} delivery={delivery} ready={data.ready} onSaved={deliveries.refresh} />
          )}

          <DownloadWarning
            open={warning}
            retailerName={data.retailer.name}
            failing={data.checks.filter((c) => c.status === "fail")}
            busy={preparing}
            onDownload={() => void download(true)}
            onClose={() => setWarning(false)}
          />
        </div>
      )}
    </section>
  );
}

function CheckRow({ check }: { check: ReadinessCheck }) {
  const status = STATUS[check.status];
  const Icon = status.icon;
  return (
    <li className="grid grid-cols-[1.25rem_minmax(0,1fr)] gap-x-3 border-b border-rule py-3">
      <Icon aria-label={status.label} className={cn("mt-0.5 size-4", status.className)} />
      <div className="min-w-0">
        <p className="text-sm text-ink">
          {check.label}
          <span className="ml-2 text-xs tracking-[0.08em] text-ink-faint uppercase">{check.group}</span>
        </p>
        <p className="mt-0.5 text-sm text-ink-muted">{check.detail}</p>
        {check.chapters.length > 0 && (
          <ul className="mt-2 space-y-1">
            {check.chapters.map((chapter) => (
              <li key={chapter.upload_id} className="flex gap-3 text-sm">
                <span className="w-8 shrink-0 font-mono text-ink-faint tabular-nums">
                  {chapter.chapter_number == null ? "--" : formatChapter(chapter.chapter_number)}
                </span>
                <span className="min-w-0">
                  <span className="text-ink">{chapter.title}</span>
                  <span className="text-ink-muted">: {chapter.detail}</span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </li>
  );
}
