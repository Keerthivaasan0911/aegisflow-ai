# Memory Resource Pressure

## What it means

High memory utilization on a pipeline's nodes/containers risks slow
garbage collection, swapping, or out-of-memory (OOM) kills, any of which
can stall or crash a running task.

## Common causes

- Large in-memory buffers/batches (e.g. a Spark shuffle, a large batch
  read, or an unbounded queue) sized larger than available memory.
- A memory leak in long-running consumer/worker processes.
- Skewed data (a few very large records or partitions) blowing past the
  typical memory footprint.
- Too many concurrent tasks on a shared node exhausting combined memory.
- JVM heap misconfiguration (too small a heap causing excessive GC, or
  too large a heap causing long GC pauses) in Spark/Kafka-based
  components.

## Evidence to look for

- Memory utilization sustained near capacity, especially trending
  upward over the run's lifetime (suggests a leak or unbounded growth
  rather than a one-off spike).
- Task failures or restarts clustering around memory peaks (a classic
  OOM-kill signature).
- Elevated processing time immediately before a failure, if GC pauses
  are the proximate cause.
- Retry count increasing after task restarts caused by OOM kills.

## Typical troubleshooting actions

1. Check for OOM-kill events in container/orchestrator logs around the
   failure time.
2. Look for data skew — a small number of unusually large
   records/partitions.
3. Review batch/buffer sizes and whether they're bounded.
4. For JVM-based components, review heap size and GC behavior.
5. If memory grows steadily across a long-running process without
   plateauing, suspect a leak rather than normal working-set size.
