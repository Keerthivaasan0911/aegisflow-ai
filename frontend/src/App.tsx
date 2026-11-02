/**
 * Route table.
 *
 * Routes live inside a single <AppShell> element so every page inherits the
 * layout and the one shared backend-health check.
 */

import { BrowserRouter, Route, Routes } from 'react-router-dom'

import { AppShell } from '@/components/layout/AppShell'
import { FailureRiskPage } from '@/pages/FailureRiskPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { OverviewPage } from '@/pages/OverviewPage'
import { RootCausePage } from '@/pages/RootCausePage'
import { CopilotPage } from '@/pages/CopilotPage'
import { TelemetryPage } from '@/pages/TelemetryPage'

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/telemetry" element={<TelemetryPage />} />
          <Route path="/failure-risk" element={<FailureRiskPage />} />
          <Route path="/root-cause" element={<RootCausePage />} />
          <Route path="/copilot" element={<CopilotPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
