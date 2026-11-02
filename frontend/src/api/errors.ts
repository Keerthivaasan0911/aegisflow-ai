/**
 * Error types for backend calls.
 *
 * The backend has a small, well-defined set of failure modes and the
 * dashboard should tell them apart rather than showing one generic message:
 *
 *  - 503 is expected and recoverable — the ML model artifact is missing or
 *    the LLM server is not running. It is not a bug.
 *  - 422 means the request body failed Pydantic validation.
 *  - A network error usually means uvicorn is not running, or Vite is not
 *    on port 5173 and CORS rejected the request.
 */

/** Base class so callers can catch everything from the API layer at once. */
export class ApiError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'ApiError'
  }
}

/** The backend could not be reached at all (down, wrong URL, CORS, timeout). */
export class NetworkError extends ApiError {
  constructor(
    message: string,
    readonly cause?: unknown,
  ) {
    super(message)
    this.name = 'NetworkError'
  }
}

/** The request timed out client-side before the backend answered. */
export class TimeoutError extends NetworkError {
  constructor(readonly timeoutMs: number) {
    super(`The backend did not respond within ${timeoutMs} ms.`)
    this.name = 'TimeoutError'
  }
}

/** The backend answered with a non-2xx status. */
export class HttpError extends ApiError {
  constructor(
    readonly status: number,
    /** The FastAPI `detail` field, flattened to a readable string. */
    readonly detail: string,
  ) {
    super(detail)
    this.name = 'HttpError'
  }

  /**
   * True when a dependency is unavailable (no trained model, or no LLM
   * server). Worth surfacing differently from a real fault.
   */
  get isServiceUnavailable(): boolean {
    return this.status === 503
  }

  /** True when the request body was rejected by validation. */
  get isValidationError(): boolean {
    return this.status === 422
  }
}

/** Shape of a single FastAPI/Pydantic validation failure. */
interface ValidationDetailItem {
  loc?: (string | number)[]
  msg?: string
  type?: string
}

/**
 * Turn a FastAPI error body into one readable line.
 *
 * `detail` is a plain string for HTTPException (our 503s) but an array of
 * objects for 422 validation errors, so both are handled.
 */
export function formatErrorDetail(body: unknown, status: number): string {
  if (typeof body === 'string' && body.trim() !== '') return body

  if (body && typeof body === 'object' && 'detail' in body) {
    const detail = (body as { detail: unknown }).detail

    if (typeof detail === 'string') return detail

    if (Array.isArray(detail)) {
      const lines = (detail as ValidationDetailItem[])
        .map((item) => {
          const field = Array.isArray(item.loc)
            ? item.loc.filter((part) => part !== 'body').join('.')
            : ''
          const message = item.msg ?? 'is invalid'
          return field ? `${field}: ${message}` : message
        })
        .filter(Boolean)

      if (lines.length > 0) return lines.join('; ')
    }
  }

  return `Request failed with status ${status}.`
}
