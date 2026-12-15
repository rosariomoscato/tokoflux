import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";
import { latestSessionGroup } from "../src/grouping.ts";

// Behavioural tests for the "latest run" grouping helper (#86). This is the one
// place the hero metric, the model dropdown, the trend chart and the A/B
// comparison all source their data from, so a wrong-session grouping is silent
// and high-impact. Extracting it into a pure helper (mirroring selection.ts /
// stats.ts) lets a regression fail a test instead.

const run = (overrides = {}) => ({
  id: 1,
  session: null,
  position: null,
  model: "alpha",
  ...overrides,
});

test("groups only the newest session's runs and ignores null-session rows", () => {
  const group = latestSessionGroup([
    run({ id: 10, session: "s2", position: 0, model: "beta" }),
    run({ id: 9, session: "s2", position: 1, model: "gamma" }),
    run({ id: 8, session: "s1", position: 0, model: "alpha" }),
    run({ id: 7, session: null, position: null, model: "legacy" }),
  ]);
  assert.deepEqual(group.runs.map((r) => r.id), [10, 9]);
  assert.deepEqual(group.models, ["beta", "gamma"]);
});

test("a null-session run is never grouped into the latest session", () => {
  const group = latestSessionGroup([
    run({ id: 3, session: null, position: null, model: "legacy" }),
    run({ id: 2, session: "s1", position: 0, model: "alpha" }),
    run({ id: 1, session: "s1", position: 1, model: "beta" }),
  ]);
  assert.deepEqual(group.runs.map((r) => r.id), [2, 1]);
  assert.deepEqual(group.models, ["alpha", "beta"]);
});

test("orders the group by position ascending and breaks ties by id descending", () => {
  const group = latestSessionGroup([
    run({ id: 1, session: "s", position: 2, model: "a" }),
    run({ id: 2, session: "s", position: 2, model: "b" }),
    run({ id: 3, session: "s", position: 0, model: "c" }),
    run({ id: 4, session: "s", position: 1, model: "d" }),
  ]);
  assert.deepEqual(group.runs.map((r) => r.id), [3, 4, 2, 1]);
});

test("a null position sorts as 0 and ties with an explicit 0 by id desc", () => {
  const group = latestSessionGroup([
    run({ id: 5, session: "s", position: null, model: "a" }),
    run({ id: 6, session: "s", position: 0, model: "b" }),
    run({ id: 4, session: "s", position: 1, model: "c" }),
  ]);
  assert.deepEqual(group.runs.map((r) => r.id), [6, 5, 4]);
});

test("empty input yields an empty group", () => {
  assert.deepEqual(latestSessionGroup([]), { runs: [], models: [] });
});

test("no session falls back to the single newest run", () => {
  const only = run({ id: 7, session: null, position: null, model: "alpha" });
  assert.deepEqual(latestSessionGroup([only]), { runs: [only], models: ["alpha"] });

  const a = run({ id: 9, session: null, position: null, model: "alpha" });
  const b = run({ id: 8, session: null, position: null, model: "beta" });
  assert.deepEqual(latestSessionGroup([a, b]), { runs: [a], models: ["alpha"] });
});

test("models are the ordered unique set derived from the sorted group", () => {
  const group = latestSessionGroup([
    run({ id: 3, session: "s", position: 1, model: "alpha" }),
    run({ id: 2, session: "s", position: 0, model: "beta" }),
    run({ id: 1, session: "s", position: 2, model: "alpha" }),
  ]);
  assert.deepEqual(group.runs.map((r) => r.id), [2, 3, 1]);
  assert.deepEqual(group.models, ["beta", "alpha"]);
});

test("preserves the full run objects by reference (non-grouping fields survive)", () => {
  const fullA = run({ id: 3, session: "s", position: 1, model: "alpha", decode: 42.5, quality: { correct: true } });
  const fullB = run({ id: 2, session: "s", position: 0, model: "beta", decode: 12.5, quality: { correct: false } });
  const group = latestSessionGroup([fullB, fullA]);
  assert.equal(group.runs[0], fullB, "the newest run object must be returned unchanged");
  assert.equal(group.runs[1], fullA);
  assert.equal(group.runs[1].decode, 42.5);
  assert.deepEqual(group.runs[1].quality, { correct: true });
});

// Lightweight presence check: the UI must derive the latest session through the
// extracted helper rather than re-inlining the firstSession/filter/sort logic,
// so this keeps guarding that main.tsx stays wired into the pure module without
// depending on exact source text or a brittle call-site count.
const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

test("main.tsx derives the latest session through latestSessionGroup", () => {
  assert.ok(src.includes('from "./grouping"'), "main.tsx must import the grouping module");
  assert.ok(src.includes("latestSessionGroup("), "main.tsx must call latestSessionGroup");
  assert.ok(!src.includes("firstSession"), "the inline firstSession derivation must be removed");
  assert.ok(!src.includes(".filter(run => run.session ==="), "the inline session filter must be removed");
});
