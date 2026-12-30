import { useEffect, useState } from "react";
import { api, ApiError, explain, type RunSummary } from "../api";
import { formatDate, VERDICTS } from "../labels";
import { band, decimal } from "./QualityView";

export function HistoryView({
  onUnauthorized,
}: {
  onUnauthorized: () => void;
}) {
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .runs()
      .then(setRuns)
      .catch((failure) => {
        if (failure instanceof ApiError && failure.status === 401)
          onUnauthorized();
        else setError(explain(failure));
      });
    // Run once per mount; the callback identity changes on every parent render.
  }, []);

  if (error)
    return (
      <p className="alert" role="alert">
        {error}
      </p>
    );
  if (!runs) return <p className="loading">Cargando auditorías…</p>;

  return (
    <section className="history">
      <h1 className="display display-small">Historial de auditorías</h1>
      {runs.length === 0 ? (
        <div className="empty panel">
          <p>
            Todavía no hay auditorías. Sube los archivos de un agente para crear
            la primera.
          </p>
          <a className="primary" href="#/">
            Nueva auditoría
          </a>
        </div>
      ) : (
        <ul className="history-list">
          {runs.map((run) => {
            const verdict = VERDICTS[run.overall_outcome];
            const counts = run.outcome_counts;
            const score = run.quality?.score ?? null;
            const tone = run.quality?.blockers
              ? "failed"
              : score === null
                ? verdict.tone
                : band(score).tone;
            return (
              <li key={run.run_id}>
                <a
                  href={`#/runs/${run.run_id}`}
                  className={`history-row tone-${tone}`}
                >
                  <span className="history-score">
                    {score === null ? "—" : decimal(score)}
                  </span>
                  <span className="history-agent">
                    <strong>{run.agent_name ?? run.package_id}</strong>
                    <span className="quiet">
                      {run.package_id} · versión {run.version}
                    </span>
                  </span>
                  <span className="history-verdict">
                    {run.quality?.blockers
                      ? "Bloqueado"
                      : (run.quality?.label ?? verdict.title)}
                    {run.quality?.risk && (
                      <span className="quiet">
                        {" "}
                        · riesgo {run.quality.risk}
                      </span>
                    )}
                  </span>
                  <span className="history-counts quiet">
                    {counts.passed ?? 0} pasaron · {counts.failed ?? 0} fallaron
                    · {counts.not_assessed ?? 0} sin evaluar
                  </span>
                  <span className="quiet">{formatDate(run.created_at)}</span>
                </a>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
