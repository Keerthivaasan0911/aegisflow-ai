# Database Connection Failures

## What it means

A pipeline stage that reads from or writes to a database can fail due to
connection exhaustion, timeouts, or the database itself being under
load — distinct from a problem in the pipeline's own compute resources.

## Common causes

- Connection pool exhaustion — too many concurrent pipeline tasks
  opening connections without a shared, bounded pool.
- The database itself under CPU/IO/lock pressure, slowing or rejecting
  new connections.
- Network issues between the pipeline and the database.
- Long-running transactions/locks from one task blocking others.
- Credential or configuration drift (expired credentials, changed
  connection string) causing outright authentication failures.

## Evidence to look for

- Task failures and retries concentrated on database read/write stages
  specifically, rather than spread evenly across the pipeline.
- Processing time spiking for database-bound stages while other stages
  stay normal — points at the database, not the pipeline's own CPU/memory.
- Retry count climbing as the pipeline repeatedly reattempts failed
  writes/reads.
- If pipeline-side CPU/memory are normal but failures persist, the
  bottleneck is more likely on the database side.

## Typical troubleshooting actions

1. Check database-side metrics (connections in use, query latency, lock
   waits) for the same time window.
2. Review the pipeline's connection pool sizing versus its concurrency.
3. Check for long-running transactions holding locks.
4. Verify credentials/connection configuration haven't drifted.
5. If pipeline resources are healthy but database calls are slow/failing,
   treat it as a downstream dependency issue rather than a pipeline
   capacity issue.
