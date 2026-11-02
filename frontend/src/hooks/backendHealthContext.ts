/**
 * Shares the single backend-health check from the shell with any page that
 * needs it, so pages do not each start their own polling loop.
 *
 * Kept in a separate module from the components that consume it: the
 * react-refresh lint rule expects component files to export only components.
 */

import { createContext, useContext } from 'react'

import type { BackendHealth } from './useBackendHealth'

export const BackendHealthContext = createContext<BackendHealth | null>(null)

export function useBackendHealthContext(): BackendHealth {
  const value = useContext(BackendHealthContext)
  if (value === null) {
    throw new Error('useBackendHealthContext must be used inside <AppShell>.')
  }
  return value
}
