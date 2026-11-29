import { describe, expect, it, vi } from "vitest";
import type { UploadFn, UploadOptions } from "../api";
import type { UploadResult } from "../types";
import { UploadQueue, validateFile } from "../uploadQueue";
import { makeResult } from "./fixtures";

const mp3 = (name: string, bytes = 10) => new File([new Uint8Array(bytes)], name);

/** Lets pending promise callbacks run, so the queue can start the next upload. */
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

interface Call {
  file: File;
  options: UploadOptions | undefined;
  resolve: (result: UploadResult) => void;
  reject: (error: unknown) => void;
}

/** A fake upload function whose calls the test finishes by hand. */
function fakeUpload() {
  const calls: Call[] = [];
  const upload: UploadFn = (file, options) =>
    new Promise<UploadResult>((resolve, reject) => {
      calls.push({ file, options, resolve, reject });
      options?.signal?.addEventListener("abort", () => reject({ code: "aborted" }));
    });
  return { upload, calls };
}

const httpError = (status: number, message: string) => Object.assign(new Error(message), { status, code: "x" });

describe("validateFile", () => {
  it("refuses anything that is not a non-empty .mp3", () => {
    expect(validateFile(mp3("ch1.mp3"))).toBeUndefined();
    expect(validateFile(mp3("ch1.MP3"))).toBeUndefined();
    expect(validateFile(mp3("notes.wav"))).toBe("Only .mp3 files are accepted.");
    expect(validateFile(mp3("empty.mp3", 0))).toBe("The file is empty.");
  });
});

describe("UploadQueue", () => {
  it("uploads at most three files at once, in the order given", async () => {
    const { upload, calls } = fakeUpload();
    const queue = new UploadQueue(upload, 3);

    queue.add(["1", "2", "3", "4", "5"].map((n) => ({ file: mp3(`ch${n}.mp3`) })));
    expect(calls.map((c) => c.file.name)).toEqual(["ch1.mp3", "ch2.mp3", "ch3.mp3"]);

    calls[1].resolve(makeResult());
    await settle();
    expect(calls.map((c) => c.file.name)).toEqual(["ch1.mp3", "ch2.mp3", "ch3.mp3", "ch4.mp3"]);
    expect(queue.getSnapshot().map((i) => i.state)).toEqual(["uploading", "done", "uploading", "uploading", "queued"]);
  });

  it("sends the book and chapter details with each file", () => {
    const { upload, calls } = fakeUpload();
    const queue = new UploadQueue(upload);

    queue.add([{ file: mp3("a.mp3"), chapterNumber: 3, chapterTitle: "The Crossing" }], {
      bookId: "river",
      bookTitle: "The River",
    });

    expect(calls[0].options?.fields).toEqual({
      bookId: "river",
      bookTitle: "The River",
      chapterNumber: 3,
      chapterTitle: "The Crossing",
    });
  });

  it("shows an invalid file but never sends it", () => {
    const { upload, calls } = fakeUpload();
    const queue = new UploadQueue(upload);

    queue.add([{ file: mp3("cover.jpg") }]);

    expect(calls).toHaveLength(0);
    expect(queue.getSnapshot()[0]).toMatchObject({ state: "invalid", error: "Only .mp3 files are accepted." });
  });

  it("marks a file the server refused (4xx) as invalid, and a server error as failed", async () => {
    const { upload, calls } = fakeUpload();
    const queue = new UploadQueue(upload);
    queue.add([{ file: mp3("a.mp3") }, { file: mp3("b.mp3") }]);

    calls[0].reject(httpError(400, "a.mp3 is not a valid MP3 file."));
    calls[1].reject(httpError(503, "Service unavailable"));
    await settle();

    expect(queue.getSnapshot().map((i) => [i.state, i.error])).toEqual([
      ["invalid", "a.mp3 is not a valid MP3 file."],
      ["failed", "Service unavailable"],
    ]);
  });

  it("retries a failed upload", async () => {
    const { upload, calls } = fakeUpload();
    const queue = new UploadQueue(upload);
    queue.add([{ file: mp3("a.mp3") }]);
    calls[0].reject(httpError(503, "down"));
    await settle();

    queue.retry(queue.getSnapshot()[0].id);
    calls[1].resolve(makeResult());
    await settle();

    expect(calls).toHaveLength(2);
    expect(queue.getSnapshot()[0].state).toBe("done");
  });

  it("cancels both a running and a waiting upload", async () => {
    const { upload, calls } = fakeUpload();
    const queue = new UploadQueue(upload, 1);
    queue.add([{ file: mp3("a.mp3") }, { file: mp3("b.mp3") }]);
    const [running, waiting] = queue.getSnapshot();

    queue.cancel(waiting.id);
    queue.cancel(running.id);
    await settle();

    expect(calls).toHaveLength(1); // the waiting file was never sent
    expect(queue.getSnapshot().map((i) => i.state)).toEqual(["cancelled", "cancelled"]);
  });

  it("tells subscribers about every change", () => {
    const { upload } = fakeUpload();
    const queue = new UploadQueue(upload);
    const listener = vi.fn();
    const unsubscribe = queue.subscribe(listener);

    queue.add([{ file: mp3("a.mp3") }]);
    expect(listener).toHaveBeenCalled();

    unsubscribe();
    listener.mockClear();
    queue.clearFinished();
    expect(listener).not.toHaveBeenCalled();
  });
});

describe("UploadQueue background checks", () => {
  it("keeps a processing upload unsettled until its final result arrives", async () => {
    const { upload, calls } = fakeUpload();
    const queue = new UploadQueue(upload);
    queue.add([{ file: mp3("ch1.mp3") }]);

    calls[0].resolve(makeResult({ upload_id: "u1", status: "processing" }));
    await settle();
    expect(queue.checkingIds()).toEqual(["u1"]);
    expect(queue.getSnapshot()[0].finishedAt).toBeUndefined();

    queue.applyResult(makeResult({ upload_id: "u1", status: "pending_review" }));
    expect(queue.checkingIds()).toEqual([]);
    expect(queue.getSnapshot()[0].result?.status).toBe("pending_review");
    expect(queue.getSnapshot()[0].finishedAt).toBeTypeOf("number");
  });

  it("does not clear uploads that are still being checked", async () => {
    const { upload, calls } = fakeUpload();
    const queue = new UploadQueue(upload);
    queue.add([{ file: mp3("ch1.mp3") }, { file: mp3("ch2.mp3") }]);
    calls[0].resolve(makeResult({ upload_id: "u1", status: "processing" }));
    calls[1].resolve(makeResult({ upload_id: "u2" }));
    await settle();

    queue.clearFinished();

    expect(queue.getSnapshot().map((i) => i.result?.upload_id)).toEqual(["u1"]);
  });
});
