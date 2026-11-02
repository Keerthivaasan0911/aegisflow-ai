/**
 * Application frame: brand, header, navigation rail, and the routed page.
 *
 * Backend health is polled once here and passed down, so adding pages later
 * does not multiply the number of /health requests in flight.
 */

import { Outlet } from 'react-router-dom'

import { BrandMark } from '@/components/layout/BrandMark'
import { Header } from '@/components/layout/Header'
import { SideNav } from '@/components/layout/SideNav'
import { useBackendHealth } from '@/hooks/useBackendHealth'
import { BackendHealthContext } from '@/hooks/backendHealthContext'

export function AppShell() {
  const backend = useBackendHealth()

  return (
    <BackendHealthContext.Provider value={backend}>
      <div className="shell">
        <div className="shell__brand">
          <BrandMark />
          <span className="brand__name">AegisFlow AI</span>
        </div>

        <header className="shell__header">
          <Header connectionState={backend.state} database={backend.health?.database} />
        </header>

        <SideNav />

        <main className="shell__main">
          <Outlet />
        </main>
      </div>
    </BackendHealthContext.Provider>
  )
}
