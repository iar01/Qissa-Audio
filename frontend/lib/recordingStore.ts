/**
 * A copy of every recorded chunk in the browser (IndexedDB) until the server confirms it.
 * If the network drops or the tab crashes, the chunks are still here and are sent when the
 * recording is opened again. Plain TypeScript, no React.
 *
 * IndexedDB can be missing or refuse to open (private windows in some browsers). Then every
 * call quietly does nothing and recording still works, with only the network as its store.
 */

export interface StoredChunk {
  recordingId: string;
  segment: number;
  seq: number;
  elapsedMs: number;
  blob: Blob;
}

const DB_NAME = "qissa-recordings";
const STORE = "chunks";

let opening: Promise<IDBDatabase | null> | null = null;

function database(): Promise<IDBDatabase | null> {
  if (typeof indexedDB === "undefined") return Promise.resolve(null);
  opening ??= new Promise((resolve) => {
    try {
      const request = indexedDB.open(DB_NAME, 1);
      request.onupgradeneeded = () => {
        const store = request.result.createObjectStore(STORE, { keyPath: ["recordingId", "segment", "seq"] });
        store.createIndex("byRecording", "recordingId");
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => resolve(null);
      request.onblocked = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
  return opening;
}

function run<T>(mode: IDBTransactionMode, work: (store: IDBObjectStore) => IDBRequest<T>): Promise<T | null> {
  return database().then(
    (db) =>
      new Promise<T | null>((resolve) => {
        if (!db) return resolve(null);
        try {
          const request = work(db.transaction(STORE, mode).objectStore(STORE));
          request.onsuccess = () => resolve(request.result);
          request.onerror = () => resolve(null);
        } catch {
          resolve(null);
        }
      }),
  );
}

export function keepChunk(chunk: StoredChunk): Promise<unknown> {
  return run("readwrite", (store) => store.put(chunk));
}

export function forgetChunk(recordingId: string, segment: number, seq: number): Promise<unknown> {
  return run("readwrite", (store) => store.delete([recordingId, segment, seq]));
}

/** Chunks of a recording the server has not confirmed yet, in recording order. */
export async function unsentChunks(recordingId: string): Promise<StoredChunk[]> {
  const found = await run<StoredChunk[]>("readonly", (store) => store.index("byRecording").getAll(recordingId));
  return (found ?? []).sort((a, b) => a.segment - b.segment || a.seq - b.seq);
}

export async function forgetRecording(recordingId: string): Promise<void> {
  for (const chunk of await unsentChunks(recordingId)) {
    await forgetChunk(recordingId, chunk.segment, chunk.seq);
  }
}
