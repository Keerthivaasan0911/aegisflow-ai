# CPU Resource Pressure

## What it means

Sustained high CPU utilization on a pipeline's compute nodes/containers
means the workload is competing for processing capacity, which slows
every stage of the pipeline (parsing, transformation, serialization,
consumer polling, etc.).

## Common causes

- The workload has genuinely outgrown its allocated CPU (data volume
  growth, added transformations).
- An inefficient operation (e.g. a poorly optimized join, regex, or
  serialization step) burning CPU disproportionately.
- Too many concurrent tasks scheduled on the same node (noisy-neighbor
  contention).
- A retry storm — failed tasks retrying rapidly and re-running expensive
  work.
- Garbage collection overhead in JVM-based systems (Spark, Kafka) under
  memory pressure, which shows up as CPU load.

## Evidence to look for

- CPU utilization consistently near or at capacity (not just a brief
  spike) alongside elevated processing time.
- Rising retry counts or task failures around the same window — CPU
  starvation often causes timeouts, which trigger retries, which use
  more CPU.
- Kafka consumer lag increasing at the same time as CPU pressure, since
  a CPU-starved consumer can't keep up with incoming messages.

## Typical troubleshooting actions

1. Identify whether CPU pressure is workload growth (needs more
   capacity) or an inefficient operation (needs optimization).
2. Check for co-located jobs/containers competing for the same CPU.
3. Review recent code/config changes around the time pressure started.
4. If retries are amplifying the load, address the underlying failure
   causing the retries rather than only adding capacity.
5. Consider horizontal scaling (more workers) vs. vertical scaling (more
   CPU per worker) based on whether the bottleneck is parallelizable.
