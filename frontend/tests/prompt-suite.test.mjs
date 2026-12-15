import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";
import { splitPrompts } from "../src/promptSuite.ts";

// Regression test for issue #85: the prompt editor becomes a suite — one prompt
// per line — and the split logic lives in a pure helper shared by the UI and
// this test (same pattern as selection.ts / config.ts).

test("splits one prompt per line and trims", () => {
  assert.deepEqual(splitPrompts("  hello \n world  ", 8), ["hello", "world"]);
});

test("drops blank lines", () => {
  assert.deepEqual(splitPrompts("a\n\n   \nb\n", 8), ["a", "b"]);
});

test("a single line is a single prompt", () => {
  assert.deepEqual(splitPrompts("only one", 8), ["only one"]);
});

test("an empty or whitespace-only editor yields no prompts", () => {
  assert.deepEqual(splitPrompts("", 8), []);
  assert.deepEqual(splitPrompts("   \n\t\n", 8), []);
});

test("caps the list at max", () => {
  assert.deepEqual(splitPrompts("1\n2\n3\n4\n5", 3), ["1", "2", "3"]);
});

const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

test("main.tsx splits the editor through splitPrompts", () => {
  assert.ok(src.includes("splitPrompts"), "main.tsx must import the suite helper");
  assert.ok(src.includes("splitPrompts("), "main.tsx must call splitPrompts when starting");
});
