import { describe, expect, it } from "vitest";
import { moveItem, sortByFilename, stageFiles, titleFromFilename } from "../staging";

const mp3 = (name: string, lastModified = 1) => new File([new Uint8Array(10)], name, { lastModified });

describe("titleFromFilename", () => {
  it("drops the extension and separators", () => {
    expect(titleFromFilename("chapter_03-the-river.mp3")).toBe("Chapter 03 the river");
  });
});

describe("stageFiles", () => {
  it("adds new files in natural filename order after the existing ones", () => {
    const first = stageFiles([], [mp3("intro.mp3")]);
    const staged = stageFiles(first, [mp3("ch10.mp3"), mp3("ch2.mp3")]);

    expect(staged.map((s) => s.file.name)).toEqual(["intro.mp3", "ch2.mp3", "ch10.mp3"]);
    expect(staged[1].title).toBe("Ch2");
  });

  it("ignores a file picked twice", () => {
    const staged = stageFiles([], [mp3("ch1.mp3")]);
    expect(stageFiles(staged, [mp3("ch1.mp3")])).toHaveLength(1);
  });

  it("keeps a different file that happens to share a name", () => {
    const staged = stageFiles([], [mp3("ch1.mp3", 1)]);
    expect(stageFiles(staged, [mp3("ch1.mp3", 2)])).toHaveLength(2);
  });

  it("gives every staged file its own id", () => {
    const staged = stageFiles([], [mp3("a.mp3"), mp3("b.mp3"), mp3("c.mp3")]);
    expect(new Set(staged.map((s) => s.id)).size).toBe(3);
  });
});

describe("moveItem", () => {
  it("moves an item and leaves the original array alone", () => {
    const items = ["a", "b", "c", "d"];
    expect(moveItem(items, 0, 2)).toEqual(["b", "c", "a", "d"]);
    expect(moveItem(items, 3, 0)).toEqual(["d", "a", "b", "c"]);
    expect(items).toEqual(["a", "b", "c", "d"]);
  });

  it("ignores moves out of range", () => {
    const items = ["a", "b"];
    expect(moveItem(items, 0, 5)).toBe(items);
    expect(moveItem(items, -1, 0)).toBe(items);
  });
});

describe("sortByFilename", () => {
  it("restores natural order after manual moves", () => {
    const staged = stageFiles([], [mp3("ch1.mp3"), mp3("ch2.mp3"), mp3("ch10.mp3")]);
    const shuffled = moveItem(staged, 0, 2);
    expect(sortByFilename(shuffled).map((s) => s.file.name)).toEqual(["ch1.mp3", "ch2.mp3", "ch10.mp3"]);
  });
});
