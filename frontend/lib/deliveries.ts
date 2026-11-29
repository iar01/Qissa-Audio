import type { DeliveryHistoryEntry, DeliveryStatus } from "./types";

export const DELIVERY_STATUSES: DeliveryStatus[] = ["sent", "in_review", "live", "rejected", "needs_resend"];

export const DELIVERY_LABEL: Record<DeliveryStatus, string> = {
  sent: "Sent",
  in_review: "In review",
  live: "Live",
  rejected: "Rejected",
  needs_resend: "Needs resend",
};

/** Text colour for a status. Not sent yet uses the readiness colour instead. */
export const DELIVERY_TONE: Record<DeliveryStatus, string> = {
  sent: "text-ink",
  in_review: "text-ink",
  live: "text-pass",
  rejected: "text-fail",
  needs_resend: "text-warn",
};

/** One line for a history entry, such as "Package downloaded with 2 failing checks". */
export function historyLine(entry: DeliveryHistoryEntry): string {
  if (entry.event === "package") {
    const issues = entry.issues ?? 0;
    if (issues === 0) return "Package downloaded, all checks passed";
    return `Package downloaded with ${issues} failing ${issues === 1 ? "check" : "checks"}`;
  }
  return entry.status ? `Marked ${DELIVERY_LABEL[entry.status].toLowerCase()}` : "Status cleared";
}
