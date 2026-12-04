# SteamPicBot — Controlled Local DoS Simulation

Date: 2026-10-26
Harness: `tests/manual/run_dos_simulation.py`

## Safety boundary

The simulation used synthetic valid-shaped Steam IDs and a bounded mock renderer. It made no requests to Steam, Telegram, Daybreak, PostgreSQL or any network endpoint. It did not target a running bot or production process. The harness enforces caps of 5,000 requests, 64 render workers, 64 KiB mock payloads and 120 seconds.

## Results

### Run A — short queue timeout, unique versus duplicate inputs

Configuration: 500 requests, 500 unique IDs, render concurrency 3, queue size 100, queue timeout 50 ms, mock render 25 ms, 16 KiB result.

| Metric | Unique IDs | Same ID repeated |
|---|---:|---:|
| Requests | 500 | 500 |
| Completed | 106 | 500 |
| Queue timeouts | 394 | 0 |
| Peak background tasks | 500 | 500 |
| Peak render queue | 100 | 0 |
| Maximum active renders | 3 | 1 |
| Actual render calls | 106 | 1 |
| Single-flight joins | 0 | 499 |
| p50 latency | 87.06 ms | 42.82 ms |
| p95 latency | 889.38 ms | 48.47 ms |
| p99 latency | 1,092.23 ms | 49.04 ms |
| Elapsed | 1.168 s | 0.062 s |
| Unexpected errors | 0 | 0 |
| Lingering background tasks | 0 | 0 |
| Tracemalloc peak | 3.15 MiB | 1.95 MiB |

### Run B — production-like queue timeout

Configuration: 500 unique requests, render concurrency 3, queue size 100, queue timeout 5 seconds, mock render 250 ms, 16 KiB result.

| Metric | Result |
|---|---:|
| Completed | 160 |
| Queue timeouts | 340 |
| Completion ratio | 32% |
| Rejection/timeout ratio | 68% |
| Peak background tasks | 500 |
| Peak render queue | 100 |
| Maximum active renders | 3 |
| p50 latency | 5,027.30 ms |
| p95 latency | 11,499.12 ms |
| p99 latency | 13,289.81 ms |
| Elapsed | 13.805 s |
| Unexpected errors | 0 |
| Lingering background tasks | 0 |
| Tracemalloc peak | 3.03 MiB |

RSS values were unavailable because `psutil` is not installed. `tracemalloc` measures Python allocations only and does not represent Pillow/native allocations.

## Security interpretation

Confirmed working controls:

- Render concurrency never exceeded three.
- Render queue never exceeded 100.
- New jobs eventually failed with a bounded timeout instead of growing the render queue indefinitely.
- Duplicate requests were collapsed by single-flight: 500 callers caused one render.
- Shutdown/normal completion left no registered background tasks.
- No unexpected exception or process crash occurred.

Confirmed weakness:

- All 500 requests became event-loop background tasks before render admission.
- Unique inputs defeat single-flight and let one source occupy shared queue/worker capacity.
- With production-like queue timeout, median caller latency reached about five seconds and p95 reached 11.5 seconds while 68% of requests timed out.
- `ProfileGenerationService` has no requester identity, so it cannot provide per-user quotas or fairness. A single Telegram account can be indistinguishable from 500 independent requesters at this layer.

This is a reproducible local service-degradation PoC, not proof of a production crash. Telegram platform throttling, real HTTP latency, Pillow/native memory, asset caches and host resource limits were not modeled. Real rendering would normally be slower and more memory-intensive, but that must not be represented as measured fact.

## Post-remediation acceptance runs

The same local harness was rerun after adding global and per-user background-task admission plus requester-aware service admission. These runs still use a mock renderer and therefore prove admission/backpressure behavior, not real Pillow RSS or production throughput.

### Run C — 500 requests from one synthetic requester

Configuration: 500 unique requests, per-user cap 3, global cap 100, render concurrency 3, queue 100, mock render 250 ms.

| Metric | Unique inputs | Same input repeated |
|---|---:|---:|
| Completed | 3 | 3 |
| Rejected before task/queue growth | 497 | 497 |
| Peak background tasks | 3 | 3 |
| Peak render queue | 0 | 0 |
| Maximum active renders | 3 | 1 |
| Actual render calls | 3 | 1 |
| Single-flight joins | 0 | 2 |
| Unexpected errors | 0 | 0 |
| Lingering tasks | 0 | 0 |

### Run D — 500 distinct synthetic requesters

Configuration: 500 unique requests, global background cap 100, render concurrency 3, queue 100, mock render 100 ms.

| Metric | Result |
|---|---:|
| Completed | 100 |
| Rejected before task creation | 400 |
| Peak background tasks | 100 |
| Peak render queue | 97 |
| Maximum active renders | 3 |
| Unexpected errors | 0 |
| Lingering tasks | 0 |

Acceptance result: **PASS** for the bounded-admission invariant. Fair scheduling under sustained multi-user production traffic, real renderer RSS and end-to-end Telegram rate behavior remain NOT VERIFIED.

## Reproduction

```powershell
.\.venv\Scripts\python.exe -u tests/manual/run_dos_simulation.py `
  --requests 500 `
  --unique-ids 500 `
  --render-concurrency 3 `
  --queue-size 100 `
  --queue-timeout-ms 5000 `
  --render-delay-ms 250 `
  --png-kb 16 `
  --max-seconds 30 `
  --scenario unique
```

## Remediation acceptance criteria

After adding per-user admission limits, repeat the same run with all requests attributed to one synthetic requester and then with multiple requesters. The single requester must be capped before hundreds of tasks are created, while unrelated requesters retain bounded latency. Global queue, worker and cleanup invariants must continue to pass.
