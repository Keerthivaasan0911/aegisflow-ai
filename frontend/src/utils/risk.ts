/**
 * Maps the backend's risk level to a display tone.
 *
 * This is presentation only. The risk level itself is produced by the
 * trained model on the backend and is never derived or adjusted here. An
 * unrecognised value renders neutrally rather than being guessed at.
 */

export type RiskTone = 'low' | 'medium' | 'high' | 'unknown'

export function riskTone(level: string): RiskTone {
  switch (level) {
    case 'LOW':
      return 'low'
    case 'MEDIUM':
      return 'medium'
    case 'HIGH':
      return 'high'
    default:
      return 'unknown'
  }
}
