import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";

// Regression test for issue #84: the PWA's static theme colour (index.html and
// manifest.webmanifest) and the runtime theme-colour literal in main.tsx must
// match the app's real palette declared in src/style.css, not a stale dark shade
// that ignores the light theme. Before JS runs and for an installed PWA the
// splash and window chrome are painted from these static values.
//
// The real palette is read from style.css so this test is the source of truth's
// single consumer and never hardcodes any colour literal (which would otherwise
// trip the issue's "grep returns nothing" acceptance check).
const index = readFileSync(fileURLToPath(new URL("../index.html", import.meta.url)), "utf8");
const manifest = readFileSync(
  fileURLToPath(new URL("../public/manifest.webmanifest", import.meta.url)),
  "utf8",
);
const style = readFileSync(fileURLToPath(new URL("../src/style.css", import.meta.url)), "utf8");
const main = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

const hex = "#[0-9a-fA-F]{6}";
const lightMatch = style.match(/:root\s*\{[\s\S]*?--bg:\s*(#[0-9a-fA-F]{6})/);
const darkMatch = style.match(/:root\[data-theme="dark"\]\s*\{[\s\S]*?--bg:\s*(#[0-9a-fA-F]{6})/);
assert.ok(lightMatch, "could not read the light --bg from style.css");
assert.ok(darkMatch, "could not read the dark --bg from style.css");
const lightBg = lightMatch[1];
const darkBg = darkMatch[1];

test("index.html theme-colour values are only the real palette (no stale shade)", () => {
  const contents = [...index.matchAll(new RegExp(`<meta name="theme-color"[^>]*content="(${hex})"`, "g"))].map(
    (m) => m[1],
  );
  assert.ok(contents.length > 0, "index.html declares no theme-color meta");
  for (const value of contents) {
    assert.ok(
      value === darkBg || value === lightBg,
      `index.html has an out-of-palette theme-colour ${value}`,
    );
  }
  assert.ok(contents.includes(darkBg), `index.html dark theme-colour must be ${darkBg}`);
});

test("index.html declares a light prefers-color-scheme variant", () => {
  const light = index.match(
    new RegExp(
      `<meta name="theme-color"[^>]*media="\\(prefers-color-scheme: light\\)"[^>]*content="(${hex})"`,
    ),
  );
  assert.ok(light, "index.html must declare a light theme-colour variant");
  assert.equal(light[1], lightBg, `the light variant must be ${lightBg}`);
});

test("manifest.webmanifest theme_color and background_color match the app", () => {
  const parsed = JSON.parse(manifest);
  assert.equal(parsed.theme_color, darkBg, `manifest theme_color must be ${darkBg}`);
  assert.equal(parsed.background_color, darkBg, `manifest background_color must be ${darkBg}`);
});

test("main.tsx runtime theme-colour literals match style.css", () => {
  const ternary = main.match(
    new RegExp(`current === "dark" \\? "(${hex})" : "(${hex})"`),
  );
  assert.ok(ternary, "main.tsx theme-colour ternary not found");
  assert.equal(ternary[1], darkBg, `runtime dark theme-colour must be ${darkBg}`);
  assert.equal(ternary[2], lightBg, `runtime light theme-colour must be ${lightBg}`);
});
