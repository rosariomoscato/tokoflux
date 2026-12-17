// Pure helper for the prompt-suite editor, shared by the UI and the unit tests.
// Kept free of React/Recharts so Node's built-in test runner (type stripping)
// can load it, like selection.ts and correctness.ts.

// Splits the editor's textarea into a list of prompts: one prompt per line,
// trimmed, blank lines dropped, capped at `max`. Returns the empty list when the
// text holds no non-blank line.
export function splitPrompts(text: string, max: number): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0)
    .slice(0, max);
}
