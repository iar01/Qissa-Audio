/**
 * Records one segment of a chapter and saves it while it is read.
 *
 * MediaRecorder hands over a chunk every CHUNK_MS. Each chunk is kept in IndexedDB first
 * (lib/recordingStore.ts), then sent to the server in order, retrying with backoff while the
 * network is down. A chunk leaves the browser's copy only once the server has confirmed it,
 * so the most a crash can lose is the chunk being recorded at that moment.
 *
 * Plain TypeScript with no React; components/record/RecordStudio.tsx drives it.
 */
import { ApiError, sendRecordingChunk } from "./api";
import { forgetChunk, keepChunk, type StoredChunk } from "./recordingStore";

export const CHUNK_MS = 5_000;

/** Formats a browser can record that the server accepts, best first. */
const PREFERRED_TYPES = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"];

export function pickMimeType(): string | null {
  if (typeof MediaRecorder === "undefined") return null;
  return PREFERRED_TYPES.find((type) => MediaRecorder.isTypeSupported(type)) ?? null;
}

/** The microphone as retailers want it: no echo cancelling, noise removal or automatic gain,
 * which all change the voice from one take to the next. */
export function openMicrophone(): Promise<MediaStream> {
  return navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 },
  });
}

export type RecorderState = "recording" | "paused" | "stopped";

export interface RecorderSnapshot {
  state: RecorderState;
  /** Recorded time of the chapter, pauses excluded. */
  elapsedMs: number;
  /** Chunks recorded but not yet confirmed by the server. */
  unsent: number;
  /** Chunks the server has confirmed in this segment. */
  sent: number;
  /** Recorded time the server holds with no gap: the checkpoint. */
  savedMs: number;
  /** True once saving was stopped on purpose; the rest waits in this browser. */
  halted: boolean;
  /** How long the current pause has lasted; 0 while recording. */
  pausedMs: number;
  /** Chunks recorded in this segment so far. */
  recorded: number;
  /** True while sending fails and is being retried. */
  retrying: boolean;
  /** A problem that stops saving (the recording was closed elsewhere, for example). */
  fatal: string | null;
}

/** Sends chunks to the server one at a time, in order, until each one is confirmed. */
export class ChunkSender {
  private queue: StoredChunk[] = [];
  private running = false;
  private idleWaiters: (() => void)[] = [];
  sent = 0;
  /** Recorded time at the end of the last confirmed chunk. Chunks go in order, so nothing
   * before it is missing. */
  savedMs = 0;
  retrying = false;
  fatal: string | null = null;
  halted = false;

  constructor(
    private readonly onChange: () => void,
    private readonly send: typeof sendRecordingChunk = sendRecordingChunk,
    private readonly wait: (ms: number) => Promise<void> = (ms) => new Promise((r) => setTimeout(r, ms)),
  ) {}

  get pending(): number {
    return this.queue.length;
  }

  push(chunk: StoredChunk): void {
    if (this.halted) return;
    this.queue.push(chunk);
    this.onChange();
    void this.drain();
  }

  /** Stops sending. Unsent chunks stay in IndexedDB and go out when the recording is opened
   * again; everything already confirmed is safe on the server. */
  halt(): void {
    this.halted = true;
    this.queue = [];
    this.retrying = false;
    this.onChange();
    this.release();
  }

  private release(): void {
    const waiters = this.idleWaiters;
    this.idleWaiters = [];
    waiters.forEach((resolve) => resolve());
  }

  /** Resolves once every queued chunk is confirmed (or saving stopped for good). */
  idle(): Promise<void> {
    if (this.halted || (!this.running && this.queue.length === 0)) return Promise.resolve();
    return new Promise((resolve) => this.idleWaiters.push(resolve));
  }

  private async drain(): Promise<void> {
    if (this.running) return;
    this.running = true;
    let backoff = 1_000;
    while (this.queue.length > 0 && !this.fatal && !this.halted) {
      const chunk = this.queue[0];
      try {
        await this.send(chunk.recordingId, chunk.segment, chunk.seq, chunk.blob, chunk.elapsedMs);
        await forgetChunk(chunk.recordingId, chunk.segment, chunk.seq);
        this.queue.shift();
        this.sent += 1;
        this.savedMs = Math.max(this.savedMs, chunk.elapsedMs);
        this.retrying = false;
        backoff = 1_000;
      } catch (error) {
        if (error instanceof ApiError && (error.status === 404 || error.status === 409 || error.status === 413)) {
          this.fatal = error.message;
        } else {
          // Offline or a server hiccup: the chunk is safe in IndexedDB, so keep trying.
          this.retrying = true;
          this.onChange();
          await this.wait(backoff);
          backoff = Math.min(backoff * 2, 30_000);
        }
      }
      this.onChange();
    }
    this.running = false;
    this.release();
  }
}

export class SegmentRecorder {
  private readonly recorder: MediaRecorder;
  private readonly sender: ChunkSender;
  private seq = 0;
  private elapsedBefore = 0;
  private runningSince: number | null = null;
  private pausedSince: number | null = null;
  private stopped: Promise<void> | null = null;
  // Chunks being written to IndexedDB, not yet handed to the sender.
  private keeping = new Set<Promise<void>>();

  constructor(
    private readonly recordingId: string,
    private readonly segment: number,
    stream: MediaStream,
    mimeType: string,
    private readonly onChange: () => void,
    /** Time already recorded in earlier segments, so reported times run on across sessions. */
    private readonly offsetMs = 0,
    /** Called when the microphone goes away (unplugged, or taken by another app). */
    onMicLost?: () => void,
  ) {
    for (const track of stream.getAudioTracks()) {
      track.addEventListener("ended", () => onMicLost?.(), { once: true });
    }
    this.sender = new ChunkSender(onChange);
    this.recorder = new MediaRecorder(stream, { mimeType, audioBitsPerSecond: 128_000 });
    this.recorder.ondataavailable = (event) => {
      if (event.data.size === 0) return;
      const chunk: StoredChunk = {
        recordingId: this.recordingId,
        segment: this.segment,
        seq: this.seq++,
        elapsedMs: this.elapsedMs(),
        blob: event.data,
      };
      // Keep the browser's copy first, then send.
      const kept = keepChunk(chunk).then(() => {
        this.keeping.delete(kept);
        this.sender.push(chunk);
      });
      this.keeping.add(kept);
      this.onChange();
    };
  }

  start(): void {
    this.recorder.start(CHUNK_MS);
    this.runningSince = performance.now();
    this.onChange();
  }

  pause(): void {
    if (this.recorder.state !== "recording") return;
    this.recorder.pause();
    // Send what was recorded up to the pause now, rather than when recording resumes.
    this.recorder.requestData();
    this.elapsedBefore = this.segmentMs();
    this.runningSince = null;
    this.pausedSince = performance.now();
    this.onChange();
  }

  resume(): void {
    if (this.recorder.state !== "paused") return;
    this.recorder.resume();
    this.runningSince = performance.now();
    this.pausedSince = null;
    this.onChange();
  }

  /** Stops recording and resolves once every chunk of this segment is on the server.
   * Returns how many chunks the segment has. */
  async stop(): Promise<number> {
    this.stopped ??= new Promise<void>((resolve) => {
      this.elapsedBefore = this.segmentMs();
      this.runningSince = null;
      this.pausedSince = null;
      // The browser stops a recorder by itself when its microphone goes away.
      if (this.recorder.state === "inactive") return resolve();
      this.recorder.addEventListener("stop", () => setTimeout(resolve, 0), { once: true });
      this.recorder.stop();
    });
    await this.stopped;
    await Promise.all(this.keeping);
    this.onChange();
    await this.sender.idle();
    return this.seq;
  }

  /** Stops recording without waiting for the server: what it confirmed is kept, the rest stays
   * in this browser for the next visit. For when the connection is gone. */
  async halt(): Promise<void> {
    this.sender.halt();
    await this.stop();
  }

  /** Recorded time of the whole chapter so far: earlier segments plus this one, pauses excluded. */
  elapsedMs(): number {
    return this.offsetMs + this.segmentMs();
  }

  private segmentMs(): number {
    return this.elapsedBefore + (this.runningSince == null ? 0 : performance.now() - this.runningSince);
  }

  snapshot(): RecorderSnapshot {
    const state = this.recorder.state === "inactive" ? "stopped" : this.recorder.state;
    return {
      state,
      elapsedMs: this.elapsedMs(),
      unsent: this.sender.pending,
      sent: this.sender.sent,
      savedMs: Math.max(this.offsetMs, this.sender.savedMs),
      halted: this.sender.halted,
      pausedMs: state === "paused" && this.pausedSince != null ? performance.now() - this.pausedSince : 0,
      recorded: this.seq,
      retrying: this.sender.retrying,
      fatal: this.sender.fatal,
    };
  }
}
