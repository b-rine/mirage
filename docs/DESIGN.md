# How Mirage generates a run

## Samples

Mirage samples the same planar trajectory at the pose and IMU rates.
Each stream starts at zero and includes the endpoint when the decimal
duration times the rate is an integer.

The random walk uses seeded waypoints as control points of a uniform cubic
B-spline. This keeps the path inside the bounds and makes acceleration
continuous at the knots. Extra control points let Mirage evaluate derivatives
past the final sample. Beyond the last spline segment, the position stays
at that segment's endpoint.

Mirage computes acceleration from second differences of position and yaw rate
from changes in heading. It wraps angle differences at ±π so a turn across
that boundary does not produce a false spike.

The IMU uses the clean path. Mirage rotates acceleration from world axes
into the body frame using the inverse pose yaw before adding sensor noise.
The only sensor noise is zero-mean Gaussian noise on position, acceleration
and angular velocity. Orientation stays unchanged. The model omits gravity,
bias and drift.

## Fault timing

Fault times are seconds from the start of the scenario. A window includes
its start and excludes its end. Mirage computes sample times and window
ends from decimal inputs before rounding them to floats for comparison.

- A noise spike adds its magnitude to each noise standard deviation.
  Overlapping spikes add together.
- Dropout keeps the first sample in a window and skips every other sample
  after that. Each stream has its own count. The first matching window wins.
- Mirage splits the remaining samples into batches of up to 50 per stream.
  A network drop fails the first attempt for each batch whose time range
  overlaps the window. The client raises a transport error before sending.
- A point fault matches a batch if its time falls between the first and last
  sample, inclusive. A duplicate repeats the same batch after a successful send.
- Swaps use the original batch order. Each batch can swap at most once.
  Mirage then moves late batches to the end of their stream in relative order.

The CLI counts each event once across both streams. A dropout counts only
if it removed a sample. A spike counts only if it added noise to a sample
that was sent. One network drop window can affect many
batches, and an out-of-order event counts only if its batch swaps.
Record totals exclude duplicate sends.

## Delivery and limits

Mirage builds the whole run in memory before creating it on the backend.
Memory use grows with duration and sample rate. It sends poses first, then
IMU batches, as fast as requests complete. Late delivery changes order
without adding a timed delay.

On a transport error or unsuccessful HTTP status, the client retries a batch
up to five times, waiting 0.5 seconds between attempts. It keeps the batch ID
so a lost response cannot cause extra rows on a backend that follows the
[ingest contract](INGEST_CONTRACT.md).

If retries run out, Mirage reports the run ID and skips the end request.
Some batches may already be stored. Leaving the run open keeps that partial
capture distinguishable from a completed one. Mirage keeps no persistent queue.
Running the scenario again creates a new run.
