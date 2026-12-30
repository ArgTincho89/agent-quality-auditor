import type { CheckResult, Outcome } from "./api";

export const CHECK_LABELS: Record<string, string> = {
  artifact_integrity: "Integridad (hash y tamaño)",
  agent_manifest_profile: "Perfil desde manifiesto",
  manifest_metadata_conflict: "Conflicto con metadatos",
  manifest_reference_inventory: "Referencia del manifiesto",
  tool_schema_json_object: "Esquema de herramienta",
  json_syntax: "Sintaxis JSON",
  yaml_syntax: "Sintaxis YAML",
  markdown_non_empty: "Markdown con contenido",
  credential_pattern_scan: "Patrones de credenciales",
  content_format_not_assessed: "Formato de contenido",
};

/** Plain-language meaning of a failed check; the server's own text stays visible as detail. */
export const FAILURE_MEANING: Record<string, string> = {
  artifact_integrity:
    "El archivo guardado no coincide con su hash o su tamaño.",
  agent_manifest_profile: "No se pudo leer el manifiesto del agente.",
  manifest_metadata_conflict:
    "El manifiesto contradice los metadatos registrados.",
  manifest_reference_inventory:
    "El manifiesto cita este archivo, pero no está en el paquete.",
  tool_schema_json_object:
    "La definición de la herramienta no es un objeto JSON válido.",
  json_syntax: "El JSON está mal formado.",
  yaml_syntax:
    "El YAML está mal formado, tiene varios documentos o usa etiquetas no permitidas.",
  markdown_non_empty: "El archivo está vacío.",
  credential_pattern_scan:
    "Hay texto con forma de credencial. Puede ser un ejemplo; revísalo antes de publicar el agente.",
};

export const checkLabel = (id: string) => CHECK_LABELS[id] ?? id;

/** Four honest buckets: a skipped check is never shown as passed. */
export type Bucket = "passed" | "failed" | "pending" | "na";

export function bucketOf(
  check: Pick<CheckResult, "outcome" | "applicability">,
): Bucket {
  if (check.outcome === "passed") return "passed";
  if (check.outcome === "failed") return "failed";
  return check.applicability === "inapplicable" ? "na" : "pending";
}

export const BUCKETS: { id: Bucket; label: string }[] = [
  { id: "passed", label: "Pasaron" },
  { id: "failed", label: "Fallaron" },
  { id: "pending", label: "Sin evaluar" },
  { id: "na", label: "No aplica" },
];

export const VERDICTS: Record<Outcome, { title: string; tone: Bucket }> = {
  failed: { title: "Requiere atención", tone: "failed" },
  passed: { title: "Sin hallazgos", tone: "passed" },
  inconclusive: { title: "Revisión parcial", tone: "pending" },
  not_assessed: { title: "Sin evaluar", tone: "pending" },
};

export const STAGES: Record<string, string> = {
  profile: "Perfil",
  plan: "Plan",
  deterministic_checks: "Verificaciones",
  quality_scoring: "Puntaje de calidad",
  behaviour: "Comportamiento",
  report: "Reporte",
};

export const KINDS: Record<string, string> = {
  agent_manifest: "manifiesto",
  skill: "skill",
  prompt: "prompt",
  documentation: "documento",
  tool_schema: "herramienta",
  configuration: "configuración",
  file: "archivo",
};

export function formatBytes(bytes: number | undefined): string {
  if (bytes === undefined) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function formatDate(iso: string | null): string {
  if (!iso) return "";
  // SQLite drops the timezone; the server stores UTC.
  const date = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
  return date.toLocaleString("es", { dateStyle: "medium", timeStyle: "short" });
}

export function countBuckets(checks: CheckResult[]): Record<Bucket, number> {
  const counts: Record<Bucket, number> = {
    passed: 0,
    failed: 0,
    pending: 0,
    na: 0,
  };
  for (const check of checks) counts[bucketOf(check)] += 1;
  return counts;
}
