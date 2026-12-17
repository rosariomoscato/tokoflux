// Pure helper for the "latest run" grouping, shared by the UI and the unit
// tests. Kept free of React/Recharts so it can be tested with Node's built-in
// test runner (type stripping) without any extra dependency, mirroring
// selection.ts / stats.ts / correctness.ts.

// Structural subset of the UI's `Run` that `latestSessionGroup` needs. Kept
// decoupled from the full Run shape so the UI's Run is assignable and the
// helper stays UI-free; the generic type parameter preserves the full run
// objects (and any extra fields) for the caller.
export type GroupableRun = {
  id: number;
  session: string | null;
  position: number | null;
  model: string;
};

export type LatestSessionGroup<T extends GroupableRun> = {
  runs: T[];
  models: string[];
};

// Derives which runs drive the "latest run" hero and the comparison section.
// `runs` is the server's history, newest-first. It returns the latest
// session's runs ordered by `position` ascending (ties broken by `id`
// descending) plus the ordered unique model list derived from that group.
//
// A run whose `session` is null is a legacy row (persisted before sessions
// existed) and is never grouped into the latest session; when no run has a
// session the helper falls back to the single newest run, and empty input
// yields an empty group.
export function latestSessionGroup<T extends GroupableRun>(runs: T[]): LatestSessionGroup<T> {
  const newest = runs[0];
  const firstSession = runs.find((run) => run.session !== null);
  if (!firstSession) {
    return { runs: newest ? [newest] : [], models: newest ? [newest.model] : [] };
  }
  const grouped = runs
    .filter((run) => run.session === firstSession.session)
    .sort((a, b) => (a.position ?? 0) - (b.position ?? 0) || b.id - a.id);
  return { runs: grouped, models: [...new Set(grouped.map((run) => run.model))] };
}
