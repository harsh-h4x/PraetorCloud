# Local API latency benchmark

A reproducible latency measurement for the actual FastAPI/Uvicorn service,
using a newly initialized temporary SQLite database and synthetic normalized plan
records. This is not a load test against a hosted service or third-party system.

## Measured run

Recorded 27 December 2026, 12:53:09 UTC. Environment reported Linux 6.18.64/x86_64,
9 logical CPUs visible to Python (not a dedicated or guaranteed CPU allocation),
Python 3.12.16, FastAPI 0.141.1, Uvicorn 0.52.1, SQLite 3.55.0.
One server process with one worker and one sequential HTTP/1.1 loopback client.
No outbound public-provider requests.

| Operation | Samples | Median (ms) | p95 (ms) | Mean (ms) | Max (ms) |
|---|---:|---:|---:|---:|---:|
| Create normalized plan review | 50 | 1.732 | 1.978 | 2.023 | 15.999 |
| List 20 saved reviews | 50 | 1.438 | 1.827 | 1.473 | 1.960 |
| Retrieve a saved review | 50 | 1.146 | 1.356 | 1.163 | 1.646 |
| Export review evidence | 50 | 1.274 | 2.317 | 1.416 | 3.758 |
| Read cached public-service context (empty cache) | 50 | 1.160 | 1.415 | 1.187 | 1.483 |

**250 measured requests, 0 unexpected HTTP results.** There were five unmeasured
warm-up requests per operation. The write phase created 55 records (including
warm-ups), then all read phases used the fixed population. SQLite file size was
143,360 bytes at inspection; this is not an estimate of long-term storage cost.
The [complete measured JSON](benchmark-result.json) includes min, max, mean,
median and p95 latency, sample sizes, environment and timestamps.

## Reproduce

From repository root:

```sh
python -m pip install -r requirements-service.txt
python benchmarks/local_api.py --samples 50
```

The script starts the actual `main:app` Uvicorn entrypoint on a randomly selected
loopback port and bootstraps one ephemeral synthetic organization. An HTTP client
reuses a connection and measures elapsed time from request initiation to reading
the complete response body, using Python's monotonic nanosecond counter. JSON
decoding to verify response content happens after timing. p95 uses nearest-rank
order statistics; median uses the conventional middle-value median. Setup,
warm-ups, and shutdown are excluded from per-request observations.

The benchmark has no target URL setting, caps sample count at 100 per operation,
uses only loopback, and cleans up the temporary database and server process.
An unexpected HTTP status, oversized response or incorrect synthetic review value
aborts the run rather than reporting success.

## Interpretation

The run illustrates small-record, single-client latency for the local SQLite
development path. It does not establish throughput, concurrency behavior,
production performance, cold start, PostgreSQL performance, cloud cost,
service-level objectives or public-provider health-fetch latency. Results are
from one run on a shared environment; repeat on your machine and treat differences
as observations, not regression guarantees. Hosted performance requires a
separately controlled and authorized test using a dedicated demonstration database.
