import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";
import { FALLBACK_CONFIG, repeatOptions } from "../src/config.ts";

// Regression test for issue #71: the context and repeats selectors must be built
// from the server's /api/config payload, not hardcoded frontend constants, so
// they cannot silently disagree with the server's ALLOWED_CONTEXTS and its
// repeats bound in parse_selection.

test("repeatOptions builds the integer range [repeat_min, repeat_max]", () => {
  assert.deepEqual(repeatOptions(FALLBACK_CONFIG), [1, 2, 3, 4, 5]);
  assert.deepEqual(
    repeatOptions({ ...FALLBACK_CONFIG, repeat_min: 2, repeat_max: 7 }),
    [2, 3, 4, 5, 6, 7],
  );
  assert.deepEqual(
    repeatOptions({ ...FALLBACK_CONFIG, repeat_min: 3, repeat_max: 3 }),
    [3],
  );
});

test("FALLBACK_CONFIG matches the server's current defaults", () => {
  assert.deepEqual(FALLBACK_CONFIG.contexts, [2048, 4096, 8192, 16384, 32768]);
  assert.equal(FALLBACK_CONFIG.default_context, 8192);
  assert.equal(FALLBACK_CONFIG.default_repeats, 3);
});

const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

test("main.tsx no longer hardcodes the option lists or defaults", () => {
  for (const name of ["CONTEXT_OPTIONS", "REPEAT_OPTIONS", "DEFAULT_CONTEXT", "DEFAULT_REPEATS"]) {
    assert.ok(!src.includes(name), "main.tsx still defines " + name);
  }
});

test("main.tsx reads the selectors from the server's /api/config", () => {
  assert.ok(src.includes("/api/config"), "main.tsx never calls /api/config");
  assert.ok(src.includes("repeatOptions"), "main.tsx must build the repeats select from repeatOptions");
});
