/**
 * Dashboard sections.
 *
 * Sections without a route are rendered as inactive rather than hidden, so
 * the intended shape of the dashboard is visible without pretending the
 * screens exist. Each becomes a real route in a later Phase 5 step by
 * setting `path` and flipping `available`.
 */

export interface NavItem {
  id: string
  label: string
  /** Set once the section has a real route. */
  path?: string
  available: boolean
}

export const navItems: NavItem[] = [
  { id: 'overview', label: 'Overview', path: '/', available: true },
  { id: 'telemetry', label: 'Telemetry', path: '/telemetry', available: true },
  { id: 'predictions', label: 'Failure risk', path: '/failure-risk', available: true },
  { id: 'root-cause', label: 'Root cause', path: '/root-cause', available: true },
  { id: 'copilot', label: 'Copilot', path: '/copilot', available: true },
]
