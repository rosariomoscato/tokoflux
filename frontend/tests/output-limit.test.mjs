import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";

// Regression test for issue #27: a run that hit the 2048-token output cap
// (Ollama done_reason "length") is indistinguishable from a genuinely poor
// model everywhere except the two-model comparison panel. The `stop` field is
// already persisted and summarised, but only the comparison panel renders it
// (`summary.stop === "length"`). This test reads the real UI source and asserts
// that the hero "Latest run" view and the history table also surface the limit.
const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

test("precondition: the stop reason is persisted and summarised", () => {
  assert.ok(
    src.includes('stop: group.some(run => run.stop === "length")'),
    "summarize() must fold a length stop into the summary's `stop` field",
  );
});

test("the hero 'Latest run' view surfaces the output limit", () => {
  assert.ok(
    src.includes('selectedSummary.stop === "length"'),
    "the hero view must render a limit indicator when the selected summary hit the output cap",
  );
});

test("the history table marks truncated rows", () => {
  assert.ok(
    src.includes('r.stop === "length"'),
    "each history row must mark a run whose stop reason is 'length'",
  );
});
