/**
 * The five readings to analyse.
 *
 * Field labels, hints, input modes, and validation all come from the
 * failure-risk form (utils/predictionForm.ts), because the backend's
 * root-cause request uses the same fields and bounds. Only the copy, the
 * submit label, and the example placeholders differ here.
 *
 * As on the failure-risk page, the page owns the values and decides
 * validity; this component renders the fields and moves focus to the first
 * invalid one after a rejected submit.
 */

import { useId, useRef } from 'react'
import type { FormEvent } from 'react'

import { PREDICTION_FIELDS } from '@/utils/predictionForm'
import type {
  PredictionField,
  PredictionFormErrors,
  PredictionFormValues,
} from '@/utils/predictionForm'
import { ROOT_CAUSE_PLACEHOLDERS } from '@/utils/rootCause'

interface RootCauseFormProps {
  values: PredictionFormValues
  /** Only populated once the user has tried to submit. */
  errors: PredictionFormErrors
  busy: boolean
  canClear: boolean
  onFieldChange: (field: PredictionField, value: string) => void
  /** Returns the first invalid field to focus, or null if the request was sent. */
  onSubmit: () => PredictionField | null
  onClear: () => void
}

export function RootCauseForm({
  values,
  errors,
  busy,
  canClear,
  onFieldChange,
  onSubmit,
  onClear,
}: RootCauseFormProps) {
  const baseId = useId()
  const inputs = useRef<Partial<Record<PredictionField, HTMLInputElement | null>>>({})

  const errorCount = Object.keys(errors).length

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const invalid = onSubmit()
    if (invalid !== null) inputs.current[invalid]?.focus()
  }

  return (
    <form
      className="predict-form"
      onSubmit={handleSubmit}
      noValidate
      aria-labelledby={`${baseId}-title`}
    >
      <h2 className="predict-form__title" id={`${baseId}-title`}>
        Readings
      </h2>
      <p className="predict-form__desc">
        The same five values the failure-risk model uses.
      </p>

      <div className="predict-form__fields">
        {PREDICTION_FIELDS.map((field) => {
          const inputId = `${baseId}-${field.name}`
          const hintId = `${inputId}-hint`
          const errorId = `${inputId}-error`
          const error = errors[field.name]

          return (
            <div className="field" key={field.name}>
              <label className="field__label" htmlFor={inputId}>
                {field.label}
              </label>
              <input
                ref={(element) => {
                  inputs.current[field.name] = element
                }}
                id={inputId}
                className="input"
                type="text"
                inputMode={field.inputMode}
                value={values[field.name]}
                placeholder={ROOT_CAUSE_PLACEHOLDERS[field.name]}
                autoComplete="off"
                spellCheck={false}
                aria-invalid={error !== undefined}
                aria-describedby={error === undefined ? hintId : `${hintId} ${errorId}`}
                onChange={(event) => onFieldChange(field.name, event.target.value)}
              />
              <p className="field__hint" id={hintId}>
                {field.hint}
              </p>
              {error !== undefined && (
                <p className="field__error" id={errorId}>
                  {error}
                </p>
              )}
            </div>
          )
        })}
      </div>

      {errorCount > 0 && (
        <p className="predict-form__summary">
          {errorCount === 1 ? '1 field needs attention.' : `${errorCount} fields need attention.`}
        </p>
      )}

      <div className="predict-form__actions">
        <button type="submit" className="button button--primary" disabled={busy}>
          {busy ? 'Analyzing' : 'Run root-cause analysis'}
        </button>
        <button type="button" className="button" onClick={onClear} disabled={!canClear}>
          Clear
        </button>
      </div>
    </form>
  )
}
