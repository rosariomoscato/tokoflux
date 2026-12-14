import { test } from "node:test";
import assert from "node:assert/strict";
import {
  correctnessOf,
  correctnessOfQuality,
  correctnessScore,
  hasCorrectness,
  isTruncated,
  isUnconfined,
} from "../src/correctness.ts";

test("correctnessOf maps a passing result to a pass badge", () => {
  assert.deepEqual(
    correctnessOf({ correct: true, passed: 4, tests: 4, quality_error: null }),
    { kind: "pass", passed: 4, total: 4, error: null },
  );
});

test("correctnessOf maps a failing result to a fail badge", () => {
  assert.deepEqual(
    correctnessOf({ correct: false, passed: 1, tests: 4, quality_error: null }),
    { kind: "fail", passed: 1, total: 4, error: null },
  );
});

test("correctnessOf maps a quality_error to an error badge", () => {
  assert.deepEqual(
    correctnessOf({ correct: null, passed: null, tests: null, quality_error: "timeout" }),
    { kind: "error", passed: null, total: null, error: "timeout" },
  );
});

test("correctnessOf returns null when there is no correctness data", () => {
  assert.equal(
    correctnessOf({ correct: null, passed: null, tests: null, quality_error: null }),
    null,
  );
});

test("correctnessOfQuality returns null for a speed-only (null quality) run", () => {
  assert.equal(correctnessOfQuality(null), null);
});

test("correctnessOfQuality maps a run's `total` onto `tests`", () => {
  assert.deepEqual(
    correctnessOfQuality({ correct: false, passed: 1, total: 4, quality_error: null }),
    { kind: "fail", passed: 1, total: 4, error: null },
  );
});

test("correctnessScore orders pass > fail > unknown", () => {
  assert.equal(correctnessScore({ correct: true }), 100);
  assert.equal(correctnessScore({ correct: false, passed: 1, tests: 4 }), 25);
  assert.equal(correctnessScore({ correct: null }), 0);
});

test("correctnessScore falls back to 50 for a failure with no pass ratio", () => {
  assert.equal(correctnessScore({ correct: false }), 50);
});

test("hasCorrectness is true only when some quality signal exists", () => {
  assert.equal(hasCorrectness({ passed: 4, tests: 4, quality_error: null }), true);
  assert.equal(hasCorrectness({ passed: null, tests: null, quality_error: "syntax" }), true);
  assert.equal(hasCorrectness({ passed: null, tests: null, quality_error: null }), false);
});

test("isTruncated is true only for an output-limit stop reason", () => {
  assert.equal(isTruncated({ stop: "length" }), true);
  assert.equal(isTruncated({ stop: "stop" }), false);
  assert.equal(isTruncated({ stop: null }), false);
  assert.equal(isTruncated({}), false);
});

test("isUnconfined is true only when confined is explicitly false", () => {
  assert.equal(isUnconfined({ confined: false }), true);
  assert.equal(isUnconfined({ confined: true }), false);
  assert.equal(isUnconfined({}), false); // old history rows: unknown, not unconfined
  assert.equal(isUnconfined(null), false); // speed-only run with no quality object
});
