// Pure helpers mapping the server's benchmark error codes to the bilingual UI
// message key. Kept free of React/Recharts so Node's built-in test runner can
// load them (same as correctness.ts).

export type BenchErrorCode =
  | "model_missing"
  | "already_running"
  | "ollama_offline"
  | "invalid_selection"
  | "ollama_error"
  | "incomplete_response"
  | "save_failed"
  | "invalid_prompt";

export type BenchMessageKey =
  | "errorModelMissing"
  | "errorAlreadyRunning"
  | "errorOllamaOffline"
  | "errorInvalidSelection"
  | "errorOllamaError"
  | "errorIncompleteResponse"
  | "errorSaveFailed"
  | "errorInvalidPrompt"
  | "error";

const KNOWN_CODES: readonly string[] = [
  "model_missing",
  "already_running",
  "ollama_offline",
  "invalid_selection",
  "ollama_error",
  "incomplete_response",
  "save_failed",
  "invalid_prompt",
];

// Returns the code when it is one the server distinguishes, else null.
export function benchErrorCode(value: string | null | undefined): BenchErrorCode | null {
  if (value == null) return null;
  return KNOWN_CODES.includes(value) ? (value as BenchErrorCode) : null;
}

// Maps a server error code to the key of its bilingual message, falling back to
// the generic "error" message for anything else (e.g. benchmark_failed, a network
// error, or an unknown code).
export function benchErrorMessageKey(code: string | null | undefined): BenchMessageKey {
  switch (benchErrorCode(code)) {
    case "model_missing": return "errorModelMissing";
    case "already_running": return "errorAlreadyRunning";
    case "ollama_offline": return "errorOllamaOffline";
    case "invalid_selection": return "errorInvalidSelection";
    case "ollama_error": return "errorOllamaError";
    case "incomplete_response": return "errorIncompleteResponse";
    case "save_failed": return "errorSaveFailed";
    case "invalid_prompt": return "errorInvalidPrompt";
    default: return "error";
  }
}
