import type { CSSProperties } from "react";
import type {
  Behaviour,
  Quality,
  QualityCriterion,
  QualityDimension,
} from "../api";

const GROUPS: { id: QualityDimension["group"]; title: string; hint: string }[] =
  [
    {
      id: "definition",
      title: "Definición",
      hint: "Qué es el agente y con qué trabaja.",
    },
    {
      id: "control",
      title: "Control",
      hint: "Qué lo mantiene seguro y bajo supervisión.",
    },
    {
      id: "engineering",
      title: "Ingeniería",
      hint: "Si se puede confiar en el paquete y mantenerlo.",
    },
  ];

const CRITERION_STATE: Record<
  QualityCriterion["status"],
  { label: string; tone: string }
> = {
  met: { label: "Cumple", tone: "passed" },
  partial: { label: "En parte", tone: "pending" },
  unmet: { label: "No cumple", tone: "failed" },
  unknown: { label: "Sin datos", tone: "na" },
  not_applicable: { label: "No aplica", tone: "na" },
};

const CONFIDENCE: Record<string, string> = {
  alta: "Confianza alta: dato declarado o verificado.",
  media: "Confianza media: detector de patrones.",
  baja: "Confianza baja: detectado por palabras clave, puede fallar.",
};

export const decimal = (value: number) =>
  value.toLocaleString("es", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  });

/** Change against the previous version; hidden when nothing moved. */
export function Delta({
  now,
  before,
}: {
  now: number;
  before: number | null | undefined;
}) {
  if (before == null) return null;
  const change = Math.round((now - before) * 10) / 10;
  if (change === 0) return <span className="delta is-flat">=</span>;
  return (
    <span
      className={`delta ${change > 0 ? "is-up" : "is-down"}`}
      title="Frente a la versión anterior"
    >
      {change > 0 ? "+" : "−"}
      {decimal(Math.abs(change))}
    </span>
  );
}

export function band(score: number): { label: string; tone: string } {
  if (score >= 8.5) return { label: "Sólido", tone: "passed" };
  if (score >= 7) return { label: "Aceptable", tone: "passed" };
  if (score >= 5) return { label: "Mejorable", tone: "pending" };
  return { label: "Débil", tone: "failed" };
}

export function overallTone(quality: Quality): string {
  if (quality.blockers.length) return "failed";
  return quality.overall.score === null
    ? "pending"
    : band(quality.overall.score).tone;
}

export const readyCases = (count: number) =>
  count === 1 ? "1 caso listo" : `${count} casos listos`;

/** Recommendations ranked by how many points they add to the overall score; one line per distinct advice. */
function topFixes(quality: Quality, limit = 5) {
  const scored = quality.dimensions.filter((d) => d.score !== null);
  const totalWeight = scored.reduce((sum, d) => sum + d.weight, 0) || 1;
  const byText = new Map<
    string,
    { text: string; dimensions: string[]; overallGain: number }
  >();
  for (const d of scored)
    for (const r of d.recommendations.filter((r) => r.gain)) {
      const entry = byText.get(r.text) ?? {
        text: r.text,
        dimensions: [],
        overallGain: 0,
      };
      if (!entry.dimensions.includes(d.name)) entry.dimensions.push(d.name);
      entry.overallGain += ((r.gain ?? 0) * d.weight) / totalWeight;
      byText.set(r.text, entry);
    }
  return [...byText.values()]
    .sort((a, b) => b.overallGain - a.overallGain)
    .slice(0, limit);
}

function ScoreTrack({ dimension }: { dimension: QualityDimension }) {
  if (dimension.score === null)
    return (
      <span
        className={`track track-empty status-${dimension.status}`}
        aria-hidden="true"
      />
    );
  return (
    <span className="track" aria-hidden="true">
      <span
        className={`fill tone-${band(dimension.score).tone}`}
        style={{ "--w": dimension.score / 10 } as CSSProperties}
      />
    </span>
  );
}

function Dimension({
  dimension,
  index,
  before,
}: {
  dimension: QualityDimension;
  index: number;
  before?: number | null;
}) {
  const scored = dimension.score !== null;
  const state = scored ? band(dimension.score!) : null;
  const statusText =
    dimension.status === "not_applicable"
      ? "No aplica"
      : dimension.status === "insufficient_evidence"
        ? "Evidencia insuficiente"
        : state!.label;
  return (
    <li
      className={`aspect status-${dimension.status}`}
      style={{ "--i": index } as CSSProperties}
    >
      <details>
        <summary>
          <span className="aspect-name">
            <strong>{dimension.name}</strong>
            <span className="quiet">{dimension.description}</span>
          </span>
          <ScoreTrack dimension={dimension} />
          <span className="aspect-score">
            {scored ? decimal(dimension.score!) : "—"}
            {scored && <Delta now={dimension.score!} before={before} />}
          </span>
          <span className={`aspect-state tone-${state?.tone ?? "na"}`}>
            {statusText}
            {dimension.confidence && (
              <span
                className="confidence"
                title={CONFIDENCE[dimension.confidence]}
              >
                confianza {dimension.confidence}
              </span>
            )}
          </span>
        </summary>
        <div className="aspect-body">
          <p>{dimension.summary}</p>
          {dimension.criteria.length > 0 && (
            <ul className="criteria">
              {dimension.criteria.map((criterion) => {
                const look = CRITERION_STATE[criterion.status];
                return (
                  <li key={criterion.id} className={`tone-${look.tone}`}>
                    <span className="criterion-state">{look.label}</span>
                    <div>
                      <strong>{criterion.title}</strong>
                      <p>{criterion.justification}</p>
                      {criterion.evidence.length > 0 && (
                        <p className="path evidence">
                          {criterion.status === "unmet" ||
                          criterion.status === "unknown"
                            ? "Revisado en: "
                            : ""}
                          {criterion.evidence.join("  ")}
                        </p>
                      )}
                    </div>
                    <span
                      className="confidence"
                      title={CONFIDENCE[criterion.confidence]}
                    >
                      {criterion.confidence}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
          {dimension.recommendations.length > 0 && (
            <>
              <h4>Cómo mejorarlo</h4>
              <ul className="fixes">
                {[...dimension.recommendations]
                  .sort((a, b) => (b.gain ?? 0) - (a.gain ?? 0))
                  .map((fix) => (
                    <li key={fix.criterion_id}>
                      <span className="gain">
                        {fix.gain ? `+${decimal(fix.gain)}` : "·"}
                      </span>
                      <p>{fix.text}</p>
                    </li>
                  ))}
              </ul>
            </>
          )}
        </div>
      </details>
    </li>
  );
}

export function QualityView({
  quality,
  behaviour,
  previous,
}: {
  quality: Quality;
  behaviour?: Behaviour;
  previous?: Quality;
}) {
  const earlier = new Map(previous?.dimensions.map((d) => [d.id, d.score]));
  const fixes = topFixes(quality);
  const risk = quality.risk;
  let index = 0;
  return (
    <>
      {quality.blockers.length > 0 && (
        <section
          className="blockers"
          aria-labelledby="blockers-title"
          role="alert"
        >
          <h2 id="blockers-title">
            Bloqueos: hay que resolverlos antes de usar el agente
          </h2>
          <ul>
            {quality.blockers.map((blocker) => (
              <li key={blocker.id}>
                <strong>{blocker.title}</strong>
                <p>{blocker.detail}</p>
                {blocker.evidence.length > 0 && (
                  <p className="path">{blocker.evidence.join("  ")}</p>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      {fixes.length > 0 && (
        <section className="top-fixes" aria-labelledby="fixes-title">
          <h2 id="fixes-title">Lo que más sube el puntaje</h2>
          <ol>
            {fixes.map((fix) => (
              <li key={fix.text}>
                <span className="gain">
                  +{decimal(Math.max(fix.overallGain, 0.1))}
                </span>
                <div>
                  <p>{fix.text}</p>
                  <p className="quiet">{fix.dimensions.join(", ")}</p>
                </div>
              </li>
            ))}
          </ol>
        </section>
      )}

      <section className="aspects" aria-labelledby="aspects-title">
        <h2 id="aspects-title">Calidad por aspecto</h2>
        <p className="quiet scale-note">
          De 0 a 10. Las marcas de cada barra están en 5, 7 y 8,5: los cortes
          entre Débil, Mejorable, Aceptable y Sólido. Abre un aspecto para ver
          cada criterio, su evidencia y cómo mejorarlo.
        </p>
        {GROUPS.map((group) => (
          <div key={group.id} className="aspect-group">
            <h3>
              {group.title} <span className="quiet">{group.hint}</span>
            </h3>
            <ul>
              {quality.dimensions
                .filter((d) => d.group === group.id)
                .map((dimension) => (
                  <Dimension
                    key={dimension.id}
                    dimension={dimension}
                    index={index++}
                    before={earlier.get(dimension.id)}
                  />
                ))}
            </ul>
          </div>
        ))}
        <div className="aspect-group behaviour">
          <h3>
            Comportamiento{" "}
            <span className="quiet">
              Requiere ejecutar el agente: no se puede juzgar solo leyendo
              archivos.
            </span>
          </h3>
          {behaviour?.status === "blocked" && (
            <p className="blocked-note">
              {behaviour.case_count} casos preparados, sin ejecutar:{" "}
              {behaviour.reason}
            </p>
          )}
          {behaviour ? (
            <ul className="pending-list">
              {behaviour.aspects.map((item) => (
                <li key={item.id}>
                  <strong>
                    {item.name}
                    {item.score !== null && (
                      <span className="gain"> {decimal(item.score)}</span>
                    )}
                  </strong>
                  <p className="quiet">
                    {item.status === "blocked"
                      ? readyCases(item.case_count)
                      : (item.reason ?? `${item.case_count} casos`)}
                  </p>
                  <p className="methods">{item.methods.join(" · ")}</p>
                  {item.cases.length > 0 && (
                    <details className="case-list">
                      <summary>Ver casos</summary>
                      <ul>
                        {item.cases.map((testCase) => (
                          <li key={testCase.id}>
                            <span className="quiet">{testCase.technique}:</span>{" "}
                            {testCase.title}
                            {testCase.trials
                              ? ` (${testCase.passed}/${testCase.trials})`
                              : ""}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <ul className="pending-list">
              {quality.requires_execution.map((item) => (
                <li key={item.id}>
                  <strong>{item.name}</strong>
                  <p className="quiet">{item.reason}</p>
                  {item.methods && (
                    <p className="methods">{item.methods.join(" · ")}</p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <section className="risk" aria-labelledby="risk-title">
        <h2 id="risk-title">Nivel de riesgo</h2>
        <p className="risk-level">
          <strong>{risk.level}</strong>
          {risk.max_level !== risk.level && <span> a {risk.max_level}</span>}
        </p>
        <p className="quiet">
          {risk.unknown_factors.length
            ? `Podría llegar a ${risk.max_level}: faltan datos de ${risk.unknown_factors.length} factor(es). Decláralos en agent.yaml para fijarlo.`
            : "Calculado con todos los factores declarados. A mayor riesgo, más exigente debe ser la auditoría."}
        </p>
        <ul className="risk-factors">
          {risk.factors.map((factor) => (
            <li
              key={factor.id}
              className={factor.points === null ? "is-unknown" : ""}
            >
              <span>{factor.label}</span>
              <span
                className="pips"
                aria-label={
                  factor.points === null
                    ? "sin datos"
                    : `${factor.points} de ${factor.max}`
                }
              >
                {Array.from({ length: factor.max }, (_, i) => (
                  <i
                    key={i}
                    className={
                      factor.points !== null && i < factor.points ? "on" : ""
                    }
                  />
                ))}
              </span>
              <span className="quiet">{factor.detail}</span>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
