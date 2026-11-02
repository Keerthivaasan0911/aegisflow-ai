/**
 * Full-width message for the non-data states: nothing requested yet, no
 * records found, or a failed request.
 *
 * Empty and error are visually distinct on purpose — an empty result is a
 * valid answer from the backend, not a fault.
 */

import type { ReactNode } from 'react'

export type StateTone = 'neutral' | 'error'

interface StateMessageProps {
  tone?: StateTone
  title: string
  children?: ReactNode
  action?: ReactNode
}

export function StateMessage({ tone = 'neutral', title, children, action }: StateMessageProps) {
  return (
    <div className={`state state--${tone}`} role={tone === 'error' ? 'alert' : undefined}>
      <p className="state__title">{title}</p>
      {children !== undefined && <div className="state__body">{children}</div>}
      {action !== undefined && <div className="state__action">{action}</div>}
    </div>
  )
}
