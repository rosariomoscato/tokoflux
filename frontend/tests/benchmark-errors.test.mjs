import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";
import { benchErrorCode, benchErrorMessageKey } from "../src/errors.ts";

// Regression test for issue #53: the frontend must surface the server's specific
// benchmark error codes instead of one generic "check Ollama" message. It reads
// the real `api()` and `Bench` type out of src/main.tsx and exercises them.
const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

// Pull the whole `api` function out of the source (brace-balanced) and strip the
// TypeScript generic/parameter annotations so it can be evaluated as plain JS.
function apiSource() {
  const start = src.indexOf("async function api<");
  if (start === -1) throw new Error("api<T> function not found in main.tsx");
  const brace = src.indexOf("{", start);
  let depth = 0;
  for (let i = brace; i < src.length; i++) {
    if (src[i] === "{") depth++;
    else if (src[i] === "}") {
      depth--;
      if (depth === 0) return src.slice(start, i + 1);
    }
  }
  throw new Error("unbalanced braces in api<T>");
}

function makeApi(fetchImpl) {
  const code = apiSource()
    .replace("async function api<T>(path: string, init?: RequestInit): Promise<T> {", "async function api(path, init) {");
  return new Function("fetch", code + "\nreturn api;")(fetchImpl);
}

function jsonResponse(status, body) {
  return { ok: status >= 200 && status < 300, status, json: async () => body };
}

function rejectedMessage(fetchImpl) {
  return makeApi(fetchImpl)("/api/benchmarks", { method: "POST" })
    .then(() => null, (error) => String(error && error.message ? error.message : error));
}

test("api() surfaces the response body's error code instead of only the status", async () => {
  const message = await rejectedMessage(() => Promise.resolve(jsonResponse(400, { error: "model_missing" })));
  assert.match(message, /model_missing/, "the error message must carry the server's error code");
});

test("api() surfaces the 409 already_running code", async () => {
  const message = await rejectedMessage(() => Promise.resolve(jsonResponse(409, { error: "already_running" })));
  assert.match(message, /already_running/, "the 409 error code must reach the caller");
});

test("api() falls back to the HTTP status for a non-JSON error body", async () => {
  const message = await rejectedMessage(() => Promise.resolve({
    ok: false, status: 503, json: async () => { throw new Error("not json"); },
  }));
  assert.equal(message, "503");
});

test("Bench's job shape exposes the server's error field", () => {
  assert.match(
    src,
    /job: \{ status: "idle" \| "running" \| "complete" \| "error" \| "cancelled"; model: string \| null; error: string \| null \}/,
    "the Bench type must keep the server's job error code",
  );
});

test("each specific benchmark error code has a bilingual message", () => {
  for (const key of [
    "errorModelMissing",
    "errorAlreadyRunning",
    "errorOllamaOffline",
    "errorInvalidSelection",
    "errorOllamaError",
    "errorIncompleteResponse",
    "errorSaveFailed",
    "errorInvalidPrompt",
  ]) {
    assert.ok(src.includes(`${key}:`), `message key ${key} must exist in main.tsx`);
  }
});

test("benchErrorCode recognizes only the server's specific codes", () => {
  assert.equal(benchErrorCode("model_missing"), "model_missing");
  assert.equal(benchErrorCode("already_running"), "already_running");
  assert.equal(benchErrorCode("ollama_offline"), "ollama_offline");
  assert.equal(benchErrorCode("invalid_selection"), "invalid_selection");
  assert.equal(benchErrorCode("ollama_error"), "ollama_error");
  assert.equal(benchErrorCode("incomplete_response"), "incomplete_response");
  assert.equal(benchErrorCode("save_failed"), "save_failed");
  assert.equal(benchErrorCode("invalid_prompt"), "invalid_prompt");
  assert.equal(benchErrorCode("benchmark_failed"), null);
  assert.equal(benchErrorCode("unknown"), null);
  assert.equal(benchErrorCode(null), null);
});

test("benchErrorMessageKey maps each code to a distinct message, else the generic one", () => {
  assert.equal(benchErrorMessageKey("model_missing"), "errorModelMissing");
  assert.equal(benchErrorMessageKey("already_running"), "errorAlreadyRunning");
  assert.equal(benchErrorMessageKey("ollama_offline"), "errorOllamaOffline");
  assert.equal(benchErrorMessageKey("invalid_selection"), "errorInvalidSelection");
  assert.equal(benchErrorMessageKey("ollama_error"), "errorOllamaError");
  assert.equal(benchErrorMessageKey("incomplete_response"), "errorIncompleteResponse");
  assert.equal(benchErrorMessageKey("save_failed"), "errorSaveFailed");
  assert.equal(benchErrorMessageKey("invalid_prompt"), "errorInvalidPrompt");
  assert.equal(benchErrorMessageKey("benchmark_failed"), "error");
  assert.equal(benchErrorMessageKey("Failed to fetch"), "error");
  assert.equal(benchErrorMessageKey(null), "error");
});
