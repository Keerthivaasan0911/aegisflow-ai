# Processing Time Delays

## What it means

Rising processing time — how long a pipeline stage/task takes to
complete — is often the earliest observable signal that something is
degrading, before it escalates into outright failures.

## Common causes

- Increasing data volume without a corresponding increase in capacity.
- CPU or memory pressure slowing execution (see those documents).
- A downstream dependency (database, API, another service) responding
  slowly, which the task waits on.
- Inefficient queries, joins, or transformations that scale poorly with
  input size.
- Lock contention or serialization bottlenecks when multiple tasks
  write to the same resource.

## Evidence to look for

- Processing time trending upward over multiple runs, not just a single
  outlier run.
- Concurrent CPU/memory pressure suggesting a resource-bound cause.
- Concurrent Kafka lag growth, since slow processing directly causes a
  consumer to fall behind.
- Task failures appearing only after processing time crosses a timeout
  threshold — implying the delay itself is the proximate trigger for
  failures, not a separate issue.

## Typical troubleshooting actions

1. Compare current processing time against historical baseline for the
   same task/data volume.
2. Check whether a specific downstream dependency has become slow.
3. Profile the task to find which stage contributes most of the time.
4. Check for resource pressure (CPU/memory) as a root cause of the
   slowdown.
5. If volume growth is the driver, plan capacity accordingly rather than
   treating each slow run as an isolated incident.
