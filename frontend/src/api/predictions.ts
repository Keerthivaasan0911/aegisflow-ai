/**
 * Prediction endpoint.
 *
 * The trained model on the backend is the only source of a failure
 * probability, risk level, or failure classification. This module sends the
 * five readings and returns the model's answer unchanged; nothing in the
 * frontend computes, adjusts, or re-derives any part of it.
 */

import { apiClient } from './client'
import { endpoints } from './endpoints'
import type { PredictionRequest, PredictionResponse } from './types'

/** Validation bounds for one numeric input. */
export interface NumericInputRule {
  min: number
  /** Omitted when the backend sets no upper bound. */
  max?: number
  /** True where the backend field is `int`, which rejects fractions with 422. */
  integer: boolean
}

/**
 * Mirrors the `Field` constraints on `PredictionRequest` in
 * backend/app/schemas/prediction.py. Checking these before sending means a
 * mistyped value gets an inline message instead of a round trip ending in 422.
 *
 * `kafka_lag` and `retry_count` are declared `int` on the backend. Pydantic
 * rejects a value with a fractional part, so they must be whole numbers.
 */
export const PREDICTION_INPUT_RULES: Record<keyof PredictionRequest, NumericInputRule> = {
  cpu_usage: { min: 0, max: 100, integer: false },
  memory_usage: { min: 0, max: 100, integer: false },
  kafka_lag: { min: 0, integer: true },
  retry_count: { min: 0, integer: true },
  processing_time: { min: 0, integer: false },
}

/**
 * POST /api/v1/predictions
 *
 * Answers 503 when the trained model artifact is unavailable; the response
 * `detail` names the commands that generate and train it.
 */
export function createPrediction(
  request: PredictionRequest,
  signal?: AbortSignal,
): Promise<PredictionResponse> {
  return apiClient.post<PredictionResponse>(endpoints.predictions, request, { signal })
}
