// Pure helpers for the correctness/quality axis, shared by the UI and the
// unit tests. These are kept free of React/Recharts so they can be tested with
// Node's built-in test runner (type stripping) without any extra dependency.

export type QualityError = "timeout" | "syntax" | "no_tests" | "exec";

export type Correctness = {
  kind: "pass" | "fail" | "error";
  passed: number | null;
  total: number | null;
  error: QualityError | null;
};

export type QualityResult = {
  correct: boolean | null;
  passed: number | null;
  total: number | null;
  quality_error: QualityError | null;
  // True only when the check ran inside a Windows Job Object. Absent on runs
  // persisted before this field existed (or speed-only runs), where the
  // confinement outcome is unknown and no "unconfined" note is shown.
  confined?: boolean;
};

export function correctnessOf(s: {
  correct: boolean | null;
  passed: number | null;
  tests: number | null;
  quality_error: QualityError | null;
}): Correctness | null {
  if (s.correct === true) return { kind: "pass", passed: s.passed, total: s.tests, error: null };
  if (s.correct === false) return { kind: "fail", passed: s.passed, total: s.tests, error: null };
  if (s.quality_error) return { kind: "error", passed: null, total: null, error: s.quality_error };
  return null;
}

// Maps a persisted run's nested `quality` object (which uses `total`) onto the
// shape `correctnessOf` expects (which uses `tests`). Returns null for a
// speed-only (custom-prompt) run whose `quality` is null.
export function correctnessOfQuality(q: QualityResult | null): Correctness | null {
  return q
    ? correctnessOf({ correct: q.correct, passed: q.passed, tests: q.total, quality_error: q.quality_error })
    : null;
}

export function correctnessScore(s: {
  correct: boolean | null;
  passed?: number | null;
  tests?: number | null;
}): number {
  if (s.correct === true) return 100;
  if (s.correct === false) {
    // A failed run is scored by its pass ratio so a partial pass (e.g. 3/4)
    // ranks above a complete failure (0/4), matching the badge the user sees.
    if (typeof s.passed === "number" && typeof s.tests === "number" && s.tests > 0) {
      return Math.round((s.passed / s.tests) * 100);
    }
    return 50;
  }
  return 0;
}

export function hasCorrectness(s: {
  passed: number | null;
  tests: number | null;
  quality_error: QualityError | null;
}): boolean {
  return s.passed !== null || s.tests !== null || s.quality_error !== null;
}

// A run whose generation hit the output limit (`stop === "length"`) is
// inconclusive for correctness: its answer was cut off mid-generation, not
// necessarily wrong. No correctness badge is shown for it — only the
// "limit reached" indicator — and it never counts as a correctness loss.
export function isTruncated(s: { stop?: string | null }): boolean {
  return s.stop === "length";
}

// True only when the check demonstrably ran without the Job Object in force.
// A missing `confined` (old history rows, or speed-only runs) is unknown, not
// unconfined, so it yields no note.
export function isUnconfined(q: { confined?: boolean } | null): boolean {
  return q?.confined === false;
}
