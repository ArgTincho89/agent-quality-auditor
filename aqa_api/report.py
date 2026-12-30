"""Standalone HTML audit report in the product's visual language.

Every value that comes from stored run data goes through ``e()``; the page has no scripts.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
import html
import math
from typing import Any, Iterable

from aqa_core.audit import CREDENTIAL_PATTERN_DETECTOR_IDS


CHECK_LABELS = {
    "artifact_integrity": "Integridad (hash y tamaño)",
    "agent_manifest_profile": "Perfil desde manifiesto",
    "manifest_metadata_conflict": "Conflicto con metadatos",
    "manifest_reference_inventory": "Referencia del manifiesto",
    "tool_schema_json_object": "Esquema de herramienta",
    "json_syntax": "Sintaxis JSON",
    "yaml_syntax": "Sintaxis YAML",
    "markdown_non_empty": "Markdown con contenido",
    "credential_pattern_scan": "Patrones de credenciales",
    "content_format_not_assessed": "Formato de contenido",
}
OUTCOME_LABELS = {"passed": "Pasó", "failed": "Falló", "not_assessed": "Sin evaluar", "inconclusive": "Parcial"}
OUTCOME_TONES = {"passed": "pass", "failed": "fail", "not_assessed": "pending", "inconclusive": "pending"}
HYGIENE_TITLES = {
    "failed": "Requiere atención",
    "passed": "Sin hallazgos",
    "inconclusive": "Revisión parcial",
    "not_assessed": "Sin evaluar",
}
STAGE_LABELS = {
    "profile": "Perfil",
    "plan": "Plan",
    "deterministic_checks": "Verificaciones",
    "quality_scoring": "Puntaje de calidad",
    "behaviour": "Comportamiento",
    "report": "Reporte",
}
CRITERION_STATES = {
    "met": ("Cumple", "pass"),
    "partial": ("En parte", "pending"),
    "unmet": ("No cumple", "fail"),
    "unknown": ("Sin datos", "na"),
    "not_applicable": ("No aplica", "na"),
}
GROUPS = (
    ("definition", "Definición", "Qué es el agente y con qué trabaja."),
    ("control", "Control", "Qué lo mantiene seguro y bajo supervisión."),
    ("engineering", "Ingeniería", "Si se puede confiar en el paquete y mantenerlo."),
)


def e(value: object) -> str:
    return html.escape("—" if value is None or value == "" else str(value), quote=True)


def decimal(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def band(score: float) -> tuple[str, str]:
    if score >= 8.5:
        return "Sólido", "pass"
    if score >= 7:
        return "Aceptable", "pass"
    if score >= 5:
        return "Mejorable", "pending"
    return "Débil", "fail"


def _date(value: object) -> str:
    try:
        return datetime.fromisoformat(str(value)).strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return e(value)


def _items(values: Iterable[str]) -> str:
    return "".join(f"<li>{value}</li>" for value in values)


def _bar(score: float | None, tone: str) -> str:
    if score is None:
        return '<span class="track empty" aria-hidden="true"></span>'
    return (
        f'<span class="track" aria-hidden="true"><span class="fill t-{tone}" '
        f'style="width:{max(score * 10, 1.5):.1f}%"></span></span>'
    )


GAUGE_START, GAUGE_SWEEP, GAUGE_C = 135, 270, 120
GAUGE_BANDS = ((0, 5, "fail"), (5, 7, "pending"), (7, 8.5, "pass"), (8.5, 10, "pass"))


def _point(radius: float, value: float) -> tuple[float, float]:
    angle = math.radians(GAUGE_START + GAUGE_SWEEP * value / 10)
    return GAUGE_C + radius * math.cos(angle), GAUGE_C + radius * math.sin(angle)


def _arc(radius: float, start: float, end: float) -> str:
    x1, y1 = _point(radius, start)
    x2, y2 = _point(radius, end)
    large = 1 if GAUGE_SWEEP * (end - start) / 10 > 180 else 0
    return f"M {x1:.2f} {y1:.2f} A {radius} {radius} 0 {large} 1 {x2:.2f} {y2:.2f}"


def _gauge(score: float, label: str, tone: str) -> str:
    """The overall score as an instrument: band ring, 0–10 scale, value arc. Numbers only, no stored text."""
    bands = "".join(
        f'<path class="g-band t-{band_tone}" d="{_arc(88, start + 0.06, end - 0.06)}"/>'
        for start, end, band_tone in GAUGE_BANDS
    )
    ticks = []
    for step in range(21):
        value = step / 2
        major = step % 2 == 0
        x1, y1 = _point(72 if major else 76, value)
        x2, y2 = _point(82, value)
        ticks.append(f'<line class="g-tick{" major" if major else ""}" x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}"/>')
    scale = "".join(
        f'<text class="g-scale" x="{x:.2f}" y="{y:.2f}" text-anchor="middle" dominant-baseline="middle">{value}</text>'
        for value in (0, 5, 10)
        for x, y in [_point(60, value)]
    )
    tip_x, tip_y = _point(104, score)
    value_arc = _arc(104, 0, max(score, 0.05))
    return (
        f'<figure class="gauge t-{tone}" role="img" aria-label="Puntaje {decimal(score)} de 10: {e(label)}">'
        '<svg viewBox="0 0 240 240" aria-hidden="true">'
        f'{bands}{"".join(ticks)}{scale}'
        f'<path class="g-track" d="{_arc(104, 0, 10)}"/>'
        f'<path class="g-value" d="{value_arc}" pathLength="1"/>'
        f'<circle class="g-tip" cx="{tip_x:.2f}" cy="{tip_y:.2f}" r="5"/>'
        "</svg>"
        f'<figcaption><span class="gauge-number">{decimal(score)}</span><span class="gauge-of">de 10</span></figcaption>'
        "</figure>"
    )


def _hero(run: dict[str, Any], quality: dict[str, Any] | None) -> str:
    profile = run.get("profile") or {}
    name = profile.get("name") or run.get("package_id")
    head = f'<p class="agent">{e(name)} <span>versión {e(run.get("version"))}</span></p>'
    risk = (quality or {}).get("risk") or {}
    risk_text = e(risk.get("level")) + (
        f" a {e(risk.get('max_level'))}" if risk.get("max_level") and risk.get("max_level") != risk.get("level") else ""
    )
    meta = (
        '<dl class="meta">'
        f"<div><dt>Auditado</dt><dd>{_date(run.get('created_at'))}</dd></div>"
        f"<div><dt>Archivos</dt><dd>{len({c.get('artifact_path') for c in run.get('checks', [])})}</dd></div>"
        + (f"<div><dt>Riesgo</dt><dd>{risk_text}</dd></div>" if quality else "")
        + (
            f"<div><dt>Método</dt><dd class=\"mono\">{e(quality.get('method'))} {e(quality.get('method_version'))}</dd></div>"
            if quality else ""
        )
        + f"<div><dt>Ejecución</dt><dd class=\"mono\">{e(run.get('run_id'))}</dd></div>"
        + "</dl>"
    )
    if not quality or quality.get("overall", {}).get("score") is None:
        return (
            f'<header class="hero t-pending"><div>{head}<h1 class="verdict">Sin puntaje</h1>'
            '<p class="lede">Esta auditoría se hizo antes de que existiera el puntaje de calidad, o no hubo '
            "aspectos que se pudieran puntuar. Vuelve a auditar los archivos con una versión nueva para obtenerlo.</p>"
            f"{meta}</div></header>"
        )
    overall = quality["overall"]
    blocked = bool(quality.get("blockers"))
    tone = "fail" if blocked else band(overall["score"])[1]
    return (
        f'<header class="hero t-{tone}"><div>{head}'
        f'<h1 class="verdict">{e(overall.get("label"))}</h1>'
        f'<p class="lede">Promedio de {e(overall.get("scored_dimensions"))} aspectos que se pueden juzgar leyendo los '
        f'archivos. {len(quality.get("requires_execution", []))} aspectos de comportamiento quedan pendientes hasta '
        "ejecutar el agente.</p>"
        f"{meta}</div>{_gauge(overall['score'], overall.get('label') or '', tone)}</header>"
    )


def _scorecard(quality: dict[str, Any]) -> str:
    """Every aspect on one screen: the executive summary before the detail."""
    columns = []
    for group_id, title, _ in GROUPS:
        rows = "".join(
            f'<li class="s-{e(d.get("status"))}"><span>{e(d.get("name"))}</span>'
            + (
                f'<span class="mini t-{band(d["score"])[1]}"><i style="width:{d["score"] * 10:.0f}%"></i></span>'
                f'<b>{decimal(d["score"])}</b>'
                if d.get("score") is not None
                else '<span class="mini"></span><b class="quiet">—</b>'
            )
            + "</li>"
            for d in quality.get("dimensions", [])
            if d.get("group") == group_id
        )
        if rows:
            columns.append(f"<div><h3>{title}</h3><ul>{rows}</ul></div>")
    return f'<section class="scorecard"><h2>Resumen por aspecto</h2><div class="cols">{"".join(columns)}</div></section>'


def _blockers(quality: dict[str, Any]) -> str:
    blockers = quality.get("blockers") or []
    if not blockers:
        return ""
    items = _items(
        f"<strong>{e(b.get('title'))}</strong><p>{e(b.get('detail'))}</p>"
        + (f'<p class="mono">{e("  ".join(b.get("evidence", [])))}</p>' if b.get("evidence") else "")
        for b in blockers
    )
    return (
        '<section class="blockers"><h2>Bloqueos: hay que resolverlos antes de usar el agente</h2>'
        f"<ul>{items}</ul></section>"
    )


def _top_fixes(quality: dict[str, Any], limit: int = 5) -> str:
    scored = [d for d in quality.get("dimensions", []) if d.get("score") is not None]
    total = sum(d.get("weight", 1) for d in scored) or 1
    grouped: dict[str, list[Any]] = {}
    for d in scored:
        for r in d.get("recommendations", []):
            if r.get("gain"):
                entry = grouped.setdefault(r.get("text"), [0.0, []])
                entry[0] += r["gain"] * d.get("weight", 1) / total
                if d.get("name") not in entry[1]:
                    entry[1].append(d.get("name"))
    fixes = sorted(grouped.items(), key=lambda item: -item[1][0])[:limit]
    if not fixes:
        return ""
    rows = _items(
        f'<span class="gain">+{decimal(max(gain, 0.1))}</span><div><p>{e(text)}</p><p class="quiet">{e(", ".join(names))}</p></div>'
        for text, (gain, names) in fixes
    )
    return f'<section><h2>Lo que más sube el puntaje</h2><ol class="fixes top">{rows}</ol></section>'


def _aspect(dimension: dict[str, Any]) -> str:
    score = dimension.get("score")
    status = dimension.get("status")
    if score is not None:
        label, tone = band(score)
    else:
        label, tone = ("No aplica" if status == "not_applicable" else "Evidencia insuficiente"), "na"
    criteria = _items(
        f'<span class="pill t-{CRITERION_STATES.get(c.get("status"), ("", "na"))[1]}">'
        f'{e(CRITERION_STATES.get(c.get("status"), (c.get("status"), ""))[0])}</span>'
        f'<div><strong>{e(c.get("title"))}</strong><p>{e(c.get("justification"))}</p>'
        + (
            f'<p class="mono evidence">{"Revisado en: " if c.get("status") in ("unmet", "unknown") else ""}'
            f'{e("  ".join(c.get("evidence", [])))}</p>'
            if c.get("evidence") else ""
        )
        + f'</div><span class="conf">confianza {e(c.get("confidence"))}</span>'
        for c in dimension.get("criteria", [])
    )
    fixes = _items(
        f'<span class="gain">{"+" + decimal(r["gain"]) if r.get("gain") else "·"}</span><p>{e(r.get("text"))}</p>'
        for r in sorted(dimension.get("recommendations", []), key=lambda r: -(r.get("gain") or 0))
    )
    confidence = f'<span class="conf">confianza {e(dimension["confidence"])}</span>' if dimension.get("confidence") else ""
    return (
        f'<article class="aspect s-{e(status)}">'
        '<div class="aspect-head">'
        f'<div><h4>{e(dimension.get("name"))}</h4><p class="quiet">{e(dimension.get("description"))}</p></div>'
        f"{_bar(score, tone)}"
        f'<span class="num">{decimal(score) if score is not None else "—"}</span>'
        f'<span class="state t-{tone}">{e(label)}{confidence}</span>'
        "</div>"
        f'<p class="summary">{e(dimension.get("summary"))}</p>'
        + (f'<ul class="criteria">{criteria}</ul>' if criteria else "")
        + (f'<h5>Cómo mejorarlo</h5><ul class="fixes">{fixes}</ul>' if fixes else "")
        + "</article>"
    )


def _ready(count: int) -> str:
    return "1 caso listo" if count == 1 else f"{count} casos listos"


def _behaviour_items(behaviour: dict[str, Any]) -> str:
    def case_line(case: dict[str, Any]) -> str:
        result = f" ({case['passed']}/{case['trials']})" if case.get("trials") else ""
        return f'<span class="quiet">{e(case.get("technique"))}:</span> {e(case.get("title"))}{result}'

    return _items(
        f"<strong>{e(item.get('name'))}"
        + (f' <span class="gain">{decimal(item["score"])}</span>' if item.get("score") is not None else "")
        + "</strong>"
        + f'<p class="quiet">{e(_ready(item.get("case_count") or 0) if item.get("status") == "blocked" else item.get("reason") or str(item.get("case_count")) + " casos")}</p>'
        + f'<p class="methods">{e(" · ".join(item.get("methods", [])))}</p>'
        + (f'<ul class="cases">{_items(case_line(c) for c in item["cases"])}</ul>' if item.get("cases") else "")
        for item in behaviour.get("aspects", [])
    )


def _aspects(quality: dict[str, Any], behaviour: dict[str, Any] | None = None) -> str:
    groups = []
    for group_id, title, hint in GROUPS:
        dimensions = [d for d in quality.get("dimensions", []) if d.get("group") == group_id]
        if dimensions:
            groups.append(
                f'<div class="group"><h3>{title} <span class="quiet">{hint}</span></h3>'
                + "".join(_aspect(d) for d in dimensions)
                + "</div>"
            )
    pending = _items(
        f"<strong>{e(item.get('name'))}</strong><p class=\"quiet\">{e(item.get('reason'))}</p>"
        + (f'<p class="methods">{e(" · ".join(item["methods"]))}</p>' if item.get("methods") else "")
        for item in quality.get("requires_execution", [])
    )
    if behaviour:
        pending = _behaviour_items(behaviour)
    blocked_by = (
        f"{behaviour.get('case_count')} casos preparados, sin ejecutar: {behaviour.get('reason')}"
        if behaviour and behaviour.get("status") == "blocked" else None
    )
    return (
        '<section><h2>Calidad por aspecto</h2>'
        '<p class="quiet note">De 0 a 10. Las marcas de cada barra están en 5, 7 y 8,5: los cortes entre Débil, '
        "Mejorable, Aceptable y Sólido.</p>"
        + "".join(groups)
        + '<div class="group"><h3>Comportamiento <span class="quiet">Requiere ejecutar el agente: no se puede juzgar '
        'solo leyendo archivos.</span></h3>'
        + (f'<p class="blocked">{e(blocked_by)}</p>' if blocked_by else "")
        + f'<ul class="pending">{pending}</ul></div></section>'
    )


def _risk(quality: dict[str, Any]) -> str:
    risk = quality.get("risk") or {}
    rows = _items(
        f'<span>{e(f.get("label"))}</span><span class="pips">'
        + "".join(
            f'<i class="{"on" if f.get("points") is not None and i < f["points"] else ""}'
            f'{" unknown" if f.get("points") is None else ""}"></i>'
            for i in range(int(f.get("max") or 0))
        )
        + f'</span><span class="quiet">{e(f.get("detail"))}</span>'
        for f in risk.get("factors", [])
    )
    unknown = risk.get("unknown_factors") or []
    note = (
        f"Podría llegar a {e(risk.get('max_level'))}: faltan datos de {len(unknown)} factor(es). Decláralos en agent.yaml para fijarlo."
        if unknown else "Calculado con todos los factores declarados. A mayor riesgo, más exigente debe ser la auditoría."
    )
    upper = (
        f"<span> a {e(risk.get('max_level'))}</span>" if risk.get("max_level") not in (None, risk.get("level")) else ""
    )
    return (
        f'<section><h2>Nivel de riesgo</h2><p class="risk-level">{e(risk.get("level"))}{upper}</p>'
        f'<p class="quiet">{note}</p><ul class="factors">{rows}</ul></section>'
    )


def _pattern_evidence(check: dict[str, Any]) -> str:
    safe = []
    for finding in check.get("findings") or []:
        if not isinstance(finding, dict):
            continue
        detector, line = finding.get("detector_id"), finding.get("line_number")
        if isinstance(detector, str) and detector in CREDENTIAL_PATTERN_DETECTOR_IDS and type(line) is int and line > 0:
            safe.append(f"{e(detector)} (línea {line})")
    return f'<p class="mono">Coincidencias sin verificar: {", ".join(safe)}</p>' if safe else ""


def _hygiene(run: dict[str, Any]) -> str:
    checks = run.get("checks") or []
    reasons = {
        (plan.get("artifact_path"), candidate.get("check_id")): candidate.get("reason")
        for plan in run.get("plan") or []
        for candidate in plan.get("checks", [])
    }
    counts = Counter(check.get("outcome") for check in checks)
    outcome = run.get("overall_outcome")
    rows = "".join(
        "<tr>"
        f'<td class="mono">{e(c.get("reference_path") or c.get("artifact_path"))}</td>'
        f'<td>{e(CHECK_LABELS.get(c.get("check_id"), c.get("check_id")))}<br><span class="mono quiet">{e(c.get("check_id"))}</span></td>'
        f'<td><span class="pill t-{OUTCOME_TONES.get(c.get("outcome"), "na")}">{e(OUTCOME_LABELS.get(c.get("outcome"), c.get("outcome")))}</span>'
        f'<br><span class="mono quiet">{e(c.get("outcome"))} · {e(c.get("applicability"))}</span></td>'
        f'<td>{e(c.get("summary"))}'
        + (f'<p class="quiet">Aplicabilidad: {e(reasons[(c.get("artifact_path"), c.get("check_id"))])}</p>'
           if reasons.get((c.get("artifact_path"), c.get("check_id"))) else "")
        + _pattern_evidence(c)
        + (f'<p class="fail-text">{e(c["error"])}</p>' if c.get("error") else "")
        + "</td></tr>"
        for c in checks
    ) or '<tr><td colspan="4">No se planificaron verificaciones.</td></tr>'
    return (
        f'<section><h2>Higiene del paquete: <span class="t-{OUTCOME_TONES.get(outcome, "na")} tone">'
        f"{e(HYGIENE_TITLES.get(outcome, outcome))}</span></h2>"
        f'<p class="quiet">{counts["passed"]} pasaron · {counts["failed"]} fallaron · {counts["not_assessed"]} sin evaluar. '
        "Integridad, sintaxis, referencias del manifiesto y patrones de credenciales; ningún archivo se ejecuta.</p>"
        '<div class="table"><table><caption class="sr">Verificaciones por archivo</caption><thead><tr>'
        '<th scope="col">Archivo</th><th scope="col">Verificación</th><th scope="col">Resultado</th>'
        f'<th scope="col">Detalle</th></tr></thead><tbody>{rows}</tbody></table></div></section>'
    )


def _pipeline_and_profile(run: dict[str, Any]) -> str:
    stages = _items(
        f'<strong>{e(STAGE_LABELS.get(s.get("stage_id"), s.get("stage_id")))}</strong>'
        f'<p class="quiet">{e(s.get("summary"))}</p>'
        for s in run.get("pipeline") or []
    )
    profile = run.get("profile") or {}
    fields = [
        ("Propósito", profile.get("purpose")),
        ("Dominio", profile.get("domain")),
        ("Autonomía", profile.get("autonomy")),
        ("Framework", profile.get("framework")),
        ("Equipo", profile.get("team")),
        ("Herramientas declaradas", profile.get("tools_count")),
        ("Capacidades", ", ".join(profile.get("capabilities") or []) or None),
        ("Campos declarados", ", ".join(profile.get("declared_fields") or []) or None),
        ("Fuente del perfil", profile.get("source")),
        ("Manifiesto", profile.get("artifact_path")),
    ]
    rows = "".join(f"<div><dt>{label}</dt><dd>{e(value)}</dd></div>" for label, value in fields)
    return (
        '<div class="split">'
        f'<section><h2>Recorrido de la auditoría</h2><ol class="stages">{stages}</ol></section>'
        f'<section><h2>Perfil del agente</h2><dl class="profile">{rows}</dl></section>'
        "</div>"
    )


STYLE = """
:root{--bg:#0a0f16;--surface:#0f1620;--surface-2:#141e2a;--line:#1d2938;--line-strong:#2b3b4f;--text:#e9eef4;--dim:#a2b2c4;
--faint:#6f8196;--signal:#94d4fa;--pass:#55d0a3;--fail:#f07462;--pending:#e6b652;--na:#64768b;
--serif:"Instrument Serif","Iowan Old Style",Georgia,serif;--sans:"Instrument Sans","Segoe UI",system-ui,sans-serif;
--mono:"IBM Plex Mono",ui-monospace,"Cascadia Mono",monospace;color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(1100px 520px at 70% -12%,rgba(148,212,250,.075),transparent 62%),var(--bg);
color:var(--text);font:400 .97rem/1.6 var(--sans);-webkit-font-smoothing:antialiased}
main{max-width:1080px;margin:0 auto;padding:0 16px 4rem;display:grid;gap:clamp(2.8rem,6vw,4.2rem)}
h1,h2,h3,h4,h5,p{margin:0}
h2{font-family:var(--serif);font-weight:400;font-size:clamp(1.55rem,2.4vw,1.9rem);line-height:1.15;margin-bottom:1.1rem}
h3{font-size:.95rem;font-weight:600;margin:0 0 .7rem;display:flex;flex-wrap:wrap;gap:.2rem .7rem;align-items:baseline}
h3 .quiet{font-weight:400;font-size:.84rem}
.quiet{color:var(--dim)}
.mono{font-family:var(--mono);font-size:.82em;overflow-wrap:anywhere}
.t-pass{--tone:var(--pass)}.t-fail{--tone:var(--fail)}.t-pending{--tone:var(--pending)}.t-na{--tone:var(--faint)}
.brand{display:flex;justify-content:space-between;align-items:center;gap:1rem;flex-wrap:wrap;padding:1.35rem 0;border-bottom:1px solid var(--line)}
.brand p{display:flex;align-items:center;gap:.75rem}
.brand b{font-family:var(--serif);font-weight:400;font-size:1.5rem;line-height:1}
.brand small{display:block;color:var(--faint);font-size:.74rem}
.brand i{width:28px;height:28px;border-radius:50%;border:1.5px solid var(--signal);display:grid;place-items:center}
.brand i::after{content:"";width:5px;height:5px;border-radius:50%;background:var(--signal)}
.brand .stamp{font-size:.8rem;color:var(--faint)}
.hero{display:grid;gap:2rem;align-items:center}
@media(min-width:860px){.hero{grid-template-columns:minmax(0,1fr) minmax(280px,360px)}}
.agent{font-weight:600}.agent span{color:var(--dim);font-weight:400;margin-left:.45rem}
.verdict{margin-top:.5rem;font-family:var(--serif);font-weight:400;font-size:clamp(3.4rem,9vw,6.4rem);line-height:.95;letter-spacing:-.02em;color:var(--tone)}
.lede{margin-top:1.1rem;font-size:1.04rem;color:var(--dim);max-width:56ch}
.meta{display:flex;flex-wrap:wrap;gap:1rem 0;margin:2rem 0 0;border-top:1px solid var(--line);padding-top:1.2rem}
.meta>div{padding-right:1.6rem;margin-right:1.6rem;border-right:1px solid var(--line)}.meta>div:last-child{border:0}
.meta dt{font-size:.74rem;color:var(--faint)}.meta dd{margin:.2rem 0 0}
.gauge{position:relative;margin:0 auto;width:min(100%,360px);aspect-ratio:1}
.gauge svg{width:100%;height:100%;overflow:visible}
.gauge path{fill:none;stroke-linecap:round}
.g-band{stroke:var(--tone);stroke-width:2;opacity:.45}
.g-tick{stroke:var(--line-strong);stroke-width:1}.g-tick.major{stroke:var(--faint);stroke-width:1.4}
.g-scale{fill:var(--faint);font-family:var(--mono);font-size:8px}
.g-track{stroke:var(--line);stroke-width:7}
.g-value{stroke:var(--tone);stroke-width:7;stroke-dasharray:1;stroke-dashoffset:0;filter:drop-shadow(0 0 6px var(--tone));animation:fill 1.4s cubic-bezier(.16,1,.3,1) .2s both}
.g-tip{fill:var(--bg);stroke:var(--tone);stroke-width:2.5}
@keyframes fill{from{stroke-dashoffset:1}}
.gauge figcaption{position:absolute;inset:0;display:grid;place-content:center;justify-items:center;gap:.1rem}
.gauge-number{font-family:var(--serif);font-size:clamp(3.8rem,9vw,5.6rem);line-height:.9}
.gauge-of{font-size:.8rem;color:var(--faint)}
.scorecard .cols{display:grid;gap:1.5rem 2rem}
@media(min-width:860px){.scorecard .cols{grid-template-columns:repeat(3,minmax(0,1fr))}}
.scorecard ul{border-top:1px solid var(--line-strong)}
.scorecard li{display:grid;grid-template-columns:minmax(0,1fr) 3.4rem 2.4rem;gap:.7rem;align-items:center;padding:.5rem 0;border-bottom:1px solid var(--line);font-size:.88rem}
.scorecard b{font-family:var(--serif);font-weight:400;font-size:1.3rem;text-align:right;line-height:1}
.mini{position:relative;height:4px;border-radius:2px;background:var(--line)}
.mini i{position:absolute;inset:0 auto 0 0;border-radius:2px;background:var(--tone)}
.scorecard .s-not_applicable span{opacity:.5}
.blockers{padding:1.4rem 1.6rem;border:1px solid color-mix(in srgb,var(--fail) 55%,transparent);border-radius:14px;
background:color-mix(in srgb,var(--fail) 7%,transparent)}
.blockers h2{color:var(--fail)}.blockers ul{display:grid;gap:.8rem}
ol,ul{list-style:none;padding:0;margin:0}
.fixes{display:grid;gap:.55rem}
.fixes li{display:grid;grid-template-columns:3.6rem minmax(0,1fr);gap:.8rem;align-items:baseline;font-size:.92rem}
.fixes.top{gap:0;border-top:1px solid var(--line)}
.fixes.top li{grid-template-columns:5rem minmax(0,1fr);gap:1rem;padding:.85rem 0;border-bottom:1px solid var(--line)}
.fixes.top .gain{font-family:var(--serif);font-weight:400;font-size:1.6rem;line-height:1}.fixes.top .quiet{font-size:.8rem;margin-top:.15rem}
.gain{font-family:var(--mono);font-weight:500;color:var(--signal)}
.note{font-size:.87rem;margin:-.4rem 0 1.8rem}
.group+.group{margin-top:2.4rem}
.aspect{border-top:1px solid var(--line);padding:1rem .2rem 1.2rem;break-inside:avoid}
.group .aspect:first-of-type{border-top-color:var(--line-strong)}
.group .aspect:last-of-type{border-bottom:1px solid var(--line)}
.aspect-head{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(120px,1fr) 4rem 10.5rem;gap:1.3rem;align-items:center}
.aspect h4{font-size:.98rem;font-weight:600}.aspect-head .quiet{font-size:.8rem}
.track{position:relative;height:6px;border-radius:3px;background:
linear-gradient(90deg,transparent calc(50% - 1px),var(--bg) calc(50% - 1px) calc(50% + 1px),transparent calc(50% + 1px)),
linear-gradient(90deg,transparent calc(70% - 1px),var(--bg) calc(70% - 1px) calc(70% + 1px),transparent calc(70% + 1px)),
linear-gradient(90deg,transparent calc(85% - 1px),var(--bg) calc(85% - 1px) calc(85% + 1px),transparent calc(85% + 1px)),var(--line)}
.track.empty{background:repeating-linear-gradient(135deg,var(--line) 0 4px,transparent 4px 8px)}
.fill{position:absolute;inset:0 auto 0 0;border-radius:3px;background:var(--tone)}
.num{font-family:var(--serif);font-size:1.7rem;line-height:1;text-align:right}
.state{display:grid;font-size:.86rem;font-weight:600;color:var(--tone)}
.conf{font-size:.74rem;font-weight:400;color:var(--faint)}
.s-not_applicable h4,.s-not_applicable .num{opacity:.5}
.summary{margin:.8rem 0 .6rem;color:var(--dim);font-size:.9rem;max-width:90ch}
.criteria{display:grid;gap:.65rem;margin:.6rem 0 .4rem}
.criteria li{display:grid;grid-template-columns:6.4rem minmax(0,1fr) auto;gap:.9rem;align-items:baseline}
.criteria p{font-size:.85rem;color:var(--dim)}.criteria strong{font-size:.92rem;font-weight:600}
.evidence{color:var(--signal);white-space:pre-wrap}
.pill{justify-self:start;padding:.04rem .55rem;border:1px solid color-mix(in srgb,var(--tone) 70%,transparent);border-radius:999px;font-size:.72rem;color:var(--tone);white-space:nowrap}
h5{margin:.9rem 0 .45rem;font-size:.86rem;font-weight:600}
.pending{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,250px),1fr));gap:.7rem}
.pending>li{padding:.9rem 1rem;border:1px dashed color-mix(in srgb,var(--pending) 45%,transparent);border-radius:12px;break-inside:avoid}
.pending strong{font-weight:600}.pending .quiet{font-size:.8rem}
.methods{font-size:.76rem;color:var(--faint);margin-top:.4rem}
.blocked{color:var(--pending);font-size:.88rem;margin:-.2rem 0 1rem}
.cases{margin-top:.5rem;font-size:.78rem;display:grid;gap:.2rem;border-top:1px solid var(--line);padding-top:.5rem}
.risk-level{font-family:var(--serif);font-size:3.4rem;line-height:1;margin-bottom:.6rem}
.risk-level span{font-size:1.5rem;color:var(--dim)}
.factors{margin-top:1.3rem;display:grid;max-width:760px;border-top:1px solid var(--line)}
.factors li{display:grid;grid-template-columns:12rem auto minmax(0,1fr);gap:1rem;align-items:center;font-size:.88rem;padding:.5rem 0;border-bottom:1px solid var(--line)}
.pips{display:flex;gap:3px}.pips i{width:16px;height:6px;border-radius:2px;background:var(--line)}
.pips i.on{background:var(--signal)}.pips i.unknown{background:repeating-linear-gradient(135deg,var(--line-strong) 0 2px,transparent 2px 4px)}
.tone{color:var(--tone)}
.table{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:.86rem}
th{text-align:left;font-weight:600;color:var(--faint);font-size:.78rem;padding:.5rem .6rem;border-bottom:1px solid var(--line-strong)}
td{padding:.65rem .6rem;border-bottom:1px solid var(--line);vertical-align:top}
td p{margin-top:.25rem;font-size:.8rem}
.fail-text{color:var(--fail)}
.split{display:grid;gap:2.5rem}
@media(min-width:880px){.split{grid-template-columns:1fr 1fr}}
.stages{counter-reset:s;display:grid;gap:.8rem}
.stages li{counter-increment:s;display:grid;grid-template-columns:2.2rem 1fr;column-gap:.6rem}
.stages li::before{content:counter(s);grid-row:span 2;width:1.8rem;height:1.8rem;border-radius:50%;border:1px solid var(--signal);
color:var(--signal);display:grid;place-items:center;font-family:var(--mono);font-size:.74rem}
.stages strong{font-weight:600}.stages .quiet{font-size:.85rem}
.profile{margin:0;display:grid;border-top:1px solid var(--line)}
.profile div{display:grid;grid-template-columns:9.5rem minmax(0,1fr);gap:1rem;padding:.5rem 0;border-bottom:1px solid var(--line)}
.profile dt{font-size:.8rem;color:var(--faint)}.profile dd{margin:0;font-size:.9rem;overflow-wrap:anywhere}
.limits{border-top:1px solid var(--line);padding-top:1.5rem;font-size:.84rem;color:var(--dim);display:grid;gap:.4rem;max-width:80ch}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
@media(max-width:760px){
.aspect-head{grid-template-columns:minmax(0,1fr) auto;gap:.5rem 1rem}
.aspect-head .track{grid-column:1/-1;grid-row:2}.aspect-head .state{grid-column:1/-1;display:flex;gap:.6rem;align-items:baseline}
.criteria li{grid-template-columns:minmax(0,1fr) auto}.criteria .pill{grid-column:1/-1}
.factors li{grid-template-columns:minmax(0,1fr) auto}.factors .quiet{grid-column:1/-1}
.meta>div{border:0;margin-right:0}.profile div{grid-template-columns:1fr;gap:.1rem}}
@media(prefers-reduced-motion:reduce){.g-value{animation:none}}
@media print{
:root{--bg:#fff;--surface:#f5f7fa;--line:#dfe6ee;--line-strong:#c3cfdc;--text:#0d1824;--dim:#4a5d72;--faint:#6b7d90;
--signal:#1d6e9e;--pass:#13805a;--fail:#c0402c;--pending:#9a6700;color-scheme:light}
body{background:#fff;font-size:10.5pt}main{gap:2.2rem}.g-value{animation:none;filter:none}
section{break-inside:auto}h2{break-after:avoid}.hero{grid-template-columns:1fr 260px}}
"""


def render_audit_report(run: dict[str, Any]) -> str:
    """Render a self-contained report page; escape every value sourced from stored data."""
    quality = run.get("quality") if isinstance(run.get("quality"), dict) else None
    title = f"Reporte AQA de {(run.get('profile') or {}).get('name') or run.get('package_id')} {run.get('version')}"
    limitations = (quality or {}).get("limitations") or []
    limitations = [
        *limitations,
        "AQA no ejecuta el código del agente. Solo envía contenido a un proveedor LLM si se autoriza en cada auditoría.",
        "Sin pruebas de comportamiento ejecutadas, un buen puntaje estático no certifica cómo se comporta el agente.",
    ]
    body = (
        '<header class="brand"><p><i></i><span><b>AQA</b><small>Reporte de auditoría de agente</small></span></p>'
        f'<span class="stamp">{_date(run.get("created_at"))}</span></header>'
        + _hero(run, quality)
        + (
            _blockers(quality) + _scorecard(quality) + _top_fixes(quality)
            + _aspects(quality, run.get("behaviour")) + _risk(quality)
            if quality else ""
        )
        + _hygiene(run)
        + _pipeline_and_profile(run)
        + f'<ul class="limits">{_items(e(item) for item in limitations)}</ul>'
    )
    return (
        '<!doctype html><html lang="es"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{e(title)}</title>"
        '<link rel="preconnect" href="https://fonts.googleapis.com">'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Instrument+Sans:wdth,wght@75..100,400..700&family=Instrument+Serif:ital@0;1&family=IBM+Plex+Mono:wght@400;500&display=swap">'
        f"<style>{STYLE}</style></head><body><main>{body}</main></body></html>"
    )
