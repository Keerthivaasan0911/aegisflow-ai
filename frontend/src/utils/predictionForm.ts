/**
 * Form handling for the failure-risk page: field definitions, parsing,
 * validation, and turning request failures into readable messages.
 *
 * Kept free of React so it can be exercised on its own. Validation only
 * checks that the readings are acceptable to the backend; it never
 * estimates risk. The probability, risk level, and failure classification
 * all come from the trained model.
 */

import { HttpError, NetworkError, PREDICTION_INPUT_RULES, TimeoutError } from '@/api'
import type { PredictionRequest } from '@/api'

export type PredictionField = keyof PredictionRequest

/** Raw text as typed, so an empty field stays distinguishable from zero. */
export type PredictionFormValues = Record<PredictionField, string>

export type PredictionFormErrors = Partial<Record<PredictionField, string>>

export interface PredictionFieldDefinition {
  name: PredictionField
  label: string
  hint: string
  /** Example taken from the backend schema's own documented example. */
  placeholder: string
  inputMode: 'decimal' | 'numeric'
}

/**
 * Display order and copy for the five model inputs. Placeholders are the
 * example in PredictionRequest's json_schema_extra on the backend.
 */
export const PREDICTION_FIELDS: readonly PredictionFieldDefinition[] = [
  {
    name: 'cpu_usage',
    label: 'CPU usage',
    hint: 'Percent, 0 to 100.',
    placeholder: '95',
    inputMode: 'decimal',
  },
  {
    name: 'memory_usage',
    label: 'Memory usage',
    hint: 'Percent, 0 to 100.',
    placeholder: '91',
    inputMode: 'decimal',
  },
  {
    name: 'kafka_lag',
    label: 'Kafka lag',
    hint: 'Messages behind. Whole number.',
    placeholder: '4200',
    inputMode: 'numeric',
  },
  {
    name: 'retry_count',
    label: 'Retry count',
    hint: 'Retries observed. Whole number.',
    placeholder: '4',
    inputMode: 'numeric',
  },
  {
    name: 'processing_time',
    label: 'Processing time',
    hint: 'Seconds.',
    placeholder: '800',
    inputMode: 'decimal',
  },
]

export const EMPTY_PREDICTION_FORM: PredictionFormValues = {
  cpu_usage: '',
  memory_usage: '',
  kafka_lag: '',
  retry_count: '',
  processing_time: '',
}

/**
 * Plain decimal notation only. `Number()` alone is too permissive: it reads
 * '' and '   ' as 0, and accepts '0x1A' and '1e3', none of which a person
 * entering a reading means.
 */
const DECIMAL_PATTERN = /^[+-]?(\d+(\.\d*)?|\.\d+)$/

/** Returns an error message for one field, or null when the value is acceptable. */
export function validatePredictionField(field: PredictionField, raw: string): string | null {
  const definition = PREDICTION_FIELDS.find((item) => item.name === field)
  const label = definition?.label ?? field
  const rule = PREDICTION_INPUT_RULES[field]
  const text = raw.trim()

  if (text === '') return `${label} is required.`

  if (!DECIMAL_PATTERN.test(text)) {
    return `${label} must be a plain number, such as ${definition?.placeholder ?? '0'}.`
  }

  const value = Number(text)

  if (!Number.isFinite(value)) return `${label} is too large.`

  if (rule.integer) {
    if (!Number.isInteger(value)) return `${label} must be a whole number.`
    if (!Number.isSafeInteger(value)) return `${label} is too large.`
  }

  if (rule.max !== undefined && (value < rule.min || value > rule.max)) {
    return `${label} must be between ${rule.min} and ${rule.max}.`
  }

  if (value < rule.min) {
    return rule.min === 0 ? `${label} cannot be negative.` : `${label} must be at least ${rule.min}.`
  }

  return null
}

export type PredictionFormResult =
  | { ok: true; request: PredictionRequest }
  | { ok: false; errors: PredictionFormErrors; firstInvalid: PredictionField }

/** Validates every field and, if all pass, builds the request body. */
export function validatePredictionForm(values: PredictionFormValues): PredictionFormResult {
  const errors: PredictionFormErrors = {}
  let firstInvalid: PredictionField | null = null

  for (const { name } of PREDICTION_FIELDS) {
    const message = validatePredictionField(name, values[name])
    if (message !== null) {
      errors[name] = message
      firstInvalid ??= name
    }
  }

  if (firstInvalid !== null) return { ok: false, errors, firstInvalid }

  return {
    ok: true,
    request: {
      cpu_usage: Number(values.cpu_usage.trim()),
      memory_usage: Number(values.memory_usage.trim()),
      kafka_lag: Number(values.kafka_lag.trim()),
      retry_count: Number(values.retry_count.trim()),
      processing_time: Number(values.processing_time.trim()),
    },
  }
}

export function isPredictionFormEmpty(values: PredictionFormValues): boolean {
  return PREDICTION_FIELDS.every(({ name }) => values[name].trim() === '')
}

/** True when two snapshots of the form hold the same entries. */
export function predictionFormsEqual(a: PredictionFormValues, b: PredictionFormValues): boolean {
  return PREDICTION_FIELDS.every(({ name }) => a[name].trim() === b[name].trim())
}

/* ------------------------------------------------------------------ */
/* Request failures                                                    */
/* ------------------------------------------------------------------ */

export type PredictionFailureKind =
  | 'model-unavailable'
  | 'rejected'
  | 'server'
  | 'timeout'
  | 'network'

export interface PredictionFailure {
  kind: PredictionFailureKind
  title: string
  /** What went wrong. For HTTP errors this is the backend's own detail. */
  message: string
  /** What to do about it, when there is something specific to say. */
  hint?: string
}

/** Classifies a failed prediction request for display. */
export function describePredictionFailure(caught: unknown): PredictionFailure {
  // TimeoutError extends NetworkError, so it must be checked first.
  if (caught instanceof TimeoutError) {
    return {
      kind: 'timeout',
      title: 'The prediction timed out',
      message: caught.message,
      hint:
        'Predictions normally return within a few seconds, including the first one after a ' +
        'restart, when the model is loaded. Check the backend terminal.',
    }
  }

  if (caught instanceof NetworkError) {
    return { kind: 'network', title: 'Could not reach the backend', message: caught.message }
  }

  if (caught instanceof HttpError) {
    if (caught.isServiceUnavailable) {
      return {
        kind: 'model-unavailable',
        title: 'Prediction model unavailable',
        message: caught.detail,
        hint:
          'The backend loads the model once per process, so restart it after the model ' +
          'has been trained.',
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
      title: `Prediction failed with HTTP ${caught.status}`,
      message: caught.detail,
      hint: 'Check the backend terminal for a traceback.',
    }
  }

  return {
    kind: 'server',
    title: 'Prediction failed',
    message: caught instanceof Error ? caught.message : String(caught),
  }
}
