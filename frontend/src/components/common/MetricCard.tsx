/**
 * One reading from the newest observation.
 *
 * `emphasis` tints the value when a reading has crossed a threshold worth
 * noticing; it carries meaning and is not decoration.
 */

export type MetricEmphasis = 'normal' | 'elevated' | 'critical'

interface MetricCardProps {
  label: string
  value: string
  caption?: string
  emphasis?: MetricEmphasis
}

export function MetricCard({ label, value, caption, emphasis = 'normal' }: MetricCardProps) {
  return (
    <div className={`metric metric--${emphasis}`}>
      <div className="metric__label">{label}</div>
      <div className="metric__value">{value}</div>
      {caption !== undefined && <div className="metric__caption">{caption}</div>}
    </div>
  )
}
