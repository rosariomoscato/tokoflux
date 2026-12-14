import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";
import { median, extent, summarize, computeWinner } from "../src/stats.ts";

// Behavioural tests for the statistics/summary/winner helpers (#42). These are
// the core of the "trustworthy measurements" goal (repeated runs → median +
// min–max spread) and the winner badge, extracted from main.tsx into a pure
// module so a regression in the headline number or the winning model fails a
// test instead of silently misreporting.

const run = (overrides = {}) => ({
  model: "alpha",
  date: "2026-01-01T00:00:00",
  stop: null,
  decode: 10,
  prompt: 100,
  first: 0.5,
  total: 5,
  load: 2,
  cached: 123,
  gpu: null,
  context: null,
  quality: { correct: null, passed: null, total: null, quality_error: null },
  ...overrides,
});

const summary = (model, overrides = {}) => ({
  model,
  count: 1,
  date: "2026-01-01T00:00:00",
  stop: null,
  correct: null,
  passed: null,
  tests: null,
  quality_error: null,
  decode: null,
  prompt: null,
  first: null,
  total: null,
  load: null,
  cached: null,
  ...overrides,
});

test("median returns the middle value for an odd count", () => {
  assert.equal(median([3, 1, 2]), 2);
});

test("median averages the two middle values for an even count", () => {
  assert.equal(median([1, 2, 3, 4]), 2.5);
});

test("median ignores null, undefined and non-finite values", () => {
  assert.equal(median([null, undefined, NaN, Infinity, 2, 4]), 3);
});

test("median returns null when there is no finite value", () => {
  assert.equal(median([]), null);
  assert.equal(median([null, undefined]), null);
});

test("extent returns the min and max of the finite values", () => {
  assert.deepEqual(extent([3, 1, 2]), [1, 3]);
});

test("extent ignores null and non-finite values", () => {
  assert.deepEqual(extent([null, NaN, 2, 9]), [2, 9]);
});

test("extent returns null when there is no finite value", () => {
  assert.equal(extent([]), null);
  assert.equal(extent([null]), null);
});

test("summarize collapses repeats to medians and the last run's quality", () => {
  const result = summarize([
    run({ model: "alpha", date: "2026-01-01T00:00:00", decode: 10, prompt: 100, first: 0.5, total: 5, load: 2, cached: 123 }),
    run({ model: "alpha", date: "2026-01-01T00:01:00", decode: 20, prompt: 200, first: 0.7, total: 7, load: 3, cached: 456, quality: { correct: true, passed: 4, total: 4, quality_error: null } }),
  ]);
  assert.equal(result.model, "alpha");
  assert.equal(result.count, 2);
  assert.equal(result.date, "2026-01-01T00:01:00");
  assert.equal(result.stop, null);
  assert.equal(result.correct, true);
  assert.equal(result.passed, 4);
  assert.equal(result.tests, 4);
  assert.equal(result.quality_error, null);
  assert.equal(result.decode, 15);
  assert.equal(result.prompt, 150);
  assert.equal(result.first, 0.6);
  assert.equal(result.total, 6);
  assert.equal(result.load, 2.5);
  assert.equal(result.cached, 289.5);
});

test("summarize median-aggregates gpu share and context length", () => {
  const result = summarize([
    run({ gpu: 20, context: 2048 }),
    run({ gpu: 60, context: 8192 }),
    run({ gpu: 40, context: 4096 }),
  ]);
  assert.equal(result.gpu, 40);
  assert.equal(result.context, 4096);
});

test("summarize flags an output-limit stop when any repeat was truncated", () => {
  assert.equal(summarize([run(), run({ stop: "length" })]).stop, "length");
  assert.equal(summarize([run(), run({ stop: "stop" })]).stop, null);
});

test("summarize returns neutral values for an empty group", () => {
  assert.deepEqual(summarize([]), {
    model: "", count: 0, date: "", stop: null,
    correct: null, passed: null, tests: null, quality_error: null, confined: undefined,
    decode: null, prompt: null, first: null, total: null, load: null, cached: null, gpu: null, context: null,
  });
});

test("computeWinner picks the model that wins strictly more metrics", () => {
  const summaries = new Map([
    ["A", summary("A", { decode: 100, first: 1.0 })],
    ["B", summary("B", { decode: 50, first: 2.0 })],
  ]);
  const metrics = [
    { key: "decode", lowerIsBetter: false },
    { key: "first", lowerIsBetter: true },
  ];
  assert.deepEqual(computeWinner(["A", "B"], summaries, metrics), {
    winner: "A", winCount: 2, metricCount: 2,
  });
});

test("computeWinner respects lower-is-better metrics", () => {
  const summaries = new Map([
    ["A", summary("A", { decode: 100, first: 2.0 })],
    ["B", summary("B", { decode: 50, first: 1.0 })],
  ]);
  const metrics = [
    { key: "decode", lowerIsBetter: false },
    { key: "first", lowerIsBetter: true },
  ];
  // A wins decode (higher), B wins first (lower): a 1–1 tie.
  assert.deepEqual(computeWinner(["A", "B"], summaries, metrics), {
    winner: null, winCount: 0, metricCount: 2,
  });
});

test("computeWinner returns a tie when all compared metrics are equal or missing", () => {
  const summaries = new Map([
    ["A", summary("A", { decode: 100 })],
    ["B", summary("B", { decode: 100 })],
  ]);
  const metrics = [{ key: "decode", lowerIsBetter: false }];
  assert.deepEqual(computeWinner(["A", "B"], summaries, metrics), {
    winner: null, winCount: 0, metricCount: 0,
  });
});

test("computeWinner breaks a speed tie with the correctness vote", () => {
  const summaries = new Map([
    ["A", summary("A", { decode: 100, correct: true, passed: 4, tests: 4 })],
    ["B", summary("B", { decode: 100, correct: false, passed: 1, tests: 4 })],
  ]);
  const metrics = [{ key: "decode", lowerIsBetter: false }];
  assert.deepEqual(computeWinner(["A", "B"], summaries, metrics), {
    winner: "A", winCount: 1, metricCount: 1,
  });
});

test("computeWinner does not count correctness when a signal is missing", () => {
  const summaries = new Map([
    ["A", summary("A", { decode: 100, correct: null })],
    ["B", summary("B", { decode: 100, correct: null })],
  ]);
  const metrics = [{ key: "decode", lowerIsBetter: false }];
  assert.deepEqual(computeWinner(["A", "B"], summaries, metrics), {
    winner: null, winCount: 0, metricCount: 0,
  });
});

test("computeWinner returns no winner for a single model", () => {
  const summaries = new Map([["A", summary("A", { decode: 100 })]]);
  const metrics = [{ key: "decode", lowerIsBetter: false }];
  assert.deepEqual(computeWinner(["A"], summaries, metrics), {
    winner: null, winCount: 0, metricCount: 0,
  });
});

// Lightweight presence check: the UI must route the summary, spread and winner
// decisions through the extracted helpers rather than re-inlining them, so this
// keeps guarding that main.tsx stays wired into the pure module without
// depending on exact source text or a brittle call-site count.
const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

test("main.tsx uses the extracted stats helpers", () => {
  assert.ok(src.includes('from "./stats"'), "main.tsx must import the stats module");
  assert.ok(src.includes("summarize("), "main.tsx must call summarize");
  assert.ok(src.includes("computeWinner("), "main.tsx must call computeWinner");
  assert.ok(src.includes("extent("), "main.tsx must call extent for the spread");
});
