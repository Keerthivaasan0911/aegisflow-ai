/**
 * One Copilot conversation about one pipeline, held in memory only.
 *
 * The conversation lives in this hook's state and is gone on reload: it is
 * not stored in the browser or on the server. Earlier exchanges are sent
 * as context for follow-up questions, never as evidence; every answer's
 * evidence and risk come from the server.
 */

import { useCallback, useEffect, useRef, useState } from 'react'

import { askCopilot } from '@/api'
import type { CopilotResponse } from '@/api'
import { buildHistory, describeCopilotFailure } from '@/utils/copilot'
import type { CopilotFailure } from '@/utils/copilot'

export interface CopilotMessage {
  id: number
  question: string
  status: 'loading' | 'answered' | 'failed'
  response: CopilotResponse | null
  failure: CopilotFailure | null
  startedAt: number
}

export interface Copilot {
  messages: CopilotMessage[]
  busy: boolean
  ask: (question: string) => void
  cancel: () => void
  reset: () => void
}

export function useCopilot(pipelineId: string): Copilot {
  const [messages, setMessages] = useState<CopilotMessage[]>([])
  const inFlight = useRef<AbortController | null>(null)
  const nextId = useRef(1)
  const messagesRef = useRef<CopilotMessage[]>([])
  useEffect(() => {
    messagesRef.current = messages
  }, [messages])

  const cancel = useCallback(() => {
    inFlight.current?.abort()
    inFlight.current = null
  }, [])

  const reset = useCallback(() => {
    cancel()
    setMessages([])
  }, [cancel])

  // A different pipeline starts a new conversation.
  useEffect(() => reset, [pipelineId, reset])

  const ask = useCallback(
    (question: string) => {
      const trimmed = question.trim()
      if (trimmed === '' || inFlight.current !== null) return

      const history = buildHistory(
        messagesRef.current
          .filter((m) => m.status === 'answered' && m.response !== null)
          .map((m) => ({ question: m.question, answer: m.response?.answer ?? '' })),
      )
      const id = nextId.current++
      const controller = new AbortController()
      inFlight.current = controller
      setMessages((current) => [
        ...current,
        {
          id,
          question: trimmed,
          status: 'loading',
          response: null,
          failure: null,
          startedAt: Date.now(),
        },
      ])

      const settle = (update: Partial<CopilotMessage>) =>
        setMessages((current) => current.map((m) => (m.id === id ? { ...m, ...update } : m)))

      askCopilot({ pipeline_id: pipelineId, question: trimmed, history }, controller.signal)
        .then((response) => settle({ status: 'answered', response }))
        .catch((caught: unknown) => {
          if (controller.signal.aborted) {
            settle({
              status: 'failed',
              failure: { title: 'Question cancelled', message: 'No answer was requested.' },
            })
          } else {
            settle({ status: 'failed', failure: describeCopilotFailure(caught) })
          }
        })
        .finally(() => {
          if (inFlight.current === controller) inFlight.current = null
        })
    },
    [pipelineId],
  )

  useEffect(() => cancel, [cancel])

  return {
    messages,
    busy: messages.some((m) => m.status === 'loading'),
    ask,
    cancel,
    reset,
  }
}
