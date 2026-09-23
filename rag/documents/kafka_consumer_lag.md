# Kafka Consumer Lag

## What it means

Consumer lag is the difference between the latest offset produced to a
Kafka topic partition and the offset the consumer group has committed.
Rising lag means the consumer is falling behind the producer.

## Common causes

- Consumer processing is slower than the incoming message rate
  (undersized consumer group, expensive per-message processing, or a
  slow downstream dependency such as a database write).
- Insufficient partitions or consumer instances to parallelize
  consumption.
- Frequent consumer group rebalances (e.g. from unstable network,
  aggressive `session.timeout.ms`, or consumers crash-looping).
- A downstream sink (database, API, another topic) that is itself under
  load, backing up the consumer.
- Garbage collection pauses or CPU starvation on the consumer host
  slowing message processing.

## Evidence to look for

- Lag increasing steadily over time (vs. a brief, self-recovering spike).
- High CPU or memory utilization on the consumer process at the same
  time lag is rising.
- Elevated retry counts or task failures correlated with the lag
  increase, suggesting the consumer is erroring and re-processing.
- Elevated processing time per batch/message.

## Typical troubleshooting actions

1. Check consumer group health and rebalance frequency.
2. Compare message production rate vs. consumption rate for the topic.
3. Scale out consumer instances or increase partition count if
   consumption is the bottleneck.
4. Profile the consumer's per-message processing path for slow
   downstream calls.
5. Check for CPU/memory pressure on the consumer host — see resource
   pressure documents.
6. If lag is caused by a burst rather than sustained load, confirm it
   recovers once the burst subsides.
