/**
 * Backend connection settings.
 *
 * The backend mounts most routes under `/api/v1` (see
 * backend/app/core/config.py -> api_v1_prefix) but serves `/health`
 * unversioned at the root, so the prefix is applied per-endpoint rather
 * than baked into the base URL.
 *
 * By default no absolute base URL is used. Requests go to the dashboard's
 * own origin and the Vite dev server forwards them to the backend (see
 * `server.proxy` in vite.config.ts). That keeps API calls same-origin,
 * which matters for two reasons:
 *
 *  - `localhost` and `127.0.0.1` are different origins, and on Windows
 *    `localhost` may resolve to ::1 where a 127.0.0.1-bound uvicorn is not
 *    listening. The proxy resolves the backend server-side instead.
 *  - An unhandled backend exception returns a 500 without CORS headers,
 *    because Starlette generates it outside the CORS middleware. Across
 *    origins the browser blocks that response and the failure is
 *    indistinguishable from the backend being down. Same-origin, the 500
 *    arrives intact and the dashboard can show the real reason.
 *
 * Set VITE_API_BASE_URL to call a backend directly instead — needed for a
 * production build, where no dev server exists to proxy.
 */

const configuredBaseUrl = (import.meta.env.VITE_API_BASE_URL ?? '')
  .trim()
  .replace(/\/+$/, '')

/** Empty string means "same origin"; the client resolves it at call time. */
export const API_BASE_URL = configuredBaseUrl

/** True when requests go through the dev server rather than straight out. */
export const USES_DEV_PROXY = API_BASE_URL === ''

/** Where requests actually go, phrased for display in the interface. */
export const API_TARGET_LABEL = USES_DEV_PROXY
  ? `${window.location.origin} (via dev proxy)`
  : API_BASE_URL

export const API_V1_PREFIX = '/api/v1'

/** Default request timeout in milliseconds. */
export const DEFAULT_TIMEOUT_MS = 10_000

/** Root-cause analysis calls an LLM, so it is allowed considerably longer. */
export const LLM_TIMEOUT_MS = 120_000
