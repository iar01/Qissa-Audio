"use client";

import { Check, LoaderCircle, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { setDeliveryStatus, setDeliverySteps } from "@/lib/api";
import { cn } from "@/lib/cn";
import { DELIVERY_LABEL, DELIVERY_STATUSES, DELIVERY_TONE, historyLine } from "@/lib/deliveries";
import { formatDateTime } from "@/lib/format";
import type { Delivery, DeliveryStatus } from "@/lib/types";

interface DeliveryTrackerProps {
  delivery: Delivery;
  /** From the readiness check, shown while nothing has been sent. */
  ready: boolean;
  onSaved: (delivery: Delivery) => void;
}

const HISTORY_SHOWN = 5;

/**
 * What happened with the retailer, as the person reports it from the portal: the status, the
 * portal steps ticked off, and the history. Qissa cannot see the portal, so nothing here changes
 * on its own.
 */
export function DeliveryTracker({ delivery, ready, onSaved }: DeliveryTrackerProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const [allHistory, setAllHistory] = useState(false);

  const save = async (action: () => Promise<Delivery>) => {
    setBusy(true);
    setError(null);
    try {
      onSaved(await action());
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not save. Try again.");
      return false;
    } finally {
      setBusy(false);
    }
  };

  const mark = (status: DeliveryStatus | null) => {
    if (status === "rejected") {
      setReason(delivery.status === "rejected" ? (delivery.note ?? "") : "");
      setRejecting(true);
      return;
    }
    setRejecting(false);
    void save(() => setDeliveryStatus(delivery.book_id, delivery.retailer, status));
  };

  const toggleStep = (index: number) => {
    const done = delivery.steps_done.includes(index)
      ? delivery.steps_done.filter((i) => i !== index)
      : [...delivery.steps_done, index];
    void save(() => setDeliverySteps(delivery.book_id, delivery.retailer, done));
  };

  const status = delivery.status;
  const history = allHistory ? delivery.history : delivery.history.slice(0, HISTORY_SHOWN);

  return (
    <div className="mt-8 grid gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <div>
        <h3 className="text-xs tracking-[0.08em] text-ink-faint uppercase">Status with {delivery.retailer_name}</h3>
        <p
          className={cn("mt-2 font-serif text-xl", status ? DELIVERY_TONE[status] : ready ? "text-pass" : "text-fail")}
        >
          {status ? DELIVERY_LABEL[status] : ready ? "Ready to send" : "Not ready"}
          {status && delivery.sent_at && (
            <span className="ml-2 font-sans text-sm text-ink-faint">sent {formatDateTime(delivery.sent_at)}</span>
          )}
        </p>
        {status === "rejected" && delivery.note && (
          <p className="mt-1 text-sm text-ink-muted">Reason: {delivery.note}</p>
        )}
        {status && delivery.changed_since_sent && (
          <p className="mt-2 inline-flex items-start gap-2 text-sm text-warn">
            <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
            The chapters have changed since this was sent, so {delivery.retailer_name} has an older version.
          </p>
        )}

        <div role="group" aria-label="Mark as" className="mt-4 flex flex-wrap gap-2">
          {DELIVERY_STATUSES.map((s) => (
            <button
              key={s}
              type="button"
              disabled={busy}
              aria-pressed={status === s}
              onClick={() => mark(s)}
              className={cn(
                "border px-3 py-1.5 text-sm transition-colors disabled:opacity-60",
                status === s ? "border-ink bg-ink text-paper" : "border-rule-strong text-ink-muted hover:text-ink",
              )}
            >
              {DELIVERY_LABEL[s]}
            </button>
          ))}
          {status && (
            <button
              type="button"
              disabled={busy}
              onClick={() => mark(null)}
              className="px-2 py-1.5 text-sm text-ink-muted underline decoration-rule-strong underline-offset-4 hover:text-ink"
            >
              Clear
            </button>
          )}
          {busy && <LoaderCircle aria-label="Saving" className="mt-2 size-4 animate-spin text-ink-faint" />}
        </div>

        {rejecting && (
          <form
            className="mt-4 border border-rule bg-paper-raised p-4"
            onSubmit={(event) => {
              event.preventDefault();
              void save(() => setDeliveryStatus(delivery.book_id, delivery.retailer, "rejected", reason)).then(
                (ok) => ok && setRejecting(false),
              );
            }}
          >
            <label className="block">
              <span className="text-sm text-ink">Why did {delivery.retailer_name} reject it?</span>
              <textarea
                value={reason}
                rows={3}
                maxLength={2000}
                required
                autoFocus
                placeholder="Paste the reason from the retailer's email or portal"
                onChange={(e) => setReason(e.target.value)}
                className="mt-1.5 block w-full border border-rule-strong bg-paper px-3 py-2 text-sm leading-relaxed text-ink focus:border-ink"
              />
            </label>
            <div className="mt-3 flex gap-2">
              <button
                type="submit"
                disabled={busy || reason.trim() === ""}
                className="inline-flex h-9 items-center bg-ink px-4 text-sm font-medium text-paper hover:bg-accent disabled:opacity-60"
              >
                Save as rejected
              </button>
              <button
                type="button"
                onClick={() => setRejecting(false)}
                className="inline-flex h-9 items-center border border-rule-strong px-4 text-sm text-ink hover:border-ink"
              >
                Cancel
              </button>
            </div>
          </form>
        )}

        {error && (
          <p role="alert" className="mt-3 text-sm text-fail">
            {error}
          </p>
        )}

        {delivery.history.length > 0 && (
          <div className="mt-6">
            <h3 className="text-xs tracking-[0.08em] text-ink-faint uppercase">History</h3>
            <ol className="mt-2">
              {history.map((entry, index) => (
                <li key={`${entry.at}-${index}`} className="flex gap-4 border-b border-rule py-2 text-sm">
                  <span className="w-36 shrink-0 text-ink-faint tabular-nums">{formatDateTime(entry.at)}</span>
                  <span className="min-w-0">
                    <span className="text-ink">{historyLine(entry)}</span>
                    {entry.note && <span className="text-ink-muted">: {entry.note}</span>}
                  </span>
                </li>
              ))}
            </ol>
            {delivery.history.length > HISTORY_SHOWN && (
              <button
                type="button"
                aria-expanded={allHistory}
                onClick={() => setAllHistory((v) => !v)}
                className="mt-2 text-sm text-ink underline decoration-rule-strong underline-offset-4 hover:decoration-ink"
              >
                {allHistory ? "Show less" : `Show all ${delivery.history.length}`}
              </button>
            )}
          </div>
        )}
      </div>

      {delivery.steps.length > 0 && (
        <div>
          <h3 className="text-xs tracking-[0.08em] text-ink-faint uppercase">
            In the portal{" "}
            <span className="tracking-normal normal-case">
              ({delivery.steps_done.length} of {delivery.steps.length} done)
            </span>
          </h3>
          <ol className="mt-2">
            {delivery.steps.map((step, index) => {
              const done = delivery.steps_done.includes(index);
              return (
                <li key={step} className="border-b border-rule">
                  <label className="flex cursor-pointer gap-3 py-2.5 text-sm">
                    <input
                      type="checkbox"
                      checked={done}
                      disabled={busy}
                      onChange={() => toggleStep(index)}
                      className="peer sr-only"
                    />
                    <span
                      aria-hidden
                      className={cn(
                        "mt-0.5 flex size-4 shrink-0 items-center justify-center border peer-focus-visible:outline-2 peer-focus-visible:outline-ink",
                        done ? "border-pass bg-pass text-paper" : "border-rule-strong",
                      )}
                    >
                      {done && <Check className="size-3" />}
                    </span>
                    <span className={cn(done ? "text-ink-faint line-through" : "text-ink")}>
                      {index + 1}. {step}
                    </span>
                  </label>
                </li>
              );
            })}
          </ol>
        </div>
      )}
    </div>
  );
}
