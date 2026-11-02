/**
 * Minimal typed HTTP client for the AegisFlow backend.
 *
 * Deliberately built on plain `fetch` with no data-fetching library: the
 * surface is six endpoints, and later Phase 5 steps can add caching on top
 * without unpicking a dependency chosen too early.
 */

import { API_BASE_URL, API_TARGET_LABEL, DEFAULT_TIMEOUT_MS, USES_DEV_PROXY } from './config'
import { HttpError, NetworkError, TimeoutError, formatErrorDetail } from './errors'

export interface RequestOptions {
  method?: 'GET' | 'POST'
  /** Serialised as the JSON request body. */
  body?: unknown
  /** Appended as a query string; undefined and null values are dropped. */
  query?: Record<string, string | number | boolean | undefined | null>
  timeoutMs?: number
  signal?: AbortSignal
}

function buildUrl(
  path: string,
  query?: RequestOptions['query'],
): string {
  // An empty API_BASE_URL means same-origin: resolve against the page so
  // the dev server can proxy the request. `new URL('/health')` with no
  // base would throw.
  const origin = API_BASE_URL === '' ? window.location.origin : API_BASE_URL
  const url = new URL(`${origin}${path}`)

  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null) {
        url.searchParams.set(key, String(value))
      }
    }
  }

  return url.toString()
}

/**
 * Perform one request and decode the JSON response as `T`.
 *
 * Throws `HttpError` for non-2xx responses, `TimeoutError` if the deadline
 * passes, and `NetworkError` if the backend cannot be reached at all.
 */
export async function request<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const {
    method = 'GET',
    body,
    query,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    signal,
  } = options

  const controller = new AbortController()
  const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs)

  // Let a caller-supplied signal also cancel this request.
  const onExternalAbort = () => controller.abort()
  signal?.addEventListener('abort', onExternalAbort)

  let response: Response
  try {
    response = await fetch(buildUrl(path, query), {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
    })
  } catch (error) {
    if (controller.signal.aborted && !signal?.aborted) {
      throw new TimeoutError(timeoutMs)
    }
    throw new NetworkError(
      USES_DEV_PROXY
        ? `The request to ${path} did not complete through ${API_TARGET_LABEL}. ` +
          'Check the dev server terminal for a proxy error.'
        : `Could not reach the backend at ${API_BASE_URL}. Check that uvicorn is ` +
          'running, and that it is reachable at exactly that host — localhost and ' +
          '127.0.0.1 are different origins. A backend error returned without CORS ' +
          'headers also surfaces here, so check the backend terminal for a traceback.',
      error,
    )
  } finally {
    window.clearTimeout(timeoutId)
    signal?.removeEventListener('abort', onExternalAbort)
  }

  if (!response.ok) {
    let parsed: unknown = null
    try {
      parsed = await response.json()
    } catch {
      // Body was empty or not JSON; formatErrorDetail falls back to status.
    }
    throw new HttpError(response.status, formatErrorDetail(parsed, response.status))
  }

  if (response.status === 204) return undefined as T

  return (await response.json()) as T
}

export const apiClient = {
  get: <T>(path: string, options?: Omit<RequestOptions, 'method' | 'body'>) =>
    request<T>(path, { ...options, method: 'GET' }),

  post: <T>(path: string, body?: unknown, options?: Omit<RequestOptions, 'method' | 'body'>) =>
    request<T>(path, { ...options, method: 'POST', body }),
}
