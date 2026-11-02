/**
 * TypeScript mirrors of the backend Pydantic schemas.
 *
 * These are transcribed field-for-field from backend/app/schemas/. The
 * backend is authoritative: if a contract changes there, change it here to
 * match — never the other way round.
 *
 * Note the two deliberately different vocabularies. Telemetry storage uses
 * `cpu_utilization` / `processing_time_seconds`; the ML and root-cause
 * endpoints use `cpu_usage` / `processing_time`. They are NOT the same
 * schema and must not be merged.
 */

/* ------------------------------------------------------------------ */
/* Health — GET /health                                                */
/* ------------------------------------------------------------------ */

export interface HealthResponse {
  status: string
  service: string
  /**
   * Whether the backend can reach its database (Phase 6.6). Optional: older
   * backends do not send it, and its absence must not be read as a failure.
   */
  database?: 'ok' | 'unreachable'
}

/* ------------------------------------------------------------------ */
/* Telemetry — /api/v1/telemetry                                       */
/* ------------------------------------------------------------------ */

/** Allowed pipeline states at the moment of observation. */
export type PipelineStatus = 'running' | 'warning' | 'failed' | 'completed'

/** Request body for POST /api/v1/telemetry. */
export interface TelemetryCreate {
  /** Non-blank identifier of the pipeline or job. */
  pipeline_id: string
  /** ISO-8601 timestamp of the observation. */
  timestamp: string
  /** 0–100. */
  cpu_utilization: number
  /** 0–100. */
  memory_utilization: number
  /** Consumer lag in messages, >= 0. */
  kafka_lag: number
  /** >= 0. */
  retry_count: number
  /** Seconds, >= 0. */
  processing_time_seconds: number
  /** >= 0. */
  task_failures: number
  pipeline_status: PipelineStatus
}

/**
 * A stored telemetry record as returned by the API.
 *
 * Note `pipeline_status` is declared `str` on the backend's response model,
 * not the `PipelineStatus` enum used on write. It is typed accordingly here
 * so the UI is obliged to handle a value outside the four known states
 * rather than assume one.
 */
export interface TelemetryResponse extends Omit<TelemetryCreate, 'pipeline_status'> {
  id: number
  pipeline_status: PipelineStatus | (string & {})
  created_at: string
  /**
   * The prediction the backend stored when this observation was ingested
   * (Phase 6.2), or null when none was stored — the model was unavailable,
   * or the observation predates automatic prediction. Never computed here.
   */
  prediction: PredictionResponse | null
}

/** Query parameters for GET /api/v1/telemetry/{pipeline_id}. */
export interface TelemetryListParams {
  /** 1–500, backend default 50. */
  limit?: number
  /** >= 0, backend default 0. */
  offset?: number
}

/** Query parameters for GET /api/v1/telemetry/{pipeline_id}/recent. */
export interface RecentTelemetryParams {
  /** 1–100, backend default 10. */
  limit?: number
}

/* ------------------------------------------------------------------ */
/* Predictions — POST /api/v1/predictions                              */
/* ------------------------------------------------------------------ */

/** The five features the trained model expects, in the model's vocabulary. */
export interface PredictionRequest {
  /** 0–100. */
  cpu_usage: number
  /** 0–100. */
  memory_usage: number
  /** >= 0. */
  kafka_lag: number
  /** >= 0. */
  retry_count: number
  /** Seconds, >= 0. */
  processing_time: number
}

export type RiskLevel = 'LOW' | 'MEDIUM' | 'HIGH'

export interface PredictionResponse {
  failure_prediction: boolean
  /** 0.0–1.0, from the ML model only. */
  failure_probability: number
  risk_level: RiskLevel
}

/* ------------------------------------------------------------------ */
/* Root-cause analysis — POST /api/v1/root-cause-analysis              */
/* ------------------------------------------------------------------ */

/** Identical body to PredictionRequest — the same five features. */
export type RootCauseAnalysisRequest = PredictionRequest

/** One knowledge-base chunk that informed the analysis. */
export interface RetrievedSource {
  source: string
  score: number
}

export interface RootCauseAnalysisResponse {
  /** Produced by the ML model, never by the LLM. */
  prediction: PredictionResponse
  root_cause: string
  explanation: string
  evidence: string[]
  recommended_actions: string[]
  /**
   * Empty when the knowledge base is unavailable. An empty array is a
   * successful response, not an error — the backend degrades gracefully.
   */
  retrieved_sources: RetrievedSource[]
  prompt_version: string
  /** Echoes backend config: 'mock' or 'openai_compatible'. */
  llm_provider: string
}

/* ------------------------------------------------------------------ */
/* Automatic root-cause analysis —                                     */
/* GET /api/v1/telemetry/{pipeline_id}/root-cause-analysis/latest      */
/* ------------------------------------------------------------------ */

/**
 * A stored automatic analysis (Phase 6.3). The same fields as the manual
 * endpoint's response, plus which observation it explains. `prediction` is
 * the prediction stored for that observation, not a newly computed one.
 * The endpoint returns null (HTTP 200) when the pipeline has no analysis.
 */
export interface AutomaticRootCauseAnalysisResponse extends RootCauseAnalysisResponse {
  /** The telemetry record this analysis explains. */
  telemetry_id: number
  pipeline_id: string
  /** Timestamp of the explained observation. */
  observed_at: string
  /** When the analysis was stored. */
  created_at: string
}

/* ------------------------------------------------------------------ */
/* Alerts — /api/v1/alerts                                             */
/* ------------------------------------------------------------------ */

/** OPEN → ACKNOWLEDGED → RESOLVED, or OPEN → RESOLVED. Resolved is final. */
export type AlertStatus = 'open' | 'acknowledged' | 'resolved'

/** `status` filter when listing; `active` means open or acknowledged. */
export type AlertStatusFilter = 'active' | AlertStatus | 'all'

export type AlertResolution = 'auto' | 'manual'

/**
 * A HIGH-risk condition on one pipeline (Phase 6.5). Opened by a stored
 * HIGH prediction, updated by further ones, and resolved automatically
 * after sustained non-HIGH predictions or manually. Times `opened_at` and
 * `last_seen_at` are observation timestamps.
 */
export interface AlertResponse {
  id: number
  pipeline_id: string
  status: AlertStatus
  /** Null if that telemetry record has since been deleted. */
  first_telemetry_id: number | null
  last_telemetry_id: number | null
  opened_at: string
  last_seen_at: string
  high_observation_count: number
  peak_failure_probability: number
  latest_failure_probability: number
  acknowledged_at: string | null
  resolved_at: string | null
  resolution: AlertResolution | null
  created_at: string
  updated_at: string
}

export interface AlertListParams {
  status?: AlertStatusFilter
  pipeline_id?: string
  /** 1–200; the backend defaults to 50. */
  limit?: number
}

/* ------------------------------------------------------------------ */
/* Operations Copilot — POST /api/v1/copilot/ask (Phase 7)             */
/* ------------------------------------------------------------------ */

/** One earlier turn, kept in the browser. Context for the model, never evidence. */
export interface CopilotTurn {
  role: 'operator' | 'copilot'
  content: string
}

export interface CopilotRequest {
  pipeline_id: string
  question: string
  history?: CopilotTurn[]
  /** 1–50 recent observations; the backend defaults to 20. */
  observation_window?: number
}

/** The latest observation's stored ML prediction, copied by the server. */
export interface CopilotRiskSnapshot {
  telemetry_id: string
  prediction_id: string
  observed_at: string
  failure_probability: number
  risk_level: RiskLevel
  failure_prediction: boolean
  source: 'stored_ml_prediction'
}

export type CopilotTrendDirection = 'improving' | 'worsening' | 'stable' | 'insufficient_data'

export interface CopilotTrend {
  observation_count: number
  prediction_count: number
  risk_counts: Record<string, number>
  earliest_observed_at: string | null
  latest_observed_at: string | null
  direction: CopilotTrendDirection
  basis: string
}

export type CopilotEvidenceKind = 'telemetry' | 'prediction' | 'alert' | 'rca' | 'knowledge'

/** What kind of statement a piece of evidence supports. */
export type CopilotEvidenceCategory =
  | 'observed'
  | 'ml_prediction'
  | 'rca_conclusion'
  | 'retrieved_knowledge'

export interface CopilotEvidenceItem {
  id: string
  kind: CopilotEvidenceKind
  category: CopilotEvidenceCategory
  title: string
  summary: string
  observed_at: string | null
  facts: { label: string; value: string }[]
}

/** Advice for a human. AegisFlow never executes it. */
export interface CopilotSuggestedAction {
  action: string
  rationale: string
  evidence_ids: string[]
  impact: 'routine' | 'high_impact'
  requires_human_approval: boolean
}

export interface CopilotResponse {
  pipeline_id: string
  question: string
  answer: string
  /** "evidence_only": the language model was not used; see `limitations`. */
  answer_source: 'llm' | 'evidence_only'
  risk_snapshot: CopilotRiskSnapshot | null
  trend: CopilotTrend
  evidence: CopilotEvidenceItem[]
  cited_evidence_ids: string[]
  suggested_actions: CopilotSuggestedAction[]
  limitations: string[]
  warnings: string[]
  llm_provider: string
  prompt_version: string
  generated_at: string
}
