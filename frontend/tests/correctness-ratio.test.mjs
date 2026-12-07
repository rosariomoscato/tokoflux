import { test } from "node:test";
import assert from "node:assert/strict";
import { correctnessScore } from "../src/correctness.ts";

// Reproduction for #52: a run that passes 3/4 tests and one that passes 0/4
// are both `correct: false`, and `correctnessScore` returns a flat 50 for any
// failure. The head-to-head winner therefore ties them on the correctness axis
// even though 3/4 is a meaningfully better result than 0/4, contradicting the
// "3/4" vs "0/4" badge the user sees.

test("correctnessScore ranks a partial pass above a complete failure", () => {
  const partial = correctnessScore({ correct: false, passed: 3, tests: 4 });
  const none = correctnessScore({ correct: false, passed: 0, tests: 4 });
  assert.ok(partial > none, `expected 3/4 (${partial}) to outrank 0/4 (${none})`);
});

test("correctnessScore keeps a full pass above a partial pass", () => {
  const pass = correctnessScore({ correct: true, passed: 4, tests: 4 });
  const partial = correctnessScore({ correct: false, passed: 3, tests: 4 });
  assert.ok(pass > partial, `expected pass (${pass}) to outrank 3/4 (${partial})`);
});
