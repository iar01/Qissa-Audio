"use client";

import { TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { LoadError, Loading } from "@/components/LoadState";
import { ShowMore } from "@/components/ShowMore";
import { PAGE_SIZE, deliveriesKey, fetchDeliveries } from "@/lib/api";
import { cn } from "@/lib/cn";
import { DELIVERY_LABEL, DELIVERY_STATUSES, DELIVERY_TONE } from "@/lib/deliveries";
import { formatDateTime } from "@/lib/format";
import type { DeliveryRow } from "@/lib/types";
import { useFetch } from "@/lib/useFetch";
import { useLiveRefresh } from "@/lib/useLive";

const FILTERS: { value: string; label: string }[] = [
  { value: "", label: "All" },
  { value: "none", label: "Not sent" },
  ...DELIVERY_STATUSES.map((s) => ({ value: s, label: DELIVERY_LABEL[s] })),
];

const GRID = "grid grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1.2fr)_minmax(0,1fr)] gap-x-4";

export function DeliveriesList() {
  const [filter, setFilterState] = useState("");
  const [limit, setLimit] = useState(PAGE_SIZE);
  const setFilter = (next: string) => {
    setFilterState(next);
    setLimit(PAGE_SIZE);
  };
  const {
    data: page,
    error,
    loading,
    reload,
    refresh,
  } = useFetch(deliveriesKey(filter, limit), fetchDeliveries, { keepPrevious: true });
  const data = page?.items;
  useLiveRefresh(refresh, (message) => message.type === "resync" || message.type === "delivery.changed");

  return (
    <div>
      <div role="group" aria-label="Status" className="flex flex-wrap gap-2 py-4">
        {FILTERS.map((f) => (
          <button
            key={f.value}
            type="button"
            aria-pressed={filter === f.value}
            onClick={() => setFilter(f.value)}
            className={cn(
              "border px-3 py-1.5 text-sm transition-colors",
              filter === f.value ? "border-ink bg-ink text-paper" : "border-rule-strong text-ink-muted hover:text-ink",
            )}
          >
            {f.label}
          </button>
        ))}
      </div>

      {loading && !data && <Loading label="Loading deliveries" />}
      {error && !data && <LoadError message={error} onRetry={reload} />}

      {data && data.length === 0 && (
        <p className="border-t border-rule py-10 text-sm text-ink-muted">
          {filter
            ? "Nothing with this status."
            : "Nothing yet. Open a book and download its package, or mark it sent, to see it here."}
        </p>
      )}

      {data && data.length > 0 && (
        <div className={cn(loading && "opacity-60")}>
          <div
            className={cn(GRID, "border-y border-rule py-2 text-xs tracking-[0.08em] text-ink-faint uppercase")}
            aria-hidden
          >
            <span>Book</span>
            <span>Retailer</span>
            <span>Status</span>
            <span>Last change</span>
          </div>
          <ul>
            {data.map((row) => (
              <DeliveryRowItem key={`${row.book_id}-${row.retailer}`} row={row} />
            ))}
          </ul>
          <ShowMore
            shown={data.length}
            total={page?.total ?? 0}
            busy={data.length < Math.min(limit, page?.total ?? 0)}
            onMore={() => setLimit(limit + PAGE_SIZE)}
            noun="rows"
          />
        </div>
      )}
    </div>
  );
}

function DeliveryRowItem({ row }: { row: DeliveryRow }) {
  const status = row.status;
  return (
    <li className={cn(GRID, "border-b border-rule py-3 text-sm")}>
      <span className="min-w-0">
        <Link
          href={`/books/${encodeURIComponent(row.book_id)}`}
          className="text-ink underline decoration-rule-strong underline-offset-4 hover:decoration-ink"
        >
          {row.book_title ?? row.book_id}
        </Link>
        {row.author && <span className="block truncate text-ink-muted">{row.author}</span>}
      </span>
      <span className="text-ink">{row.retailer_name}</span>
      <span className="min-w-0">
        <span className={cn(status ? DELIVERY_TONE[status] : "text-ink-muted")}>
          {status ? DELIVERY_LABEL[status] : "Package downloaded"}
        </span>
        {status === "rejected" && row.note && <span className="block text-ink-muted">{row.note}</span>}
        {!status && row.package_issues != null && row.package_issues > 0 && (
          <span className="block text-fail">
            {row.package_issues} failing {row.package_issues === 1 ? "check" : "checks"}
          </span>
        )}
        {status && row.changed_since_sent && (
          <span className="mt-0.5 flex items-center gap-1.5 text-warn">
            <TriangleAlert aria-hidden className="size-3.5" />
            Changed since sent
          </span>
        )}
        {row.steps.length > 0 && (
          <span className="block text-ink-faint">
            {row.steps_done.length} of {row.steps.length} portal steps
          </span>
        )}
      </span>
      <span className="text-ink-faint tabular-nums">{formatDateTime(row.updated_at)}</span>
    </li>
  );
}
