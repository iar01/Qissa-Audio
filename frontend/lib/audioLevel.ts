"use client";

import { useEffect, useState } from "react";

/** dBFS of a linear amplitude, floored so silence reads as a number. */
export function toDb(amplitude: number): number {
  return amplitude > 0 ? Math.max(-90, 20 * Math.log10(amplitude)) : -90;
}

/** ACX: peaks must stay below -3 dB. */
export const PEAK_LIMIT_DB = -3;
/** ACX: the noise floor (room tone) must be -60 dB or quieter. */
export const NOISE_FLOOR_LIMIT_DB = -60;

function analyse(stream: MediaStream): { context: AudioContext; analyser: AnalyserNode } {
  const context = new AudioContext();
  const analyser = context.createAnalyser();
  analyser.fftSize = 2048;
  context.createMediaStreamSource(stream).connect(analyser);
  return { context, analyser };
}

function measure(analyser: AnalyserNode, buffer: Float32Array<ArrayBuffer>): { peak: number; rms: number } {
  analyser.getFloatTimeDomainData(buffer);
  let peak = 0;
  let sum = 0;
  for (const sample of buffer) {
    const value = Math.abs(sample);
    if (value > peak) peak = value;
    sum += sample * sample;
  }
  return { peak, rms: Math.sqrt(sum / buffer.length) };
}

export interface Level {
  /** Loudest sample in the last moment, in dBFS. */
  peakDb: number;
  /** Average level in the last moment, in dBFS. */
  rmsDb: number;
  /** True for two seconds after a peak above PEAK_LIMIT_DB. */
  clipped: boolean;
}

const SILENT: Level = { peakDb: -90, rmsDb: -90, clipped: false };

/** The microphone's level, updated about 20 times a second while `stream` is set. */
export function useAudioLevel(stream: MediaStream | null): Level {
  const [level, setLevel] = useState<Level>(SILENT);
  const [seenStream, setSeenStream] = useState(stream);
  if (stream !== seenStream) {
    setSeenStream(stream);
    setLevel(SILENT);
  }

  useEffect(() => {
    if (!stream) return;
    const { context, analyser } = analyse(stream);
    const buffer = new Float32Array(analyser.fftSize);
    let clippedUntil = 0;
    let frame = 0;
    let last = 0;
    const tick = (now: number) => {
      frame = requestAnimationFrame(tick);
      if (now - last < 50) return;
      last = now;
      const { peak, rms } = measure(analyser, buffer);
      const peakDb = toDb(peak);
      if (peakDb > PEAK_LIMIT_DB) clippedUntil = now + 2_000;
      setLevel({ peakDb, rmsDb: toDb(rms), clipped: now < clippedUntil });
    };
    frame = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(frame);
      void context.close();
    };
  }, [stream]);

  return level;
}

/**
 * Listens to the room for `ms` and returns its noise floor in dBFS: the average level of the
 * quieter half of the moments heard, so a cough or a car does not spoil the reading.
 */
export async function measureNoiseFloor(stream: MediaStream, ms = 5_000): Promise<number> {
  const { context, analyser } = analyse(stream);
  const buffer = new Float32Array(analyser.fftSize);
  const readings: number[] = [];
  try {
    const end = performance.now() + ms;
    while (performance.now() < end) {
      await new Promise((resolve) => setTimeout(resolve, 50));
      readings.push(measure(analyser, buffer).rms);
    }
  } finally {
    void context.close();
  }
  readings.sort((a, b) => a - b);
  const quiet = readings.slice(0, Math.max(1, Math.floor(readings.length / 2)));
  const mean = Math.sqrt(quiet.reduce((sum, value) => sum + value * value, 0) / quiet.length);
  return toDb(mean);
}
