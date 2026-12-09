import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";

// Presence check for #64 (cancel a running benchmark): while a benchmark runs the
// UI must offer a cancel control wired to the dedicated endpoint, and once the job
// reports "cancelled" it must render cancelled feedback. The cancel logic is inline
// React state/fetch (not a pure helper), so the wiring is asserted against stable
// markers in main.tsx rather than extracted functions.

const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

test("the benchmark cancel endpoint is wired into the UI", () => {
  assert.ok(src.includes('"/api/benchmarks/cancel"'), "main.tsx must call the cancel endpoint");
});

test("a running job offers a cancel action", () => {
  assert.ok(src.includes("t.cancelRun"), "main.tsx must label the cancel control");
});

test("a cancelled job renders cancelled feedback", () => {
  assert.ok(src.includes('bench.job.status === "cancelled"'), "main.tsx must show cancelled feedback");
  assert.ok(src.includes('"cancelled"'), "the Bench job status union must include 'cancelled'");
});
