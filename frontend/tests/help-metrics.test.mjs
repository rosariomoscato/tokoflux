import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import assert from "node:assert/strict";

// Regression test for issue #58: the Benchmark comparison grid shows "Load time"
// (`t.load`) and "Cached prompt tokens" (`t.cached`) for every model, so the
// in-app Help drawer's "How to read the metrics" section must explain both, in
// Italian and English. The guide is plain i18n strings, so the test reads the
// `readMetricsList` arrays out of src/main.tsx and checks their content.
const src = readFileSync(fileURLToPath(new URL("../src/main.tsx", import.meta.url)), "utf8");

function readMetricsLists() {
  const lists = [...src.matchAll(/readMetricsList:\s*\[([\s\S]*?)\n\s{4}\],/g)].map(m =>
    [...m[1].matchAll(/"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'/g)].map(entry => entry[1] ?? entry[2]),
  );
  assert.equal(lists.length, 2, "expected one readMetricsList for `it` and one for `en`");
  return lists;
}

function findEntry(list, startsWith) {
  const entry = list.find(item => item.startsWith(startsWith));
  assert.ok(entry, "readMetricsList is missing an entry starting with " + JSON.stringify(startsWith));
  return entry;
}

const [it, en] = readMetricsLists();

test("the Italian guide explains load time and cached prompt tokens", () => {
  const load = findEntry(it, "Tempo di caricamento");
  assert.match(load, /A caldo/, "load-time entry must mention warm mode");
  assert.match(load, /circa 0/, "load-time entry must say it is ~0 in warm mode");
  assert.match(load, /A freddo/, "load-time entry must mention cold mode");
  assert.match(load, /carica(?:re|mento)/i, "load-time entry must describe loading the model");

  const cached = findEntry(it, "Token del prompt in cache");
  assert.match(cached, /cache/i, "cached-token entry must explain Ollama's prompt cache");
  assert.match(cached, /prompt/i, "cached-token entry must refer to the prompt");
});

test("the English guide explains load time and cached prompt tokens", () => {
  const load = findEntry(en, "Load time");
  assert.match(load, /Warm/, "load-time entry must mention warm mode");
  assert.match(load, /~0/, "load-time entry must say it is ~0 in warm mode");
  assert.match(load, /Cold/, "load-time entry must mention cold mode");
  assert.match(load, /load(?:ing)? the model/i, "load-time entry must describe loading the model");

  const cached = findEntry(en, "Cached prompt tokens");
  assert.match(cached, /prompt cache/i, "cached-token entry must explain Ollama's prompt cache");
});

test("both guides cover every metric shown in the comparison grid", () => {
  // Every metric displayed by the grid must have a matching guide entry.
  const covered = [
    { label: "generation speed", it: "Velocità di generazione", en: "Generation speed" },
    { label: "prompt processing", it: "Lettura del prompt", en: "Prompt processing" },
    { label: "time to first token", it: "Tempo al primo token", en: "Time to first token" },
    { label: "total time", it: "Tempo totale", en: "Total time" },
    { label: "load time", it: "Tempo di caricamento", en: "Load time" },
    { label: "cached prompt tokens", it: "Token del prompt in cache", en: "Cached prompt tokens" },
    { label: "GPU share", it: "Quota del modello sulla GPU", en: "Model share on GPU" },
  ];
  for (const metric of covered) {
    findEntry(it, metric.it);
    findEntry(en, metric.en);
  }
});
