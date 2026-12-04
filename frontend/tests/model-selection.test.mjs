import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";
import { resolveSelection } from "../src/selection.ts";

// Regression test for issue #19: model-selection defaults must not hardcode the
// developer's local models. The defaulting lives in the pure `resolveSelection`
// helper (src/selection.ts), shared by the UI and this test, so the behaviour is
// asserted directly here rather than regex-extracting and re-evaluating source
// lines from main.tsx (#37).

test("fresh load defaults to the first available model and no second", () => {
  assert.deepEqual(
    resolveSelection(["other-model", "qwen3.8:27b"], "", null),
    { modelA: "other-model", modelB: "", others: ["qwen3.8:27b"] },
    "a model named like the dev's local one must not be preferred over available[0]",
  );
  assert.deepEqual(
    resolveSelection(["some-model", "inkling-2-mini:latest"], "", null),
    { modelA: "some-model", modelB: "", others: ["inkling-2-mini:latest"] },
    "modelB must not be auto-selected on a fresh load",
  );
  assert.deepEqual(
    resolveSelection(["alpha", "beta"], "", null),
    { modelA: "alpha", modelB: "", others: ["beta"] },
  );
});

test("an existing user selection is preserved", () => {
  assert.deepEqual(
    resolveSelection(["alpha", "beta"], "alpha", "beta"),
    { modelA: "alpha", modelB: "beta", others: ["beta"] },
  );
});

test("an empty model list yields empty defaults", () => {
  assert.deepEqual(
    resolveSelection([], "", null),
    { modelA: "", modelB: "", others: [] },
  );
});

// Lightweight presence checks: the UI must route selection through the helper
// (and must not hardcode the developer's local models) without depending on
// exact source text or a brittle call-site count.
const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

test("main.tsx decides the model selection through resolveSelection", () => {
  assert.ok(src.includes("resolveSelection"), "main.tsx must import the selection helper");
  assert.ok(src.includes("resolveSelection("), "main.tsx must call resolveSelection for its defaults");
});

test("hardcoded dev-local literals are removed from main.tsx", () => {
  assert.ok(!src.includes("qwen3.8:27b"), '"qwen3.8:27b" still present in main.tsx');
  assert.ok(!src.includes("inkling-2-mini:latest"), '"inkling-2-mini:latest" still present in main.tsx');
});
