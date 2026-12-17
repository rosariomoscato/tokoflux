// Pure helpers for the benchmark option selectors (context and repeats), shared
// by the UI and the unit tests. Kept free of React/Recharts so Node's built-in
// test runner (type stripping) can load them, like selection.ts and correctness.ts.

// The shape of GET /api/config. The server is the single source of truth for
// what a benchmark accepts: the allowed context sizes, the repeats bounds, the
// prompt-suite cap and their defaults.
export type ServerConfig = {
  contexts: number[];
  default_context: number;
  repeat_min: number;
  repeat_max: number;
  default_repeats: number;
  prompt_max: number;
};

// Fallback used only until the server's /api/config responds (or if it never
// does — in which case a benchmark cannot run anyway). Once the server answers,
// its payload replaces this, so the selectors always agree with parse_selection.
export const FALLBACK_CONFIG: ServerConfig = {
  contexts: [2048, 4096, 8192, 16384, 32768],
  default_context: 8192,
  repeat_min: 1,
  repeat_max: 5,
  default_repeats: 3,
  prompt_max: 8,
};

// The repeats selector's options are the integer range [repeat_min, repeat_max],
// mirroring the server's `MIN_REPEATS <= repeats <= MAX_REPEATS` bound.
export function repeatOptions(config: ServerConfig): number[] {
  const options: number[] = [];
  for (let n = config.repeat_min; n <= config.repeat_max; n += 1) options.push(n);
  return options;
}
