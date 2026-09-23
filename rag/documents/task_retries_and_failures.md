# Task Retries and Failures

## What it means

A retry count or task-failure count above baseline means tasks in the
pipeline are erroring and either being automatically retried by the
orchestrator (Airflow, a custom scheduler) or failing outright.

## Common causes

- Transient infrastructure issues (network blips, brief downstream
  unavailability) — usually self-resolving, low-signal on their own.
- A genuine downstream failure (database connection errors, API
  errors, schema mismatches) causing every attempt to fail the same way.
- Resource exhaustion (CPU/memory pressure, see those documents) causing
  timeouts that look like task failures.
- Poison-pill records — a specific malformed input that reliably crashes
  the task that processes it, so retries fail identically every time.
- Aggressive timeout settings that fail tasks which are simply slow, not
  actually broken.

## Evidence to look for

- A high retry count together with a nonzero task-failure count usually
  means retries aren't fixing the underlying problem (as opposed to
  retries succeeding, which would show high retries but low failures).
- Correlation with CPU/memory pressure suggests resource exhaustion as
  the root cause rather than a code/data bug.
- Correlation with Kafka lag suggests the retries are both a symptom of
  and a contributor to the pipeline falling behind.
- Elevated processing time alongside failures can indicate timeouts
  rather than hard errors.

## Typical troubleshooting actions

1. Check whether failures are transient (self-resolving) or persistent
   (same error every attempt).
2. Inspect error logs/stack traces from the most recent failures for a
   specific root cause (connection error, schema error, timeout, etc.).
3. If failures correlate with resource pressure, address that first.
4. If a specific input record reliably fails, isolate and quarantine it
   rather than retrying indefinitely.
5. Review retry/backoff and timeout configuration — retries that are too
   aggressive can worsen downstream load.
