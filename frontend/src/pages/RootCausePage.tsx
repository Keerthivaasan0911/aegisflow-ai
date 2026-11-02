/**
 * Root cause — Phase 5 Step 4.
 *
 * Sends five readings to POST /api/v1/root-cause-analysis and shows the
 * backend's answer: the ML model's prediction, then the root-cause analysis
 * reasoned over that prediction and any retrieved knowledge-base passages.
 * The browser runs no model, no retrieval, and no language model; it only
 * validates input so the backend is not sent something it would reject.
 */

import { useState } from 'react'
import type { ReactNode } from 'react'

import { StateMessage } from '@/components/common/StateMessage'
import { PredictionResult } from '@/components/prediction/PredictionResult'
import { AnalysisProgress } from '@/components/rootCause/AnalysisProgress'
import { RootCauseAnalysisPanel } from '@/components/rootCause/RootCauseAnalysisPanel'
import { RootCauseForm } from '@/components/rootCause/RootCauseForm'
import { useRootCauseAnalysis } from '@/hooks/useRootCauseAnalysis'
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
 * Renders `backtick` spans as code. The backend's 503 detail for a missing
 * model names the training commands this way.
 */
function withInlineCode(text: string): ReactNode[] {
  return text
    .split('`')
    .map((part, index) => (index % 2 === 1 ? <code key={index}>{part}</code> : part))
}

export function RootCausePage() {
  const [values, setValues] = useState<PredictionFormValues>(EMPTY_PREDICTION_FORM)
  const [showErrors, setShowErrors] = useState(false)
  const [submittedValues, setSubmittedValues] = useState<PredictionFormValues | null>(null)
  const { status, result, request, failure, startedAt, completedAt, submit, reset } =
    useRootCauseAnalysis()

  // Same fields and bounds as the prediction endpoint: the backend's
  // RootCauseAnalysisRequest subclasses PredictionRequest unchanged.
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

  /** Stop waiting but keep what the user typed. */
  function handleCancel() {
    setSubmittedValues(null)
    reset()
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
  if (status === 'loading') announcement = 'Running root-cause analysis.'
  if (status === 'success' && result !== null) {
    announcement =
      `Root-cause analysis complete. Failure probability ` +
      `${formatPercent(result.prediction.failure_probability * 100)}, risk level ` +
      `${result.prediction.risk_level}. Root cause: ${result.root_cause}`
  }

  return (
    <div className="page">
      <h1 className="page__title">Root cause</h1>
      <p className="page__lede">
        Explain what is driving a pipeline&apos;s failure risk. The backend scores the readings
        with the trained ML model, retrieves related passages from its knowledge base, and asks
        the configured language model (Phi-4 through an OpenAI-compatible server, or a
        deterministic mock in development) to reason over both. This page sends the readings and
        shows the backend&apos;s answer; no analysis runs in the browser.
      </p>

      <p className="visually-hidden" aria-live="polite">
        {announcement}
      </p>

      <div className="page__section risk-layout">
        <RootCauseForm
          values={values}
          errors={errors}
          busy={busy}
          canClear={canClear}
          onFieldChange={handleFieldChange}
          onSubmit={handleSubmit}
          onClear={handleClear}
        />

        <section className="risk-layout__result" aria-label="Analysis" aria-busy={busy}>
          {status === 'idle' && (
            <StateMessage title="No analysis yet">
              <p>
                Enter the five readings and run the analysis. With the language model enabled,
                an analysis can take a while to generate; this page shows how long it has been
                waiting.
              </p>
            </StateMessage>
          )}

          {status === 'loading' && (
            <AnalysisProgress startedAt={startedAt ?? Date.now()} onCancel={handleCancel} />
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
            <div className="rca-stack">
              {stale && (
                <p className="result-stale">
                  The readings have changed since this analysis. Run it again to analyze the new
                  values.
                </p>
              )}

              <h2 className="visually-hidden">ML prediction</h2>
              <PredictionResult
                result={result.prediction}
                request={request}
                completedAt={completedAt}
                stale={false}
              />

              <RootCauseAnalysisPanel analysis={result} />
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
