/** Public surface of the API layer — import from '@/api', not from files. */

export { ALERT_LIMITS, acknowledgeAlert, listAlerts, resolveAlert } from './alerts'
export { apiClient, request } from './client'
export {
  API_BASE_URL,
  API_TARGET_LABEL,
  API_V1_PREFIX,
  LLM_TIMEOUT_MS,
  USES_DEV_PROXY,
} from './config'
export { endpoints } from './endpoints'
export { askCopilot } from './copilot'
export { ApiError, HttpError, NetworkError, TimeoutError } from './errors'
export { getHealth } from './health'
export { PREDICTION_INPUT_RULES, createPrediction } from './predictions'
export type { NumericInputRule } from './predictions'
export { createRootCauseAnalysis } from './rootCause'
export {
  TELEMETRY_LIMITS,
  getLatestRootCauseAnalysis,
  getRecentTelemetry,
  getTelemetryHistory,
} from './telemetry'
export type * from './types'
