import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";

// Regression test for issue #19: model-selection defaults must not hardcode the
// developer's local models. It reads the real selection logic out of src/main.tsx
// and evaluates it against controlled model lists.
const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

function extractLine(marker) {
  const match = src.match(new RegExp("^\\s*" + marker + ".*$", "m"));
  if (!match) throw new Error("marker not found in main.tsx: " + marker);
  return match[0].trim();
}

const modelALine = extractLine("const modelA =");
const othersLine = extractLine("const others =");
const modelBLine = extractLine("const modelB =");

function compute({ available, first, second }) {
  const fn = new Function("available", "first", "second", [
    modelALine,
    othersLine,
    modelBLine,
    "return { modelA, modelB };",
  ].join("\n"));
  return fn(available, first, second);
}

test("hardcoded dev-local literals are removed from main.tsx", () => {
  assert.ok(!src.includes("qwen3.8:27b"), '"qwen3.8:27b" still present in main.tsx');
  assert.ok(!src.includes("inkling-2-mini:latest"), '"inkling-2-mini:latest" still present in main.tsx');
});

test("fresh load defaults to the first available model and no second", () => {
  assert.deepEqual(
    compute({ available: ["other-model", "qwen3.8:27b"], first: "", second: null }),
    { modelA: "other-model", modelB: "" },
    "a model named like the dev's local one must not be preferred over available[0]",
  );
  assert.deepEqual(
    compute({ available: ["some-model", "inkling-2-mini:latest"], first: "", second: null }),
    { modelA: "some-model", modelB: "" },
    "modelB must not be auto-selected on a fresh load",
  );
  assert.deepEqual(
    compute({ available: ["alpha", "beta"], first: "", second: null }),
    { modelA: "alpha", modelB: "" },
  );
});

test("an existing user selection is preserved", () => {
  assert.deepEqual(
    compute({ available: ["alpha", "beta"], first: "alpha", second: "beta" }),
    { modelA: "alpha", modelB: "beta" },
  );
});

test("an empty model list yields empty defaults", () => {
  assert.deepEqual(
    compute({ available: [], first: "", second: null }),
    { modelA: "", modelB: "" },
  );
});
