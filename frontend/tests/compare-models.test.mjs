import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";

// Regression test for issue #41: the Benchmark "Confronto" section must be
// built from the latest completed session's models (the data that actually
// exists), not from the current model/mode dropdown selection. It reads the
// real `compareModels` expression out of src/main.tsx and evaluates it against
// controlled inputs, mirroring how model-selection.test.mjs exercises the
// model defaults.
const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

function extractCompareModels() {
  const start = src.indexOf("const compareModels =");
  if (start === -1) throw new Error("compareModels not found in main.tsx");
  const end = src.indexOf("\n  });", start);
  if (end === -1) throw new Error("compareModels statement terminator not found in main.tsx");
  return src.slice(start, end + "\n  });".length);
}

const compareModelsExpr = extractCompareModels();

function compute({ lastModels, summaryByModel, modelA, modelB, mode, latestSession, bench, summarize }) {
  const fn = new Function(
    "lastModels", "summaryByModel", "modelA", "modelB", "mode", "latestSession", "bench", "summarize",
    compareModelsExpr + "\nreturn compareModels;",
  );
  return fn(lastModels, summaryByModel, modelA, modelB, mode, latestSession, bench, summarize);
}

const summarize = (group) => ({ count: group.length, models: group.map((run) => run.model) });

test("fresh load: no completed benchmark hides the comparison", () => {
  const result = compute({
    lastModels: [],
    summaryByModel: new Map(),
    modelA: "alpha", // dropdown defaulted to the first available model
    modelB: "",
    mode: "warm",
    latestSession: [],
    bench: { runs: [] },
    summarize,
  });
  assert.deepEqual(
    result,
    [],
    "a spurious Confronto card must not render for a model that was never benchmarked",
  );
});

test("comparison reflects the latest session's models, not the dropdowns", () => {
  const result = compute({
    lastModels: ["alpha", "beta"],
    summaryByModel: new Map([
      ["alpha", { marker: "ALPHA" }],
      ["beta", { marker: "BETA" }],
    ]),
    modelA: "gamma", // dropdowns changed after the run
    modelB: "beta",
    mode: "cold", // dropdown mode differs from the session's mode
    latestSession: [
      { model: "alpha", mode: "warm" },
      { model: "beta", mode: "warm" },
    ],
    bench: { runs: [] },
    summarize,
  });
  assert.deepEqual(
    result.map((c) => c.model),
    ["alpha", "beta"],
    "must compare the latest session's models in session order",
  );
  assert.deepEqual(
    result.map((c) => c.summary.marker),
    ["ALPHA", "BETA"],
    "must read the latest session's summaries, not dropdown-derived runs",
  );
});
