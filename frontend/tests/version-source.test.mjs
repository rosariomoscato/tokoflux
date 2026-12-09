import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";

// Regression test for issue #66: the app version must be read from the server,
// not a hardcoded frontend constant. The footer and Help "Tokoflux vX.Y.Z"
// text must render the version reported by the running server (via /api/health)
// so they cannot silently disagree with it after a server version bump.
const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

test("main.tsx does not hardcode its own app version", () => {
  assert.ok(!/\bconst VERSION\s*=/.test(src), "main.tsx still defines a hardcoded VERSION constant");
});

test("the footer/credits version renders from server state, not a constant", () => {
  assert.ok(!src.includes("Tokoflux v{VERSION}"), "footer/credits still render a hardcoded {VERSION}");
});

test("the frontend reads the version from the server's /api/health", () => {
  assert.ok(src.includes("/api/health"), "main.tsx never calls /api/health");
});
