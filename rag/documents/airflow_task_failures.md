# Apache Airflow Task Failures

## What it means

An Airflow task failing (and potentially retrying per its configured
`retries`) usually reflects a problem in the task's own logic or
environment, rather than the DAG scheduler itself.

## Common causes

- The underlying operation the task wraps fails (a query, an API call, a
  Spark job submission) — Airflow surfaces this as a task failure.
- Worker resource exhaustion (CPU/memory pressure on the
  worker/executor) causing tasks to be killed or time out.
- Task-level timeouts (`execution_timeout`) too aggressive for the
  actual workload.
- Upstream task/dependency failures cascading downstream in the DAG.
- Connection/credential misconfiguration for an external system the
  task talks to.

## Evidence to look for

- Retry count matching the task's configured `retries` (all attempts
  exhausted) vs. succeeding on a later attempt (transient issue).
- Resource pressure (CPU/memory) on the worker around the failure time.
- The same task failing at a consistent point in its logic across runs,
  suggesting a deterministic bug rather than transient infrastructure.
- Processing time approaching the configured timeout just before
  failure.

## Typical troubleshooting actions

1. Check the specific task's logs for the underlying exception, not
   just "task failed".
2. Distinguish transient failures (network blip, brief unavailability)
   from deterministic ones (same error every run).
3. Review worker resource pressure at the time of failure.
4. Confirm timeout settings are appropriate for the task's normal
   runtime.
5. Check upstream tasks in the DAG for failures that cascaded downstream.
