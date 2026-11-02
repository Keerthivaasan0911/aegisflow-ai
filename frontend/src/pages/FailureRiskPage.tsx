/**
 * Failure risk — Phase 5 Step 3.
 *
 * Sends five readings to POST /api/v1/predictions and shows the trained
 * model's answer. The page validates input so the backend is not asked for
 * something it would reject, but it never estimates risk itself.
 */

import { useState } from 'react'
import type { ReactNode } from 'react'

import { StateMessage } from '@/components/common/StateMessage'
import { PredictionForm } from '@/components/prediction/PredictionForm'
import { PredictionResult } from '@/components/prediction/PredictionResult'
import { useFailurePrediction } from '@/hooks/useFailurePrediction'
import { formatPercent } from '@/utils/format'
import {
  EMPTY_PREDICTION_FORM,
  isPredictionFormEmpty,
  predictionFormsEqual,
  validatePredictionForm,
} from '@/utils/predictionForm'
import type {
  PredictionField,
  PredictionFormErrors,
  PredictionFormValues,
} from '@/utils/predictionForm'

/**
 * Renders `backtick` spans as code. The backend's 503 detail names the
 * commands that train the model this way, and they read better set apart.
 */
function withInlineCode(text: string): ReactNode[] {
  return text
    .split('`')
    .map((part, index) => (index % 2 === 1 ? <code key={index}>{part}</code> : part))
}

export function FailureRiskPage() {
  const [values, setValues] = useState<PredictionFormValues>(EMPTY_PREDICTION_FORM)
  const [showErrors, setShowErrors] = useState(false)
  const [submittedValues, setSubmittedValues] = useState<PredictionFormValues | null>(null)
  const { status, result, request, failure, completedAt, submit, reset } = useFailurePrediction()

  const validation = validatePredictionForm(values)
  const errors: PredictionFormErrors = showErrors && !validation.ok ? validation.errors : {}
  const busy = status === 'loading'
  const stale =
    status === 'success' &&
    submittedValues !== null &&
    !predictionFormsEqual(values, submittedValues)
  const canClear = !isPredictionFormEmpty(values) || status !== 'idle' || showErrors

  function handleFieldChange(field: PredictionField, value: string) {
    setValues((previous) => ({ ...previous, [field]: value }))
  }

  function handleSubmit(): PredictionField | null {
    setShowErrors(true)
    if (!validation.ok) return validation.firstInvalid

    setSubmittedValues(values)
    submit(validation.request)
    return null
  }

  function handleClear() {
    setValues(EMPTY_PREDICTION_FORM)
    setShowErrors(false)
    setSubmittedValues(null)
    reset()
  }

  function handleRetry() {
    if (request !== null) submit(request)
  }

  // Announced to screen readers; the visible panels are not live regions.
  let announcement = ''
  if (status === 'loading') announcement = 'Running prediction.'
  if (status === 'success' && result !== null) {
    announcement =
      `Prediction complete. Failure probability ${formatPercent(result.failure_probability * 100)}, ` +
      `risk level ${result.risk_level}, predicted outcome ` +
      `${result.failure_prediction ? 'failure' : 'normal'}.`
  }

  return (
    <div className="page">
      <h1 className="page__title">Failure risk</h1>
      <p className="page__lede">
        Evaluate a set of pipeline readings against the trained failure-prediction model. The
        probability, risk level, and predicted outcome come from the model on the backend; this
        page sends the readings and shows its answer.
      </p>

      <p className="visually-hidden" aria-live="polite">
        {announcement}
      </p>

      <div className="page__section risk-layout">
        <PredictionForm
          values={values}
          errors={errors}
          busy={busy}
          canClear={canClear}
          onFieldChange={handleFieldChange}
          onSubmit={handleSubmit}
          onClear={handleClear}
        />

        <section className="risk-layout__result" aria-label="Prediction" aria-busy={busy}>
          {status === 'idle' && (
            <StateMessage title="No prediction yet">
              <p>
                Enter the five readings and run the prediction. The answer comes from the
                trained model on the backend.
              </p>
            </StateMessage>
          )}

          {status === 'loading' && (
            <StateMessage title="Running prediction">
              <p>Sending the readings to the model.</p>
            </StateMessage>
          )}

          {status === 'error' && failure !== null && (
            <StateMessage
              tone="error"
              title={failure.title}
              action={
                failure.kind === 'rejected' ? undefined : (
                  <button type="button" className="button" onClick={handleRetry}>
                    Try again
                  </button>
                )
              }
            >
              <p>{withInlineCode(failure.message)}</p>
              {failure.hint !== undefined && <p>{failure.hint}</p>}
            </StateMessage>
          )}

          {status === 'success' && result !== null && request !== null && (
            <PredictionResult
              result={result}
              request={request}
              completedAt={completedAt}
              stale={stale}
            />
          )}
        </section>
      </div>
    </div>
  )
}
