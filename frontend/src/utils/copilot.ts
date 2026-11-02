/**
 * Pure helpers for the Copilot page (Phase 7). No requests, no state.
 */

import { HttpError, NetworkError, TimeoutError } from '@/api'
import type { CopilotEvidenceCategory, CopilotTurn } from '@/api'

/** Mirrors the backend's request limits. */
export const COPILOT_LIMITS = {
  questionChars: 1000,
  historyTurns: 6,
  historyChars: 2000,
} as const

export const STARTER_QUESTIONS = [
  'Why is my pipeline showing HIGH risk?',
  'What is causing the current alert?',
  'Is the pipeline getting better or worse?',
  'Which telemetry observations support this explanation?',
  'What should I investigate first?',
  'What evidence is missing before I can reach a reliable conclusion?',
] as const

/** How each kind of evidence should be read. */
export const CATEGORY_LABELS: Record<CopilotEvidenceCategory, string> = {
  observed: 'Observed',
  ml_prediction: 'Stored ML prediction',
  rca_conclusion: 'Earlier root-cause analysis',
  retrieved_knowledge: 'Retrieved knowledge',
}

export interface CopilotExchange {
  question: string
  answer: string
}

/**
 * The most recent completed exchanges as backend history: newest turns
 * kept, each clipped to the backend's length limit.
 */
export function buildHistory(exchanges: readonly CopilotExchange[]): CopilotTurn[] {
  const clip = (text: string) => text.slice(0, COPILOT_LIMITS.historyChars)
  const turns = exchanges.flatMap<CopilotTurn>((exchange) => [
    { role: 'operator', content: clip(exchange.question) },
    { role: 'copilot', content: clip(exchange.answer) },
  ])
  return turns.filter((turn) => turn.content.trim() !== '').slice(-COPILOT_LIMITS.historyTurns)
}

/** DOM id of an evidence card, so a citation can scroll to it. */
export function evidenceElementId(evidenceId: string): string {
  return `evidence-${evidenceId.replace(/[^A-Za-z0-9_-]/g, '-')}`
}

/** Link to the Copilot page for a pipeline, optionally with a question to ask. */
export function copilotLink(pipelineId: string, question?: string): string {
  const params = new URLSearchParams({ pipeline: pipelineId })
  if (question) params.set('q', question)
  return `/copilot?${params.toString()}`
}

export interface CopilotFailure {
  title: string
  message: string
  hint?: string
}

export function describeCopilotFailure(caught: unknown): CopilotFailure {
  if (caught instanceof TimeoutError) {
    return {
      title: 'The Copilot took too long to answer',
      message: caught.message,
      hint: 'The language model may be busy. Try again in a moment.',
    }
  }
  if (caught instanceof NetworkError) {
    return {
      title: 'Could not reach the backend',
      message: caught.message,
      hint: 'Check that the backend is running.',
    }
  }
  if (caught instanceof HttpError) {
    if (caught.status === 422) {
      return { title: 'The question was not accepted', message: caught.detail }
    }
    if (caught.status === 503) {
      return {
        title: 'Pipeline evidence is unavailable',
        message: caught.detail,
        hint: 'The Copilot answers only from stored evidence, which needs the database.',
      }
    }
    return { title: 'The Copilot request failed', message: caught.detail }
  }
  return {
    title: 'The Copilot request failed',
    message: caught instanceof Error ? caught.message : String(caught),
  }
}
