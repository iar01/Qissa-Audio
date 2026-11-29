"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import { fetchUpload, uploadChapter } from "./api";
import { useLiveMessages, useLiveStatus } from "./useLive";
import { UploadQueue, type QueueItem } from "./uploadQueue";

const EMPTY: QueueItem[] = [];
const getServerSnapshot = () => EMPTY;
const FETCH_AT_ONCE = 6;

/** Fetches the current state of these uploads and puts any finished ones into the queue. */
async function sync(queue: UploadQueue, ids: string[]): Promise<void> {
  for (let start = 0; start < ids.length; start += FETCH_AT_ONCE) {
    const batch = ids.slice(start, start + FETCH_AT_ONCE);
    const results = await Promise.allSettled(batch.map((id) => fetchUpload(id)));
    for (const result of results) {
      if (result.status === "fulfilled" && result.value.status !== "processing") queue.applyResult(result.value);
    }
  }
}

/**
 * The page's upload queue. After a file uploads, the server keeps checking it
 * in the background (status "processing"). The final result arrives as a live
 * event; if the stream is down, the hook polls instead, so a result is never
 * lost, only slower.
 */
export function useUploadQueue() {
  const [queue] = useState(() => new UploadQueue(uploadChapter));
  const [heard] = useState(() => new Set<string>());
  const items = useSyncExternalStore(queue.subscribe, queue.getSnapshot, getServerSnapshot);
  const status = useLiveStatus();

  useLiveMessages((message) => {
    if (message.type === "resync") {
      void sync(queue, queue.checkingIds());
    } else if (message.type === "upload.processed") {
      if (queue.checkingIds().includes(message.upload_id)) void sync(queue, [message.upload_id]);
      // The worker can finish before the upload request has even returned. Remember the id
      // so the result is fetched as soon as the queue knows about it.
      else {
        heard.add(message.upload_id);
        // Events for other tabs' uploads land here too; keep only the most recent ones.
        if (heard.size > 500) heard.delete(heard.values().next().value as string);
      }
    }
  });

  useEffect(
    () =>
      queue.subscribe(() => {
        const early = queue.checkingIds().filter((id) => heard.delete(id));
        if (early.length) void sync(queue, early);
      }),
    [queue, heard],
  );

  // Safety net: poll often while the stream is down, rarely while it is live.
  useEffect(() => {
    const interval = setInterval(
      () => {
        const ids = queue.checkingIds();
        if (ids.length) void sync(queue, ids);
      },
      status === "live" ? 20_000 : 4_000,
    );
    return () => clearInterval(interval);
  }, [queue, status]);

  // Stop in-flight uploads if the page is left.
  useEffect(() => () => queue.cancelAll(), [queue]);

  return { queue, items };
}
