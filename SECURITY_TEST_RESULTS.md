# SteamPicBot — security test results

Initial run: 2026-10-26
Last revalidated: 2026-11-14
Python: 3.14.7
Baseline commit: `b2e8e346df5bfbbff5ce81f50836b216743a85df` plus local remediation changes

## Commands and results

```text
python -m unittest discover -s tests -p "test_*.py" -v
Ran 68 tests in 0.983s
OK (skipped=4)
```

The four skips are the existing disposable-PostgreSQL integration cases guarded by `PG_TEST_DATABASE_URL`. No production database was contacted.

The 68 discovered tests include the three release-safety cases and six DNS/IP-pinning cases.

```text
.\.venv\Scripts\python.exe scripts\build_release.py --check-only
Release path check passed for 380 tracked files
```

```text
python -m compileall -q src tests
exit=0

ruff check --select F,E9 <changed Python files>
All checks passed
```

## Local load acceptance summary

The exact harness and configuration are in `tests/manual/run_dos_simulation.py` and `DOS_SIMULATION_RESULTS.md`. Both runs report `network_used: false`.

| Scenario | Submitted | Completed | Admission rejected | Peak tasks | Peak queue | Unexpected | Lingering |
|---|---:|---:|---:|---:|---:|---:|---:|
| One user, unique inputs | 500 | 3 | 497 | 3 | 0 | 0 | 0 |
| One user, duplicate input | 500 | 3 | 497 | 3 | 0 | 0 | 0 |
| 500 users, unique inputs | 500 | 100 | 400 | 100 | 97 | 0 | 0 |

These are deterministic mock-renderer admission tests. They do not represent real Steam/Telegram throughput or native Pillow memory consumption.

## Real Pillow RSS gate

```text
python tests/manual/run_pillow_rss_test.py --iterations 80 --cache-mb 64
baseline RSS: 44.56 MiB
peak RSS: 105.66 MiB
peak growth: 61.11 MiB
final growth: 60.99 MiB
cache image bytes: 65,640,000
passed: true
```

This gate uses deterministic in-memory PNGs and the real renderer/Pillow decode,
resize and composite paths. It performs no network or database access. It is a
bounded native-memory measurement, not a claim about production traffic.
