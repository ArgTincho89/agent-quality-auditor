import { useEffect, useMemo, useState, type CSSProperties } from "react";
import {
  api,
  ApiError,
  explain,
  runCache,
  type CheckResult,
  type PackageVersion,
  type Run,
} from "../api";
import {
  BUCKETS,
  bucketOf,
  checkLabel,
  countBuckets,
  formatBytes,
  formatDate,
  FAILURE_MEANING,
  KINDS,
  STAGES,
  VERDICTS,
  type Bucket,
} from "../labels";
import { Gauge } from "./Gauge";
import { Delta, decimal, overallTone, QualityView } from "./QualityView";

function verdictSentence(
  run: Run,
  counts: Record<Bucket, number>,
  failedFiles: number,
): string {
  if (run.overall_outcome === "failed")
    return `${counts.failed} ${counts.failed === 1 ? "verificación falló" : "verificaciones fallaron"} en ${failedFiles} ${failedFiles === 1 ? "archivo" : "archivos"}.`;
  if (run.overall_outcome === "passed")
    return "Todas las verificaciones aplicables pasaron.";
  if (counts.pending > 0)
    return `Nada falló, pero ${counts.pending} ${counts.pending === 1 ? "verificación no se pudo evaluar" : "verificaciones no se pudieron evaluar"}. Revisa por qué antes de dar el paquete por bueno.`;
  return `Nada falló. ${counts.na} ${counts.na === 1 ? "verificación no aplica" : "verificaciones no aplican"} a estos tipos de archivo.`;
}

function stageSummary(
  stageId: string,
  run: Run,
  fileCount: number,
): string | null {
  switch (stageId) {
    case "profile":
      return run.profile.artifact_path
        ? `Perfil leído de ${run.profile.artifact_path}.`
        : "Sin manifiesto reconocido: solo metadatos registrados.";
    case "plan":
      return `Verificaciones elegidas para ${fileCount} archivos según su tipo.`;
    case "deterministic_checks":
      return `${run.checks.length} resultados, sin ejecutar el contenido del paquete.`;
    case "quality_scoring":
      return run.quality
        ? `${run.quality.overall.scored_dimensions} aspectos puntuados desde los archivos; ${run.quality.requires_execution.length} requieren ejecutar el agente.`
        : null;
    case "behaviour":
      return run.behaviour?.status === "executed"
        ? `${run.behaviour.case_count} casos ejecutados ${run.behaviour.trials_per_case} veces cada uno.`
        : run.behaviour
          ? `${run.behaviour.case_count} casos preparados; sin ejecutar hasta conectar un LLM.`
          : null;
    case "report":
      return "Revisión estática: no evalúa cómo se comporta el agente.";
    default:
      return null;
  }
}

function download(name: string, content: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const link = Object.assign(document.createElement("a"), {
    href: url,
    download: name,
  });
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function RunView({
  runId,
  onUnauthorized,
}: {
  runId: string;
  onUnauthorized: () => void;
}) {
  const cached = runCache.get(runId);
  const [run, setRun] = useState<Run | null>(cached ?? null);
  const [pkg, setPkg] = useState<PackageVersion | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Bucket | null>(null);
  const [copied, setCopied] = useState(false);
  const [previous, setPrevious] = useState<Run | null>(null);
  // Only a run created in this tab plays the reveal; reopening from history is instant.
  const [fresh] = useState(() => Boolean(cached));

  useEffect(() => {
    runCache.delete(runId);
    const fail = (failure: unknown) => {
      if (failure instanceof ApiError && failure.status === 401)
        onUnauthorized();
      else setError(explain(failure));
    };
    const load = run
      ? Promise.resolve(run)
      : api.run(runId).then((loaded) => (setRun(loaded), loaded));
    load
      .then((loaded) => {
        // The most recent earlier audit of the same agent, for the version comparison; optional.
        api
          .runs()
          .then((list) =>
            list.find(
              (item) =>
                item.package_id === loaded.package_id &&
                item.run_id !== loaded.run_id &&
                (item.created_at ?? "") < (loaded.created_at ?? "") &&
                item.quality?.score != null,
            ),
          )
          .then(
            (earlier) => earlier && api.run(earlier.run_id).then(setPrevious),
          )
          .catch(() => undefined);
        return api.packageVersion(loaded.package_id, loaded.version);
      })
      .then(setPkg)
      .catch(fail);
  }, [runId]);

  const groups = useMemo(() => {
    const byPath = new Map<string, CheckResult[]>();
    for (const artifact of pkg?.artifacts ?? []) byPath.set(artifact.path, []);
    for (const check of run?.checks ?? [])
      byPath.set(check.artifact_path, [
        ...(byPath.get(check.artifact_path) ?? []),
        check,
      ]);
    return [...byPath.entries()];
  }, [run, pkg]);

  if (error)
    return (
      <p className="alert" role="alert">
        {error}
      </p>
    );
  if (!run) return <p className="loading">Abriendo la auditoría…</p>;

  const counts = countBuckets(run.checks);
  const failed = run.checks.filter((check) => check.outcome === "failed");
  const failedFiles = new Set(failed.map((check) => check.artifact_path)).size;
  const verdict = VERDICTS[run.overall_outcome];
  const quality = run.quality;
  const tone = quality ? overallTone(quality) : verdict.tone;
  const score = quality?.overall.score ?? null;
  const previousScore = previous?.quality?.overall.score;
  const profile = run.profile;
  const artifactInfo = new Map(
    pkg?.artifacts.map((artifact) => [artifact.path, artifact]),
  );
  const visible = filter
    ? groups.filter(([, checks]) =>
        checks.some((check) => bucketOf(check) === filter),
      )
    : groups;

  const profileRows: [string, string | null][] = [
    ["Propósito", profile.purpose],
    ["Dominio", profile.domain],
    ["Autonomía", profile.autonomy],
    ["Framework", profile.framework],
    ["Equipo", profile.team],
    ["Herramientas declaradas", profile.tools_count?.toString() ?? null],
  ];

  const openReport = async () => {
    const tab = window.open("", "_blank");
    try {
      const html = await api.reportHtml(run.run_id);
      if (tab)
        tab.location.href = URL.createObjectURL(
          new Blob([html], { type: "text/html" }),
        );
    } catch (failure) {
      tab?.close();
      setError(explain(failure));
    }
  };

  const copyFingerprint = async () => {
    if (!pkg?.package_fingerprint) return;
    await navigator.clipboard.writeText(pkg.package_fingerprint);
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  };

  return (
    <article className={`run tone-${tone}${fresh ? " is-fresh" : ""}`}>
      <header className={`verdict${score !== null ? " has-gauge" : ""}`}>
        <div className="verdict-text">
          <p className="verdict-agent">
            {profile.name ?? run.package_id} <span>versión {run.version}</span>
          </p>
          {quality && score !== null ? (
            <>
              <h1 className="verdict-title">{quality.overall.label}</h1>
              <p className="verdict-sub">
                {quality.blockers.length > 0 &&
                  `${quality.blockers.length} bloqueo(s) impiden aprobarlo, sea cual sea el puntaje. `}
                Promedio de {quality.overall.scored_dimensions} aspectos que se
                pueden juzgar leyendo los archivos.{" "}
                {quality.requires_execution.length} aspectos de comportamiento
                quedan pendientes hasta ejecutar el agente.
              </p>
            </>
          ) : (
            <>
              <h1 className="verdict-title">{verdict.title}</h1>
              <p className="verdict-sub">
                {verdictSentence(run, counts, failedFiles)}
              </p>
            </>
          )}
          <dl className="meta">
            <div>
              <dt>Huella del paquete</dt>
              <dd>
                <button
                  type="button"
                  className="hash"
                  onClick={copyFingerprint}
                  title="Copiar huella completa"
                >
                  {pkg?.package_fingerprint
                    ? `${pkg.package_fingerprint.slice(0, 16)}…`
                    : "—"}
                </button>
                <span className="copied" aria-live="polite">
                  {copied ? "Copiada" : ""}
                </span>
              </dd>
            </div>
            <div>
              <dt>Auditado</dt>
              <dd>{formatDate(run.created_at)}</dd>
            </div>
            <div>
              <dt>Archivos</dt>
              <dd>{groups.length}</dd>
            </div>
            {quality && (
              <div>
                <dt>Riesgo</dt>
                <dd>
                  {quality.risk.level}
                  {quality.risk.max_level !== quality.risk.level && (
                    <span className="quiet">a {quality.risk.max_level}</span>
                  )}
                </dd>
              </div>
            )}
            {previousScore != null && score !== null && (
              <div>
                <dt>Frente a la versión {previous!.version}</dt>
                <dd>
                  {decimal(previousScore)}{" "}
                  <Delta now={score} before={previousScore} />
                </dd>
              </div>
            )}
          </dl>
          <div className="actions">
            <button type="button" className="ghost" onClick={openReport}>
              Abrir reporte HTML
            </button>
            <button
              type="button"
              className="ghost"
              onClick={() =>
                download(
                  `aqa-${run.package_id}-${run.version}.json`,
                  JSON.stringify(run, null, 2),
                  "application/json",
                )
              }
            >
              Descargar JSON
            </button>
            <a className="ghost" href="#/">
              Auditar otro agente
            </a>
          </div>
        </div>
        {quality && score !== null && (
          <Gauge
            score={score}
            label={quality.overall.label}
            tone={tone}
            animate={fresh}
          />
        )}
      </header>

      {quality ? (
        <QualityView
          quality={quality}
          behaviour={run.behaviour}
          previous={previous?.quality}
        />
      ) : (
        <p className="alert" role="status">
          Esta auditoría se hizo antes de que existiera el puntaje de calidad,
          por eso solo muestra la higiene del paquete. Vuelve a auditar los
          mismos archivos con una versión nueva (por ejemplo {run.version}-b)
          para ver los puntajes.
        </p>
      )}

      <section
        className={`coverage tone-${verdict.tone}`}
        aria-labelledby="coverage-title"
      >
        <h2 id="coverage-title">
          {quality ? (
            <>
              Higiene del paquete:{" "}
              <span className="hygiene-verdict">{verdict.title}</span>
            </>
          ) : (
            <>Cobertura de {run.checks.length} verificaciones</>
          )}
        </h2>
        {quality && (
          <p className="quiet hygiene-sub">
            {verdictSentence(run, counts, failedFiles)} {run.checks.length}{" "}
            verificaciones de integridad, sintaxis, referencias y secretos.
          </p>
        )}
        <div
          className="coverage-bar"
          role="img"
          aria-label={BUCKETS.map(
            (b) => `${counts[b.id]} ${b.label.toLowerCase()}`,
          ).join(", ")}
        >
          {BUCKETS.filter((b) => counts[b.id] > 0).map((b, index) => (
            <span
              key={b.id}
              className={`segment bucket-${b.id}`}
              style={{ flexGrow: counts[b.id], "--i": index } as CSSProperties}
            />
          ))}
        </div>
        <div className="legend">
          {BUCKETS.map((b) => (
            <button
              key={b.id}
              type="button"
              className={`legend-item bucket-${b.id}`}
              aria-pressed={filter === b.id}
              disabled={counts[b.id] === 0}
              onClick={() => setFilter(filter === b.id ? null : b.id)}
            >
              <strong>{counts[b.id]}</strong> {b.label}
            </button>
          ))}
        </div>
      </section>

      <section className="pipeline" aria-labelledby="pipeline-title">
        <h2 id="pipeline-title">Recorrido de la auditoría</h2>
        <ol>
          {run.pipeline.map((stage, index) => (
            <li
              key={stage.stage_id}
              className={`stage-${stage.state}`}
              style={{ "--i": index } as CSSProperties}
            >
              <span className="stage-index">{index + 1}</span>
              <strong>{STAGES[stage.stage_id] ?? stage.stage_id}</strong>
              <p>
                {stageSummary(stage.stage_id, run, groups.length) ??
                  stage.summary}
              </p>
            </li>
          ))}
        </ol>
      </section>

      <div className="split">
        <section className="findings" aria-labelledby="findings-title">
          <h2 id="findings-title">Hallazgos</h2>
          {failed.length === 0 ? (
            <p className="quiet">Ningún archivo falló una verificación.</p>
          ) : (
            <ul>
              {failed.map((check, index) => (
                <li key={`${check.artifact_path}-${check.check_id}-${index}`}>
                  <p className="finding-what">{checkLabel(check.check_id)}</p>
                  <p className="path">
                    {check.reference_path ?? check.artifact_path}
                  </p>
                  <p>{FAILURE_MEANING[check.check_id] ?? check.summary}</p>
                  <p className="finding-detail">
                    {check.error ?? check.summary}
                  </p>
                  {check.findings?.length ? (
                    <p className="quiet">
                      Coincidencias sin verificar:{" "}
                      {check.findings
                        .map(
                          (finding) =>
                            `${finding.detector_id} (línea ${finding.line_number})`,
                        )
                        .join(", ")}
                    </p>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="profile" aria-labelledby="profile-title">
          <h2 id="profile-title">Perfil del agente</h2>
          {profile.declared_fields.length === 0 ? (
            <p className="quiet">
              No hay un manifiesto reconocido (agent.yaml en la raíz). El perfil
              usa solo lo declarado, no lo deduce de prompts ni código, así que
              queda vacío.
            </p>
          ) : (
            <>
              <dl>
                {profileRows
                  .filter(([, value]) => value)
                  .map(([label, value]) => (
                    <div key={label}>
                      <dt>{label}</dt>
                      <dd>{value}</dd>
                    </div>
                  ))}
              </dl>
              {profile.capabilities?.length ? (
                <ul className="chips" aria-label="Capacidades declaradas">
                  {profile.capabilities.map((capability) => (
                    <li key={capability}>{capability}</li>
                  ))}
                </ul>
              ) : null}
              <p className="quiet">
                Leído de {profile.artifact_path ?? "los metadatos del catálogo"}
                .
              </p>
            </>
          )}
          {profile.metadata_conflicts.length > 0 && (
            <p className="alert">
              El manifiesto contradice los metadatos en:{" "}
              {profile.metadata_conflicts.join(", ")}.
            </p>
          )}
        </section>
      </div>

      <section className="files" aria-labelledby="files-title">
        <h2 id="files-title">
          Archivos{" "}
          {filter && (
            <span className="quiet">
              · con resultado “{BUCKETS.find((b) => b.id === filter)?.label}”
            </span>
          )}
        </h2>
        <ul>
          {visible.map(([path, checks]) => {
            const info = artifactInfo.get(path);
            return (
              <li key={path}>
                <details>
                  <summary>
                    <span className="path">{path}</span>
                    {info && (
                      <span className="kind">
                        {KINDS[info.kind] ?? info.kind}
                      </span>
                    )}
                    <span className="size">
                      {formatBytes(info?.size_bytes)}
                    </span>
                    <span
                      className="dots"
                      aria-label={checks
                        .map(
                          (c) =>
                            `${checkLabel(c.check_id)}: ${BUCKETS.find((b) => b.id === bucketOf(c))?.label}`,
                        )
                        .join("; ")}
                    >
                      {checks.map((check, index) => (
                        <span
                          key={index}
                          className={`dot bucket-${bucketOf(check)}`}
                        />
                      ))}
                    </span>
                  </summary>
                  <ul className="checks">
                    {checks.map((check, index) => (
                      <li key={index} className={`bucket-${bucketOf(check)}`}>
                        <strong>{checkLabel(check.check_id)}</strong>
                        <span className="check-state">
                          {BUCKETS.find((b) => b.id === bucketOf(check))?.label}
                        </span>
                        <p>{check.error ?? check.summary}</p>
                      </li>
                    ))}
                  </ul>
                </details>
              </li>
            );
          })}
        </ul>
      </section>
    </article>
  );
}
