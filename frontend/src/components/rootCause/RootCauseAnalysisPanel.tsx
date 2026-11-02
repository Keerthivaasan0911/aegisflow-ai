/**
 * The backend's root-cause analysis.
 *
 * The root cause, explanation, evidence, and recommended actions are
 * written by the backend's language-model provider and shown exactly as
 * returned: line breaks are preserved, nothing is reworded or reformatted,
 * and the lists keep the backend's order. Every field shown here exists on
 * RootCauseAnalysisResponse; nothing is derived or invented.
 */

import type { RootCauseAnalysisResponse } from '@/api'
import { describeLlmProvider, formatSimilarity } from '@/utils/rootCause'

interface RootCauseAnalysisPanelProps {
  analysis: RootCauseAnalysisResponse
}

export function RootCauseAnalysisPanel({ analysis }: RootCauseAnalysisPanelProps) {
  const provider = describeLlmProvider(analysis.llm_provider)
  const sources = analysis.retrieved_sources

  return (
    <article className="analysis" aria-label="Root-cause analysis">
      <header className="analysis__header">
        <h2 className="analysis__title">Root-cause analysis</h2>
        <span className={provider.isMock ? 'provider-tag provider-tag--mock' : 'provider-tag'}>
          {provider.isMock ? 'Mock provider' : 'Model-generated'}
        </span>
      </header>

      {provider.isMock && (
        <p className="analysis__notice">
          This analysis came from the backend&apos;s mock provider, a deterministic rule-based
          fallback, not from Phi-4. To use the language model, set{' '}
          <code>LLM_PROVIDER=openai_compatible</code> in the backend&apos;s <code>.env</code> and
          restart the backend.
        </p>
      )}

      <section className="analysis__section">
        <h3 className="analysis__label">Root cause</h3>
        <p className="analysis__root-cause">{analysis.root_cause}</p>
      </section>

      <section className="analysis__section">
        <h3 className="analysis__label">Explanation</h3>
        <p className="analysis__text">{analysis.explanation}</p>
      </section>

      <section className="analysis__section">
        <h3 className="analysis__label">Evidence</h3>
        {analysis.evidence.length > 0 ? (
          <ul className="analysis__evidence">
            {analysis.evidence.map((item, index) => (
              <li key={index}>{item}</li>
            ))}
          </ul>
        ) : (
          <p className="analysis__empty">The analysis returned no evidence items.</p>
        )}
      </section>

      <section className="analysis__section">
        <h3 className="analysis__label">Recommended actions</h3>
        {analysis.recommended_actions.length > 0 ? (
          <ol className="analysis__actions">
            {analysis.recommended_actions.map((action, index) => (
              <li key={index}>{action}</li>
            ))}
          </ol>
        ) : (
          <p className="analysis__empty">The analysis returned no recommended actions.</p>
        )}
      </section>

      <section className="analysis__section">
        <h3 className="analysis__label">Knowledge-base context</h3>
        {sources.length > 0 ? (
          <div className="table-wrap">
            <table className="data-table">
              <caption className="data-table__caption">
                Passages retrieved for this analysis and given to the model as context, most
                similar first
              </caption>
              <thead>
                <tr>
                  <th scope="col" className="data-table__num">
                    #
                  </th>
                  <th scope="col">Document</th>
                  <th scope="col" className="data-table__num">
                    Cosine similarity
                  </th>
                </tr>
              </thead>
              <tbody>
                {sources.map((item, index) => (
                  <tr key={`${index}-${item.source}`}>
                    <td className="data-table__num">{index + 1}</td>
                    <td className="analysis__source">{item.source}</td>
                    <td className="data-table__num">{formatSimilarity(item.score)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="analysis__empty">
            No knowledge-base passages were returned, so this analysis is based on the readings
            and the ML prediction alone. The backend continues without retrieved context when the
            knowledge base is unavailable.
          </p>
        )}
      </section>

      <footer className="analysis__provenance">
        <dl className="analysis__meta">
          <div>
            <dt>Analysis provider</dt>
            <dd>
              {provider.label} <code>{analysis.llm_provider || '—'}</code>
            </dd>
          </div>
          <div>
            <dt>Prompt version</dt>
            <dd>
              <code>{analysis.prompt_version}</code>
            </dd>
          </div>
        </dl>
        <p className="analysis__attribution">
          {provider.isMock
            ? 'Root cause, explanation, evidence, and actions were produced by the mock provider on the backend and are shown unchanged.'
            : 'Root cause, explanation, evidence, and actions were generated by the language model the backend is configured to call (Phi-4 by default) and are shown unchanged.'}
        </p>
      </footer>
    </article>
  )
}
