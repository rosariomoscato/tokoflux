// Pure statistics, summary and head-to-head winner helpers, shared by the UI
// and the unit tests. Kept free of React/Recharts so they can be tested with
// Node's built-in test runner (type stripping) without any extra dependency,
// mirroring correctness.ts.

import { correctnessScore, hasCorrectness, type QualityError } from "./correctness.ts";

export type MetricKey = "decode" | "prompt" | "first" | "total" | "load" | "cached" | "gpu" | "context";

// Structural subset of the UI's `Run` that `summarize` needs. Kept decoupled
// from the full Run shape (mode/session/position/…) so the UI's Run is
// assignable and the helper stays UI-free.
export type SummarizableRun = {
  model: string;
  date: string;
  stop: string | null;
  decode: number | null;
  prompt: number | null;
  first: number | null;
  total: number | null;
  load: number | null;
  cached: number | null;
  gpu: number | null;
  context: number | null;
  quality: { correct: boolean | null; passed: number | null; total: number | null; quality_error: QualityError | null; confined?: boolean } | null;
};

export type Summary = {
  model: string;
  count: number;
  date: string;
  stop: string | null;
  correct: boolean | null;
  passed: number | null;
  tests: number | null;
  quality_error: QualityError | null;
  confined?: boolean;
} & Record<MetricKey, number | null>;

// Median of the finite numeric values; null when there are none. Repeated runs
// are summarised by their median so a single noisy sample can't skew the
// headline number.
export function median(values: (number | null | undefined)[]): number | null {
  const nums = values.filter((v): v is number => typeof v === "number" && Number.isFinite(v));
  if (!nums.length) return null;
  const sorted = [...nums].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

// Min–max spread of the finite numeric values; null when there are none.
export function extent(values: (number | null | undefined)[]): [number, number] | null {
  const nums = values.filter((v): v is number => typeof v === "number" && Number.isFinite(v));
  if (!nums.length) return null;
  return [Math.min(...nums), Math.max(...nums)];
}

// Collapses a group of repeated runs into one summary: the median of each
// metric, the run count, the first run's model, the last run's date, an
// output-limit flag when any repeat was truncated, and the last repeat's
// quality result.
export function summarize(group: SummarizableRun[]): Summary {
  const last = group[group.length - 1];
  return {
    model: group[0]?.model ?? "",
    count: group.length,
    date: last?.date ?? "",
    stop: group.some(run => run.stop === "length") ? "length" : null,
    correct: last?.quality?.correct ?? null,
    passed: last?.quality?.passed ?? null,
    tests: last?.quality?.total ?? null,
    quality_error: last?.quality?.quality_error ?? null,
    confined: last?.quality?.confined,
    decode: median(group.map(run => run.decode)),
    prompt: median(group.map(run => run.prompt)),
    first: median(group.map(run => run.first)),
    total: median(group.map(run => run.total)),
    load: median(group.map(run => run.load)),
    cached: median(group.map(run => run.cached)),
    gpu: median(group.map(run => run.gpu)),
    context: median(group.map(run => run.context)),
  };
}

export type MetricDescriptor = { key: MetricKey; lowerIsBetter: boolean };

export type Winner = { winner: string | null; winCount: number; metricCount: number };

// Head-to-head winner across the compared metrics, plus a correctness vote when
// both models have a correctness signal. A model wins only with strictly more
// wins than the other; otherwise the result is a tie (winner: null).
export function computeWinner(models: string[], summaries: Map<string, Summary>, metrics: MetricDescriptor[]): Winner {
  const wins: Record<string, number> = {};
  models.forEach(m => wins[m] = 0);
  let counted = 0;
  metrics.forEach(m => {
    const a = summaries.get(models[0])?.[m.key] ?? null;
    const b = summaries.get(models[1])?.[m.key] ?? null;
    if (typeof a !== "number" || typeof b !== "number" || a === b) return;
    counted++;
    const best = m.lowerIsBetter ? Math.min(a, b) : Math.max(a, b);
    wins[a === best ? models[0] : models[1]]++;
  });
  const aCorrect = summaries.get(models[0]);
  const bCorrect = summaries.get(models[1]);
  if (aCorrect && bCorrect && hasCorrectness(aCorrect) && hasCorrectness(bCorrect)) {
    const sa = correctnessScore(aCorrect);
    const sb = correctnessScore(bCorrect);
    if (sa !== sb) {
      counted++;
      wins[sa > sb ? models[0] : models[1]]++;
    }
  }
  const sorted = [...models].sort((x, y) => wins[y] - wins[x]);
  const winner = models.length > 1 && wins[sorted[0]] > wins[sorted[1]] ? sorted[0] : null;
  return { winner, winCount: winner ? wins[winner] : 0, metricCount: counted };
}
