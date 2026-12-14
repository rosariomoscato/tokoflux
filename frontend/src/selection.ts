// Pure helper for the model-selection defaults, shared by the UI and the unit
// tests. Kept free of React/Recharts so it can be tested with Node's built-in
// test runner (type stripping) without any extra dependency.

export type Selection = {
  modelA: string;
  modelB: string;
  others: string[];
};

// Resolves the A/B model selection from the list of available models and the
// user's current (possibly empty) selection. Defaults are never the developer's
// local models: on a fresh load modelA is the first available model and modelB
// is empty; a saved selection is preserved only while it is still available.
// `others` is the list offered in the model-B dropdown (available minus modelA).
export function resolveSelection(
  available: string[],
  first: string,
  second: string | null,
): Selection {
  const modelA = available.includes(first) ? first : available[0] ?? "";
  const others = available.filter((name) => name !== modelA);
  const modelB = second === null ? "" : others.includes(second) ? second : "";
  return { modelA, modelB, others };
}
