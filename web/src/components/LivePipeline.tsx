import { useEffect, useMemo, useState, type CSSProperties } from "react";
import type { LiveEvent, QualityDimension, Run } from "../api";
import { band, decimal, readyCases } from "./QualityView";

type NodeState = "pending" | "active" | "done";

interface PipelineNode {
  id: string;
  title: string;
  state: NodeState;
  /** 0–10 fills the ring; null leaves it as a plain dial. */
  score: number | null;
  value: string;
  unit: string;
  tone: string;
  bullets: string[];
}

interface Lane {
  id: string;
  title: string;
  nodes: PipelineNode[];
}

const LANES: { id: string; title: string }[] = [
  { id: "prep", title: "Preparación" },
  { id: "definition", title: "Definición" },
  { id: "control", title: "Control" },
  { id: "engineering", title: "Ingeniería" },
  { id: "behaviour", title: "Comportamiento: requiere ejecutar el agente" },
  { id: "close", title: "Cierre" },
];

const STAGE_TITLES: Record<string, string> = {
  ingest: "Recepción",
  checks: "Verificaciones",
  profile: "Perfil",
};

// Results arrive in milliseconds; each node is revealed in order so every step can be read.
const STEP_MS = window.matchMedia("(prefers-reduced-motion: reduce)").matches
  ? 40
  : 420;
const HANDOFF_MS = 1600;

const pending = (id: string, title: string): PipelineNode => ({
  id,
  title,
  state: "pending",
  score: null,
  value: "",
  unit: "",
  tone: "na",
  bullets: [],
});

function aspectBullets(aspect: QualityDimension): string[] {
  if (aspect.status === "not_applicable") return [aspect.summary];
  if (aspect.status === "insufficient_evidence")
    return [
      "Evidencia insuficiente",
      ...aspect.criteria
        .filter((c) => c.status === "unknown")
        .slice(0, 2)
        .map((c) => `? ${c.title}`),
    ];
  const order = { unmet: 0, partial: 1, met: 2 } as Record<string, number>;
  const mark = { unmet: "✗", partial: "◐", met: "✓" } as Record<string, string>;
  return aspect.criteria
    .filter((c) => c.status in order)
    .sort((a, b) => order[a.status] - order[b.status] || b.weight - a.weight)
    .slice(0, 3)
    .map((c) => `${mark[c.status]} ${c.title}`);
}

function applyEvent(node: PipelineNode, event: LiveEvent): PipelineNode {
  switch (event.type) {
    case "stage":
      return {
        ...node,
        state: "done",
        value: event.value,
        unit: event.unit,
        tone: "scan",
        bullets: event.bullets,
      };
    case "aspect": {
      const { aspect } = event;
      const scored = aspect.score !== null;
      return {
        ...node,
        state: "done",
        score: aspect.score,
        value: scored
          ? decimal(aspect.score!)
          : aspect.status === "not_applicable"
            ? "n/a"
            : "?",
        unit: scored
          ? band(aspect.score!).label
          : aspect.status === "not_applicable"
            ? "no aplica"
            : "sin datos",
        tone: scored ? band(aspect.score!).tone : "na",
        bullets: aspectBullets(aspect),
      };
    }
    case "behaviour": {
      const bullets = event.bullets.map((bullet) => `· ${bullet}`);
      if (event.status === "blocked")
        return {
          ...node,
          state: "done",
          value: event.case_count ? String(event.case_count) : "—",
          unit: event.case_count
            ? readyCases(event.case_count).replace(/^\d+ /, "")
            : "sin casos",
          tone: "blocked",
          bullets: [...bullets, "Sin ejecutar: falta conectar un LLM"],
        };
      if (event.score !== null)
        return {
          ...node,
          state: "done",
          score: event.score,
          value: decimal(event.score),
          unit: band(event.score).label,
          tone: band(event.score).tone,
          bullets,
        };
      return {
        ...node,
        state: "done",
        value: event.status === "measured" ? "✓" : "?",
        unit: event.status === "measured" ? "medido" : "sin veredicto",
        tone: "na",
        bullets: [...bullets, event.reason ?? ""],
      };
    }
    case "risk":
      return {
        ...node,
        state: "done",
        value: event.risk.level,
        unit:
          event.risk.max_level !== event.risk.level
            ? `hasta ${event.risk.max_level}`
            : "riesgo",
        tone: event.blockers.length ? "failed" : "scan",
        bullets: [
          ...(event.blockers.length
            ? [`✗ ${event.blockers.length} bloqueo(s)`]
            : ["✓ Sin bloqueos"]),
          ...event.risk.factors
            .filter((f) => f.points)
            .sort((a, b) => (b.points ?? 0) - (a.points ?? 0))
            .slice(0, 2)
            .map((f) => `${f.label}: ${f.detail}`),
          ...(event.risk.unknown_factors.length
            ? [`? ${event.risk.unknown_factors.length} factor(es) sin declarar`]
            : []),
        ],
      };
    case "run": {
      const quality = event.run.quality;
      const score = quality?.overall.score ?? null;
      return {
        ...node,
        state: "done",
        score,
        value: score === null ? "—" : decimal(score),
        unit: quality?.overall.label ?? "",
        tone: quality?.blockers.length
          ? "failed"
          : score === null
            ? "na"
            : band(score).tone,
        bullets: [
          `${quality?.overall.scored_dimensions ?? 0} aspectos puntuados`,
          "Reporte listo",
        ],
      };
    }
    default:
      return node;
  }
}

function buildLanes(
  plan: Extract<LiveEvent, { type: "plan" }> | undefined,
  shown: LiveEvent[],
  finished: boolean,
): Lane[] {
  const nodes = new Map<string, PipelineNode>();
  for (const id of ["ingest", "checks", "profile"])
    nodes.set(id, pending(id, STAGE_TITLES[id]));
  plan?.aspects.forEach((aspect) =>
    nodes.set(aspect.id, pending(aspect.id, aspect.name)),
  );
  plan?.behaviour.forEach((item) =>
    nodes.set(`b:${item.id}`, pending(`b:${item.id}`, item.name)),
  );
  nodes.set("risk", pending("risk", "Riesgo y bloqueos"));
  nodes.set("verdict", pending("verdict", "Veredicto"));

  for (const event of shown) {
    const id =
      event.type === "stage"
        ? event.id
        : event.type === "aspect"
          ? event.aspect.id
          : event.type === "behaviour"
            ? `b:${event.id}`
            : event.type === "risk"
              ? "risk"
              : event.type === "run"
                ? "verdict"
                : null;
    if (id && nodes.has(id)) nodes.set(id, applyEvent(nodes.get(id)!, event));
  }
  // The first node still waiting is the one being examined.
  if (!finished) {
    const next = [...nodes.values()].find((node) => node.state === "pending");
    if (next) nodes.set(next.id, { ...next, state: "active" });
  }

  const ids: Record<string, string[]> = {
    prep: ["ingest", "checks", "profile"],
    definition:
      plan?.aspects.filter((a) => a.group === "definition").map((a) => a.id) ??
      [],
    control:
      plan?.aspects.filter((a) => a.group === "control").map((a) => a.id) ?? [],
    engineering:
      plan?.aspects.filter((a) => a.group === "engineering").map((a) => a.id) ??
      [],
    behaviour: plan?.behaviour.map((item) => `b:${item.id}`) ?? [],
    close: ["risk", "verdict"],
  };
  return LANES.map((l) => ({
    ...l,
    nodes: ids[l.id].map((id) => nodes.get(id)!),
  })).filter((l) => l.nodes.length);
}

// A fine inner scale, one tick per tenth of the ring.
const TICKS = Array.from({ length: 40 }, (_, i) => {
  const angle = (i / 40) * 2 * Math.PI;
  const inner = i % 4 === 0 ? 25 : 27;
  return [
    40 + inner * Math.cos(angle),
    40 + inner * Math.sin(angle),
    40 + 29 * Math.cos(angle),
    40 + 29 * Math.sin(angle),
  ];
});

function Dial({ node }: { node: PipelineNode }) {
  const radius = 34;
  const circumference = 2 * Math.PI * radius;
  const fraction =
    node.state === "active"
      ? 0.22
      : node.score === null
        ? node.state === "done"
          ? 1
          : 0
        : node.score / 10;
  return (
    <div className="dial" aria-hidden="true">
      <svg viewBox="0 0 80 80">
        {TICKS.map(([x1, y1, x2, y2], index) => (
          <line
            key={index}
            className="dial-tick"
            x1={x1}
            y1={y1}
            x2={x2}
            y2={y2}
          />
        ))}
        <circle className="dial-track" cx="40" cy="40" r={radius} />
        <circle
          className="dial-arc"
          cx="40"
          cy="40"
          r={radius}
          strokeDasharray={circumference}
          strokeDashoffset={circumference * (1 - fraction)}
        />
      </svg>
      <span className="dial-value">
        {node.state === "done" ? node.value : ""}
      </span>
    </div>
  );
}

export function LivePipeline({
  agent,
  version,
  events,
  onDone,
}: {
  agent: string;
  version: string;
  events: LiveEvent[];
  onDone: (run: Run) => void;
}) {
  const plan = events.find(
    (event): event is Extract<LiveEvent, { type: "plan" }> =>
      event.type === "plan",
  );
  // Case progress is shown as status text, not as a node, so it never waits in the reveal queue.
  const steps = useMemo(
    () =>
      events.filter((event) => event.type !== "plan" && event.type !== "case"),
    [events],
  );
  const running = [...events]
    .reverse()
    .find(
      (event): event is Extract<LiveEvent, { type: "case" }> =>
        event.type === "case",
    );
  const [shown, setShown] = useState(0);

  useEffect(() => {
    if (shown >= steps.length) return;
    const timer = setTimeout(() => setShown((count) => count + 1), STEP_MS);
    return () => clearTimeout(timer);
  }, [shown, steps.length]);

  const revealed = steps.slice(0, shown);
  const last = revealed[revealed.length - 1];
  const finished = last?.type === "run";

  useEffect(() => {
    if (!finished) return;
    const timer = setTimeout(
      () => onDone((last as Extract<LiveEvent, { type: "run" }>).run),
      HANDOFF_MS,
    );
    return () => clearTimeout(timer);
  }, [finished]);

  const lanes = buildLanes(plan, revealed, finished);
  const all = lanes.flatMap((l) => l.nodes);
  const done = all.filter((node) => node.state === "done").length;
  const current = all.find((node) => node.state === "active");

  return (
    <section className="live" aria-labelledby="live-title">
      <header className="live-head">
        <p className="verdict-agent">
          {agent} <span>versión {version}</span>
        </p>
        <h1 id="live-title" className="display display-small">
          {finished ? "Auditoría completa" : "Auditando el agente"}
        </h1>
        <p className="live-status" aria-live="polite">
          {finished
            ? "Abriendo el veredicto y el reporte…"
            : current?.id.startsWith("b:") &&
                running &&
                running.index < running.total
              ? `Ejecutando caso ${running.index} de ${running.total}: ${running.title}`
              : current
                ? `Examinando: ${current.title}`
                : "Recibiendo archivos…"}
        </p>
        <div
          className="live-progress"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={all.length}
          aria-valuenow={done}
        >
          <span
            style={
              { "--p": all.length ? done / all.length : 0 } as CSSProperties
            }
          />
        </div>
        <p className="quiet live-count">
          {done} de {all.length} pasos
        </p>
      </header>

      {lanes.map((lane) => (
        <div key={lane.id} className="lane">
          <h2>{lane.title}</h2>
          <ol className="lane-nodes">
            {lane.nodes.map((node) => (
              <li
                key={node.id}
                className={`node is-${node.state} tone-${node.tone}`}
              >
                <Dial node={node} />
                <p className="node-title">{node.title}</p>
                {node.state === "done" && (
                  <>
                    <p className="node-unit">{node.unit}</p>
                    <ul className="node-bullets">
                      {node.bullets.map((bullet, index) => (
                        <li key={index}>{bullet}</li>
                      ))}
                    </ul>
                  </>
                )}
              </li>
            ))}
          </ol>
        </div>
      ))}
    </section>
  );
}
