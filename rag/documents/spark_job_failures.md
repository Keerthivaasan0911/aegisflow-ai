# Apache Spark Job Failures

## What it means

A Spark job/stage failure in a pipeline usually stems from executor loss,
memory exhaustion, or data skew during a shuffle-heavy stage.

## Common causes

- Executor OOM during a shuffle (see memory resource pressure) — often
  from skewed partitions where one task processes far more data than
  others.
- Driver OOM from collecting too much data back to the driver
  (`.collect()` on a large dataset).
- Stage retries caused by executor loss (spot instance preemption, node
  failure, or resource-manager eviction under cluster-wide pressure).
- Serialization errors from incompatible or non-serializable objects
  passed into a Spark closure.
- Long-running stages timing out due to data skew or an inefficient
  join strategy.

## Evidence to look for

- Task/executor failures clustering around specific stages, especially
  shuffle stages.
- Memory pressure on executor nodes correlated with the failure.
- Retry count climbing as Spark's own stage-retry mechanism kicks in.
- Processing time spiking just before failure, consistent with a
  straggler task caused by data skew.

## Typical troubleshooting actions

1. Check the Spark UI/event log for which stage failed and why
   (OOM, fetch failure, task timeout).
2. Look for data skew — a few partitions much larger than the rest.
3. Review executor memory configuration relative to actual data volumes.
4. Avoid unnecessary `.collect()`/driver-side aggregation of large
   datasets.
5. If executor loss is infrastructure-driven, check cluster-level
   resource pressure separately from the job's own logic.
