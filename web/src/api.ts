export type Outcome = "passed" | "failed" | "inconclusive" | "not_assessed";

export interface CheckResult {
  artifact_path: string;
  artifact_sha256: string | null;
  check_id: string;
  applicability: "applicable" | "inapplicable" | "undetermined";
  execution_status: string;
  outcome: Outcome;
  evidence_mode: string;
  summary: string;
  error?: string;
  reference_family?: string;
  reference_path?: string;
  findings?: { detector_id: string; line_number: number }[];
}

export interface Profile {
  name: string | null;
  version: string | null;
  team: string | null;
  purpose: string | null;
  framework: string | null;
  autonomy: string | null;
  domain: string | null;
  capabilities: string[] | null;
  tools_count: number | null;
  declared_fields: string[];
  source: string;
  status: string;
  artifact_path: string | null;
  metadata_conflicts: string[];
}

export type Confidence = "alta" | "media" | "baja";

export interface QualityCriterion {
  id: string;
  title: string;
  status: "met" | "partial" | "unmet" | "unknown" | "not_applicable";
  value: number | null;
  weight: number;
  justification: string;
  recommendation: string | null;
  evidence: string[];
  confidence: Confidence;
}

export interface Recommendation {
  criterion_id: string;
  text: string;
  gain: number | null;
  impact: "alto" | "medio" | "bajo";
}

export interface QualityDimension {
  id: string;
  name: string;
  description: string;
  group: "definition" | "control" | "engineering";
  weight: number;
  status: "scored" | "insufficient_evidence" | "not_applicable";
  score: number | null;
  confidence: Confidence | null;
  coverage: number;
  summary: string;
  criteria: QualityCriterion[];
  recommendations: Recommendation[];
}

export interface Quality {
  method: string;
  method_version: string;
  overall: {
    score: number | null;
    level: string;
    label: string;
    scored_dimensions: number;
    total_dimensions: number;
  };
  blockers: { id: string; title: string; detail: string; evidence: string[] }[];
  risk: {
    level: string;
    max_level: string;
    score: number;
    unknown_factors: string[];
    factors: {
      id: string;
      label: string;
      points: number | null;
      max: number;
      detail: string;
    }[];
  };
  dimensions: QualityDimension[];
  requires_execution: {
    id: string;
    name: string;
    reason: string;
    methods?: string[];
  }[];
  limitations?: string[];
}

export interface BehaviourAspect {
  id: string;
  name: string;
  status:
    | "blocked"
    | "scored"
    | "insufficient_evidence"
    | "not_applicable"
    | "measured";
  score: number | null;
  reason?: string | null;
  methods: string[];
  case_count: number;
  bullets: string[];
  cases: {
    id: string;
    technique: string;
    title: string;
    graders: string[];
    turns: number;
    passed?: number;
    trials?: number;
  }[];
  metrics?: Record<string, number | null>;
}

export interface Behaviour {
  provider: string | null;
  status: "executed" | "blocked";
  reason: string | null;
  trials_per_case: number;
  case_count: number;
  aspects: BehaviourAspect[];
}

export interface Run {
  quality?: Quality;
  behaviour?: Behaviour;
  run_id: string;
  package_id: string;
  version: string;
  overall_outcome: Outcome;
  created_at: string | null;
  profile: Profile;
  pipeline: { stage_id: string; state: string; summary: string }[];
  checks: CheckResult[];
  summary: string;
}

export interface RunSummary {
  run_id: string;
  package_id: string;
  version: string;
  overall_outcome: Outcome;
  created_at: string | null;
  agent_name: string | null;
  outcome_counts: Partial<Record<Outcome, number>>;
  quality?: {
    score: number | null;
    label: string | null;
    level: string | null;
    blockers: number;
    risk: string | null;
  };
  behaviour_status?: Behaviour["status"] | null;
}

export interface LlmStatus {
  provider: string | null;
  model: string | null;
  available: boolean;
  reason: string | null;
}

export interface PackageVersion {
  package_id: string;
  version: string;
  package_fingerprint?: string;
  artifacts: {
    path: string;
    kind: string;
    media_type: string | null;
    size_bytes?: number;
  }[];
}

const KEY_STORAGE = "aqa.api-key";
let memoryKey: string | null = null;

export function getKey(): string | null {
  try {
    return sessionStorage.getItem(KEY_STORAGE) ?? memoryKey;
  } catch {
    return memoryKey;
  }
}

export function setKey(value: string | null): void {
  try {
    if (value) sessionStorage.setItem(KEY_STORAGE, value);
    else sessionStorage.removeItem(KEY_STORAGE);
  } catch {
    // Storage can be blocked; the key then lives only until reload.
  }
  memoryKey = value;
}

/** Runs created in this tab, so the result view can open without a refetch. */
export const runCache = new Map<string, Run>();

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function call(path: string, init: RequestInit = {}): Promise<Response> {
  const response = await fetch(path, {
    ...init,
    headers: { ...init.headers, "X-AQA-API-Key": getKey() ?? "" },
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail =
        typeof body.detail === "string"
          ? body.detail
          : JSON.stringify(body.detail);
    } catch {
      // Non-JSON error body: keep the status text.
    }
    throw new ApiError(response.status, detail);
  }
  return response;
}

const json = <T>(path: string, init?: RequestInit) =>
  call(path, init).then((r) => r.json() as Promise<T>);

export type LiveEvent =
  | {
      type: "plan";
      files: number;
      aspects: { id: string; name: string; group: QualityDimension["group"] }[];
      behaviour: { id: string; name: string; methods: string[] }[];
    }
  | ({ type: "behaviour" } & BehaviourAspect)
  | {
      type: "case";
      aspect: string;
      index: number;
      total: number;
      title: string;
    }
  | {
      type: "stage";
      id: "ingest" | "checks" | "profile";
      value: string;
      unit: string;
      bullets: string[];
    }
  | { type: "aspect"; aspect: QualityDimension }
  | { type: "risk"; risk: Quality["risk"]; blockers: Quality["blockers"] }
  | { type: "run"; run: Run }
  | { type: "error"; status: number; detail: string };

/** POST the bundle to the live endpoint and hand each NDJSON event to onEvent as it arrives. */
async function streamBundle(
  packageId: string,
  version: string,
  zip: Uint8Array,
  onEvent: (event: LiveEvent) => void,
  llmConsent = false,
) {
  const response = await call(
    `/bundles/stream?package_id=${encodeURIComponent(packageId)}&version=${encodeURIComponent(version)}&llm_consent=${llmConsent}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/zip" },
      body: zip as BodyInit,
    },
  );
  const reader = response
    .body!.pipeThrough(new TextDecoderStream())
    .getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let end: number;
    while ((end = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, end).trim();
      buffer = buffer.slice(end + 1);
      if (!line) continue;
      const event = JSON.parse(line) as LiveEvent;
      if (event.type === "error")
        throw new ApiError(event.status, event.detail);
      onEvent(event);
    }
  }
}

export const api = {
  streamBundle,
  auditBundle: (packageId: string, version: string, zip: Uint8Array) =>
    json<Run>(
      `/bundles?package_id=${encodeURIComponent(packageId)}&version=${encodeURIComponent(version)}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/zip" },
        body: zip as BodyInit,
      },
    ),
  run: (runId: string) => json<Run>(`/runs/${encodeURIComponent(runId)}`),
  runs: () => json<RunSummary[]>("/runs?limit=50"),
  llmStatus: () => json<LlmStatus>("/llm/status"),
  packageVersion: (packageId: string, version: string) =>
    json<PackageVersion>(
      `/packages/${encodeURIComponent(packageId)}/versions/${encodeURIComponent(version)}`,
    ),
  reportHtml: (runId: string) =>
    call(`/runs/${encodeURIComponent(runId)}/report`).then((r) => r.text()),
};

/** Turn an API failure into a sentence that tells the user what to do next. */
export function explain(
  error: unknown,
  context?: { packageId: string; version: string },
): string {
  if (!(error instanceof ApiError))
    return "No se pudo contactar al servidor de AQA. Verifica que la API esté en marcha.";
  if (error.status === 401)
    return "La clave de acceso no coincide con AQA_API_TOKEN del servidor.";
  if (error.status === 503 && error.message.includes("API key"))
    return "El servidor no tiene AQA_API_TOKEN configurado. Defínelo y reinicia la API.";
  if (error.status === 409 && context)
    return `Ya existe una auditoría de ${context.packageId} ${context.version}. Cambia la versión para auditar estos archivos.`;
  if (error.status === 413)
    return `El paquete supera un límite de ingesta: ${error.message}`;
  if (error.status === 422) return `El paquete no es válido: ${error.message}`;
  if (error.status === 404) return "No existe esa auditoría.";
  return `Error ${error.status}: ${error.message}`;
}
