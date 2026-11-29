import { describe, expect, it } from "vitest";
import { formatBytes, formatChapter, formatDuration, formatSampleRate, naturalCompare } from "../format";

describe("formatDuration", () => {
  it("uses m:ss under an hour and h:mm:ss above", () => {
    expect(formatDuration(0)).toBe("0:00");
    expect(formatDuration(75)).toBe("1:15");
    expect(formatDuration(3725)).toBe("1:02:05");
  });

  it("rounds to the nearest second", () => {
    expect(formatDuration(59.6)).toBe("1:00");
  });
});

describe("formatBytes", () => {
  it("picks a readable unit", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(300 * 1024 * 1024)).toBe("300 MB");
  });
});

describe("formatSampleRate", () => {
  it("shows kHz without needless decimals", () => {
    expect(formatSampleRate(44100)).toBe("44.1 kHz");
    expect(formatSampleRate(22050)).toBe("22.05 kHz");
    expect(formatSampleRate(48000)).toBe("48 kHz");
  });
});

describe("formatChapter", () => {
  it("pads to two digits and leaves a missing number empty", () => {
    expect(formatChapter(3)).toBe("03");
    expect(formatChapter(12)).toBe("12");
    expect(formatChapter(null)).toBe("");
  });
});

describe("naturalCompare", () => {
  it("sorts chapter 2 before chapter 10", () => {
    expect(["ch10.mp3", "ch2.mp3", "ch1.mp3"].sort(naturalCompare)).toEqual(["ch1.mp3", "ch2.mp3", "ch10.mp3"]);
  });
});
