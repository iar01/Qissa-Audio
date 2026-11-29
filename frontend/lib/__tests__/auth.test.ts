import { describe, expect, it } from "vitest";
import { safeNext } from "../auth";

describe("safeNext", () => {
  it("keeps a path on this site, with its query", () => {
    expect(safeNext("/books/night-garden")).toBe("/books/night-garden");
    expect(safeNext("/?book=night-garden")).toBe("/?book=night-garden");
  });

  it("sends anything else to the upload page", () => {
    expect(safeNext(null)).toBe("/");
    expect(safeNext("")).toBe("/");
    expect(safeNext("https://evil.example")).toBe("/");
    expect(safeNext("//evil.example")).toBe("/");
    expect(safeNext("/\\evil.example")).toBe("/");
  });

  it("never loops back to the sign-in page", () => {
    expect(safeNext("/login")).toBe("/");
    expect(safeNext("/login?next=/books")).toBe("/");
  });
});
