export type FramePacingReport = {
  durationMs: number;
  frames: number;
  fps: number;
  p50Ms: number;
  p95Ms: number;
  maxMs: number;
  droppedFramesAt60: number;
  droppedFramesAt180: number;
};

declare global {
  interface Window {
    __memcardMeasureFramePacing?: (durationMs?: number) => Promise<FramePacingReport>;
  }
}

export function measureFramePacing(durationMs = 2000): Promise<FramePacingReport> {
  return new Promise((resolve) => {
    const deltas: number[] = [];
    let last = performance.now();
    const start = last;

    const tick = (now: number) => {
      deltas.push(now - last);
      last = now;
      if (now - start >= durationMs) {
        const sorted = [...deltas].sort((a, b) => a - b);
        const pick = (q: number) => sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * q))] ?? 0;
        const total = Math.max(1, now - start);
        resolve({
          durationMs: Math.round(total),
          frames: deltas.length,
          fps: Math.round((deltas.length / total) * 1000 * 10) / 10,
          p50Ms: Math.round(pick(0.5) * 100) / 100,
          p95Ms: Math.round(pick(0.95) * 100) / 100,
          maxMs: Math.round((sorted[sorted.length - 1] ?? 0) * 100) / 100,
          droppedFramesAt60: deltas.filter((d) => d > 20).length,
          droppedFramesAt180: deltas.filter((d) => d > 8.5).length,
        });
        return;
      }
      requestAnimationFrame(tick);
    };

    requestAnimationFrame(tick);
  });
}

export function installDevFramePacingHelper(): void {
  if (typeof window !== "undefined") {
    window.__memcardMeasureFramePacing = measureFramePacing;
  }
}
