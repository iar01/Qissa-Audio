import { describe, expect, it } from "vitest";
import { isbnProblem, keepDashes, withDashes } from "../isbn";

describe("withDashes", () => {
  it("adds dashes as the number grows, never at the end", () => {
    expect(withDashes("978")).toBe("978");
    expect(withDashes("9780")).toBe("978-0");
    expect(withDashes("9780306406157")).toBe("978-0-3064-0615-7");
    expect(withDashes("0306406152")).toBe("0-3064-0615-2");
  });
});

describe("keepDashes", () => {
  it("keeps the dashes a pasted number came with", () => {
    expect(keepDashes(" 978-0-306-40615-7 ")).toBe("978-0-306-40615-7");
    expect(keepDashes("0-8044-2957-x")).toBe("0-8044-2957-X");
  });
});

describe("isbnProblem", () => {
  it("accepts a valid ISBN and an empty field", () => {
    expect(isbnProblem("978-0-306-40615-7")).toBeNull();
    expect(isbnProblem("0-8044-2957-X")).toBeNull();
    expect(isbnProblem("")).toBeNull();
  });

  it("says what is wrong", () => {
    expect(isbnProblem("978030640615")).toMatch(/has 12/);
    expect(isbnProblem("9780306406158")).toMatch(/mistyped/);
    expect(isbnProblem("1230306406157")).toMatch(/978 or 979/);
  });
});
