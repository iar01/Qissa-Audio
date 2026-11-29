import { describe, expect, it } from "vitest";
import { historyLine } from "../deliveries";
import type { DeliveryHistoryEntry } from "../types";

const entry = (fields: Partial<DeliveryHistoryEntry>): DeliveryHistoryEntry => ({
  at: "2026-11-29T10:00:00Z",
  event: "status",
  status: null,
  note: null,
  issues: null,
  ...fields,
});

describe("historyLine", () => {
  it("says whether a package passed its checks", () => {
    expect(historyLine(entry({ event: "package", issues: 0 }))).toBe("Package downloaded, all checks passed");
    expect(historyLine(entry({ event: "package", issues: 1 }))).toBe("Package downloaded with 1 failing check");
    expect(historyLine(entry({ event: "package", issues: 3 }))).toBe("Package downloaded with 3 failing checks");
  });

  it("names the status, or says it was cleared", () => {
    expect(historyLine(entry({ status: "needs_resend" }))).toBe("Marked needs resend");
    expect(historyLine(entry({ status: null }))).toBe("Status cleared");
  });
});
