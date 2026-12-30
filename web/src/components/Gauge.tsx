import { useEffect, useState } from "react";
import { decimal } from "./QualityView";

const START = 135; // degrees, SVG coordinates (clockwise from +x): the dial opens at the bottom
const SWEEP = 270;
const C = 120;
const BANDS: [number, number, string][] = [
  [0, 5, "failed"],
  [5, 7, "pending"],
  [7, 8.5, "passed"],
  [8.5, 10, "passed"],
];

function point(radius: number, value: number): [number, number] {
  const angle = ((START + (SWEEP * value) / 10) * Math.PI) / 180;
  return [C + radius * Math.cos(angle), C + radius * Math.sin(angle)];
}

function arc(radius: number, from: number, to: number): string {
  const [x1, y1] = point(radius, from);
  const [x2, y2] = point(radius, to);
  const large = (SWEEP * (to - from)) / 10 > 180 ? 1 : 0;
  return `M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${radius} ${radius} 0 ${large} 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`;
}

const reduced = () =>
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Counts up to the score once, in step with the arc filling. */
function useCountUp(target: number, animate: boolean): number {
  const [value, setValue] = useState(animate && !reduced() ? 0 : target);
  useEffect(() => {
    if (!animate || reduced()) return setValue(target);
    let frame = 0;
    const started = performance.now();
    const tick = (now: number) => {
      const t = Math.min((now - started - 350) / 1400, 1);
      setValue(t <= 0 ? 0 : target * (1 - Math.pow(1 - t, 3)));
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [target, animate]);
  return value;
}

/** The overall score as a measuring instrument: band ring, 0–10 scale and the reading. */
export function Gauge({
  score,
  label,
  tone,
  animate,
}: {
  score: number;
  label: string;
  tone: string;
  animate: boolean;
}) {
  const shown = useCountUp(score, animate);
  const [tipX, tipY] = point(104, score);
  const ticks = Array.from({ length: 21 }, (_, i) => i / 2);
  return (
    <figure
      className={`gauge tone-${tone}${animate ? " is-animated" : ""}`}
      role="img"
      aria-label={`Puntaje ${decimal(score)} de 10: ${label}`}
    >
      <svg viewBox="0 0 240 240" aria-hidden="true">
        <defs>
          <filter id="gauge-glow" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="5" />
          </filter>
        </defs>
        {BANDS.map(([from, to, band]) => (
          <path
            key={from}
            className={`gauge-band tone-${band}`}
            d={arc(88, from + 0.06, to - 0.06)}
          />
        ))}
        {ticks.map((value) => {
          const major = Number.isInteger(value);
          const [x1, y1] = point(major ? 72 : 76, value);
          const [x2, y2] = point(82, value);
          return (
            <line
              key={value}
              className={major ? "gauge-tick is-major" : "gauge-tick"}
              x1={x1}
              y1={y1}
              x2={x2}
              y2={y2}
            />
          );
        })}
        {[0, 5, 10].map((value) => {
          const [x, y] = point(60, value);
          return (
            <text
              key={value}
              className="gauge-scale"
              x={x}
              y={y}
              textAnchor="middle"
              dominantBaseline="middle"
            >
              {value}
            </text>
          );
        })}
        <path className="gauge-track" d={arc(104, 0, 10)} />
        <path
          className="gauge-glow"
          d={arc(104, 0, score)}
          pathLength={1}
          filter="url(#gauge-glow)"
        />
        <path className="gauge-value" d={arc(104, 0, score)} pathLength={1} />
        <circle className="gauge-tip" cx={tipX} cy={tipY} r="5" />
      </svg>
      <figcaption className="gauge-reading">
        <span className="gauge-number">{decimal(shown)}</span>
        <span className="gauge-of">de 10</span>
      </figcaption>
    </figure>
  );
}
