import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";

// Regression test for issue #31: a run truncated by the 2048-token output cap
// (`done_reason: "length"`) is inconclusive for correctness, not a code-quality
// failure. The backend records no quality verdict for it, and the UI must show
// only the "limit reached" indicator — never a red "syntax"/"fail" badge nor a
// "speed-only" marker — next to it. This test reads the real UI source and
// asserts each truncated surface suppresses the correctness badge.
const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

test("the hero 'Latest run' view suppresses the correctness badge when truncated", () => {
  assert.ok(
    src.includes("selectedQuality && !isTruncated(selectedSummary) && <CorrectnessBadge"),
    "the hero must not render a correctness badge for a truncated run",
  );
});

test("the comparison panel suppresses the correctness badge when truncated", () => {
  assert.ok(
    src.includes('quality && !isTruncated(summary) && <div className="quality-line">'),
    "the comparison must not render a correctness badge for a truncated run",
  );
});

test("the history table suppresses the correctness and speed-only markers when truncated", () => {
  assert.ok(
    src.includes("!truncated && (quality ? <CorrectnessBadge"),
    "a truncated history row must not render a correctness badge or 'speed-only'",
  );
});
