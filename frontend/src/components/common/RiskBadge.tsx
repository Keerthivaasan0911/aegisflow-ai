/**
 * The model's risk level, shown exactly as the backend returned it.
 *
 * Filled rather than outlined like the pipeline-status pill: a risk level
 * is the headline of a prediction, so it carries more visual weight.
 */

import type { RiskLevel } from '@/api'
import { riskTone } from '@/utils/risk'

interface RiskBadgeProps {
  level: RiskLevel
}

export function RiskBadge({ level }: RiskBadgeProps) {
  return <span className={`risk-badge risk-badge--${riskTone(level)}`}>{level}</span>
}
