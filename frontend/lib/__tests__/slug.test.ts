import { describe, expect, it } from "vitest";
import { MAX_BOOK_ID_LENGTH, slugify, slugifyWhileTyping } from "../slug";

describe("slugify", () => {
  it("turns spaces into dashes and lowercases", () => {
    expect(slugify("Hello World")).toBe("hello-world");
  });

  it("strips accents and punctuation", () => {
    expect(slugify("Café: Part II")).toBe("cafe-part-ii");
    expect(slugify("  The  Silent -- River!  ")).toBe("the-silent-river");
  });

  it("keeps the backend's pattern for any input", () => {
    for (const title of ["A", "1984", "Ünïcödé Tïtlé", "x - y - z", "Chapter 7: The End?"]) {
      expect(slugify(title)).toMatch(/^[a-z0-9]+(-[a-z0-9]+)*$/);
    }
  });

  it("returns an empty string when nothing usable is left", () => {
    expect(slugify("!!!")).toBe("");
  });

  it("stops at the length limit without a trailing dash", () => {
    const slug = slugify("word ".repeat(40));
    expect(slug.length).toBeLessThanOrEqual(MAX_BOOK_ID_LENGTH);
    expect(slug.endsWith("-")).toBe(false);
  });
});

describe("slugifyWhileTyping", () => {
  it("keeps a trailing dash so the next word can follow", () => {
    expect(slugifyWhileTyping("hello ")).toBe("hello-");
    expect(slugifyWhileTyping("hello w")).toBe("hello-w");
  });

  it("does not start an ID with a dash", () => {
    expect(slugifyWhileTyping(" ")).toBe("");
    expect(slugifyWhileTyping("-")).toBe("");
  });
});
