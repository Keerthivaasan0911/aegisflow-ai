/**
 * Helpers for the root-cause page that differ from the failure-risk page.
 *
 * Input validation is deliberately NOT here. On the backend,
 * RootCauseAnalysisRequest subclasses PredictionRequest and changes only its
 * documented example, so the fields and bounds are identical and the page
 * reuses validatePredictionForm from ./predictionForm. Keeping one copy of
 * those rules means they cannot drift apart.
 */

import { HttpError, NetworkError, TimeoutError } from '@/api'
import type { PredictionField } from '@/utils/predictionForm'

/**
 * Placeholders taken from the example in RootCauseAnalysisRequest's
 * json_schema_extra (backend/app/schemas/root_cause.py), which differs from
 * the prediction endpoint's example.
 */
export const ROOT_CAUSE_PLACEHOLDERS: Record<PredictionField, string> = {
  cpu_usage: '92',
  memory_usage: '88',
  kafka_lag: '7500',
  retry_count: '8',
  processing_time: '420',
}

/** Whole seconds as a short duration: "45 s", "2 min", "1 min 15 s". */
export function formatElapsed(totalSeconds: number): string {
  const seconds = Math.max(0, Math.floor(totalSeconds))
  if (seconds < 60) return `${seconds} s`

  const minutes = Math.floor(seconds / 60)
  const remainder = seconds % 60
  return remainder === 0 ? `${minutes} min` : `${minutes} min ${remainder} s`
}

/**
 * Cosine similarity as returned by the retriever (already rounded to four
 * places by the backend). Three places keep a column of scores aligned.
 */
export function formatSimilarity(score: number): string {
  return score.toFixed(3)
}

/* ------------------------------------------------------------------ */
/* Which component produced the analysis                               */
/* ------------------------------------------------------------------ */

export interface LlmProviderDescription {
  /** Short name for the provider. */
  label: string
  /** True for the deterministic fallback, which is not a language model. */
  isMock: boolean
}

/**
 * Describes the backend's `llm_provider` value. The backend reports its
 * configured LLM_PROVIDER setting, which is either 'mock' or
 * 'openai_compatible'; anything else is shown as reported.
 */
export function describeLlmProvider(provider: string): LlmProviderDescription {
  if (provider === 'mock') return { label: 'Mock provider', isMock: true }
  if (provider === 'openai_compatible') {
    return { label: 'OpenAI-compatible model server', isMock: false }
  }
  return { label: provider === '' ? 'Unreported provider' : provider, isMock: false }
}

/* ------------------------------------------------------------------ */
/* Request failures                                                    */
/* ------------------------------------------------------------------ */

export type RootCauseFailureKind = 'unavailable' | 'rejected' | 'server' | 'timeout' | 'network'

export interface RootCauseFailure {
  kind: RootCauseFailureKind
  title: string
  /** What went wrong. For HTTP errors this is the backend's own detail. */
  message: string
  /** What to do about it, when there is something specific to say. */
  hint?: string
}

/** Classifies a failed root-cause request for display. */
export function describeRootCauseFailure(caught: unknown): RootCauseFailure {
  // TimeoutError extends NetworkError, so it must be checked first.
  if (caught instanceof TimeoutError) {
    return {
      kind: 'timeout',
      title: 'The analysis timed out',
      message: `The dashboard stopped waiting after ${formatElapsed(caught.timeoutMs / 1000)}.`,
      hint: 'The backend may still be working on the request. Check the backend terminal.',
    }
  }

  if (caught instanceof NetworkError) {
    return { kind: 'network', title: 'Could not reach the backend', message: caught.message }
  }

  if (caught instanceof HttpError) {
    // One status covers two different components, so the title stays
    // neutral and the backend's own detail says which one failed.
    if (caught.isServiceUnavailable) {
      return {
        kind: 'unavailable',
        title: 'Analysis unavailable',
        message: caught.detail,
        hint:
          'If the message names the model artifact, train the model and then restart the ' +
          'backend; it loads the model once per process. If it names the language model ' +
          'server, check that the server is running at the configured address and answering ' +
          "within the backend's LLM timeout.",
      }
    }

    if (caught.isValidationError) {
      return {
        kind: 'rejected',
        title: 'The backend rejected these readings',
        message: caught.detail,
      }
    }

    return {
      kind: 'server',
      title: `Analysis failed with HTTP ${caught.status}`,
      message: caught.detail,
      hint: 'Check the backend terminal for a traceback.',
    }
  }

  return {
    kind: 'server',
    title: 'Analysis failed',
    message: caught instanceof Error ? caught.message : String(caught),
  }
}
