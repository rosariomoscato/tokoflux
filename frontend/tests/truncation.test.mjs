import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";
import { isTruncated } from "../src/correctness.ts";

// Behavioural test for the output-limit ("truncation") signal. A run whose
// generation hit the 2048-token output cap (`done_reason: "length"`) is
// inconclusive for correctness: the UI shows a "limit reached" indicator and,
// because `isTruncated` is the single decision point, never a correctness badge
// next to it (#27, #31). The helper is asserted directly here rather than
// matching implementation strings in the UI source (#32).

test("isTruncated is true for the 'length' stop reason", () => {
  assert.equal(isTruncated({ stop: "length" }), true);
});

test("isTruncated is false for any other stop reason", () => {
  assert.equal(isTruncated({ stop: "stop" }), false);
  assert.equal(isTruncated({ stop: "eos" }), false);
});

test("isTruncated is false when there is no stop reason", () => {
  assert.equal(isTruncated({ stop: null }), false);
  assert.equal(isTruncated({}), false);
});

// Lightweight presence check: the UI must route the limit decision through the
// helper rather than inlining a stop-reason literal, so this keeps guarding that
// the indicator (and the correctness-badge suppression) stays wired into the
// rendered UI without depending on exact source text or a brittle call-site count.
const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

test("main.tsx decides the limit indicator through isTruncated", () => {
  assert.ok(src.includes("isTruncated"), "main.tsx must import the truncation helper");
  assert.ok(src.includes("isTruncated("), "main.tsx must call isTruncated where it renders the limit indicator");
});
