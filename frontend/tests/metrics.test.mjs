import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";

// Regression test for issue #46: the history table and comparison grid must
// surface the already-persisted `gpu` (VRAM share %), `context` (context
// length), `load` (load time) and `cached` (cached prompt tokens) metrics.
// main.tsx exports no helpers, so — like model-selection.test.mjs and
// truncation.test.mjs — this asserts on the source that renders them.
const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

function between(startMarker, endMarker) {
  const i = src.indexOf(startMarker);
  if (i < 0) throw new Error("marker not found in main.tsx: " + startMarker);
  const j = src.indexOf(endMarker, i + startMarker.length);
  if (j < 0) throw new Error("end marker not found in main.tsx: " + endMarker);
  return src.slice(i, j);
}

const historyHeader = between("<thead><tr>{[", "].map(h => <th");
const comparisonRows = between("<dl>{[", "].map(([label, value, unit])");

test("history table shows load, cached, gpu and context columns", () => {
  for (const key of ["t.load", "t.cached", "t.gpu", "t.context"]) {
    assert.ok(historyHeader.includes(key), "history table header must include " + key);
  }
});

test("history table renders gpu as a percentage and context as a token count", () => {
  assert.ok(src.includes("format(r.gpu, 0)}%"), "gpu cell must render a percentage (…%)");
  assert.ok(src.includes("format(r.context, 0)"), "context cell must render an integer token count");
});

test("comparison grid shows gpu and context rows", () => {
  assert.ok(comparisonRows.includes("t.gpu"), "comparison grid must show the gpu row");
  assert.ok(comparisonRows.includes("t.context"), "comparison grid must show the context row");
});

test("summarize aggregates gpu and context as medians", () => {
  assert.ok(src.includes("gpu: median(group.map(run => run.gpu))"), "summarize must median-aggregate gpu");
  assert.ok(src.includes("context: median(group.map(run => run.context))"), "summarize must median-aggregate context");
});

test("gpu and context are part of the summary metric keys", () => {
  const line = src.match(/type MetricKey = [^;]+;/);
  assert.ok(line, "MetricKey type must be present");
  assert.ok(line[0].includes('"gpu"') && line[0].includes('"context"'), "MetricKey must include gpu and context");
});

test("the Italian load label is disambiguated from the mode header", () => {
  // `mode` is "Caricamento" (loading mode); the load-time metric must not reuse
  // the same word or the history table shows two identical headers.
  assert.ok(src.includes('load: "Tempo di caricamento"'), "Italian load label must read 'Tempo di caricamento'");
});
