import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";

// Regression test for issue #59: the Help drawer renders as a modal overlay (it
// draws a click-catching backdrop that covers the page) but declared
// aria-modal="false" and only toggled `inert` on the drawer itself, leaving the
// header/main/footer behind it focusable and never moving focus into the drawer.
// The drawer must instead announce itself as a modal, make the page behind it
// inert while open, and move focus into the drawer on open.
const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

function extractLine(marker) {
  const match = src.match(new RegExp("^\\s*" + marker + ".*$", "m"));
  if (!match) throw new Error("marker not found in main.tsx: " + marker);
  return match[0].trim();
}

test("Help drawer announces itself as a modal dialog", () => {
  const drawer = extractLine('<aside className="drawer"');
  assert.ok(!drawer.includes('aria-modal="false"'), 'drawer must not declare aria-modal="false": ' + drawer);
  assert.ok(drawer.includes('aria-modal="true"'), 'drawer must declare aria-modal="true": ' + drawer);
});

test("background is inert while the Help drawer is open", () => {
  assert.ok(src.includes("inert={helpOpen}"), "header/main/footer must be inert while helpOpen is true");
});

test("opening the Help drawer moves focus into it", () => {
  assert.match(src, /\.focus\(\)/, "a focus effect must move focus into the drawer on open");
});
