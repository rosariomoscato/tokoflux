// Reproduces issue #19: model-selection defaults hardcode the developer's local models.
// It reads the actual selection logic out of src/main.tsx, evaluates it against
// controlled model lists, and asserts the expected (post-fix) behaviour.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const src = readFileSync(fileURLToPath(new URL("./src/main.tsx", import.meta.url)), "utf8");

function extractLine(marker) {
  const match = src.match(new RegExp("^\\s*" + marker + ".*$", "m"));
  if (!match) throw new Error("marker not found in main.tsx: " + marker);
  return match[0].trim();
}

const modelALine = extractLine("const modelA =");
const othersLine = extractLine("const others =");
const modelBLine = extractLine("const modelB =");

function compute({ available, first, second }) {
  // eslint-disable-next-line no-new-func
  const fn = new Function("available", "first", "second", [
    modelALine,
    othersLine,
    modelBLine,
    "return { modelA, modelB };",
  ].join("\n"));
  return fn(available, first, second);
}

const failures = [];
function check(name, actual, expected) {
  const ok = actual.modelA === expected.modelA && actual.modelB === expected.modelB;
  if (!ok) {
    failures.push({
      name,
      actual,
      expected,
    });
    console.error(
      `FAIL ${name}\n` +
      `  expected modelA=${JSON.stringify(expected.modelA)} modelB=${JSON.stringify(expected.modelB)}\n` +
      `  actual   modelA=${JSON.stringify(actual.modelA)} modelB=${JSON.stringify(actual.modelB)}`,
    );
  } else {
    console.log(`ok   ${name}`);
  }
}

// Static check: the dead literals must not appear anywhere in the source.
for (const literal of ["qwen3.8:27b", "inkling-2-mini:latest"]) {
  if (src.includes(literal)) {
    failures.push({ name: `literal "${literal}" removed`, actual: "present", expected: "absent" });
    console.error(`FAIL hardcoded literal still present: "${literal}"`);
  } else {
    console.log(`ok   literal "${literal}" absent`);
  }
}

// Behavioural checks against controlled model lists.
check("fresh load, dev model not first -> first available model", compute({
  available: ["other-model", "qwen3.8:27b"], first: "", second: null,
}), { modelA: "other-model", modelB: "" });

check("fresh load, inkling present -> modelB stays unset", compute({
  available: ["some-model", "inkling-2-mini:latest"], first: "", second: null,
}), { modelA: "some-model", modelB: "" });

check("fresh load, no selection -> first available, no second", compute({
  available: ["alpha", "beta"], first: "", second: null,
}), { modelA: "alpha", modelB: "" });

check("existing selection preserved", compute({
  available: ["alpha", "beta"], first: "alpha", second: "beta",
}), { modelA: "alpha", modelB: "beta" });

check("empty model list", compute({
  available: [], first: "", second: null,
}), { modelA: "", modelB: "" });

if (failures.length) {
  console.error(`\n${failures.length} reproduction check(s) failed`);
  process.exit(1);
}
console.log("\nall reproduction checks passed");
