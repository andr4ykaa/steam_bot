# SteamPicBot — P1 remediation verification

Initial verification: 2026-10-26
Last revalidated: 2026-11-14
Baseline commit: `b2e8e346df5bfbbff5ce81f50836b216743a85df`
State: committed on `codex/security-p1`, not yet merged or released
Daybreak boundary: no Daybreak system, account, endpoint or data was accessed

## Outcome

The concrete PoCs for redirect escape, unbounded inline task admission, extreme Pillow geometry, cached-image policy bypass, flag path traversal, unbounded HTML/JSON bodies and log-line injection now pass as positive security regressions. Asset, rendered-image and PNG-result caches have byte budgets; per-profile asset fan-out is capped.

This is a **local P1 remediation pass**, not production certification. A release remains pending until these changes are reviewed, committed, deployed in a controlled environment and production observability is checked.

## Finding status

| ID | Baseline | Local remediation result | Residual/not verified |
|---|---|---|---|
| SEC-003 redirects/SSRF | Confirmed Medium | **Specific redirect PoC closed**: automatic redirects disabled, every hop revalidated, HTTPS/host/port/userinfo policy, max 3 hops, `trust_env=False` | Connected-IP binding and DNS-rebinding resistance are not fully verified |
| SEC-004 admission | Confirmed Medium | **Remediated locally**: global task cap 100, per-user cap 3, requester-aware service admission, bounded rejection logs | Production fairness and Telegram platform behavior not verified |
| SEC-005 Pillow | Confirmed Medium | **Remediated locally**: common decoder for network and cached files; width, height, pixels, aspect, format and decompression-warning checks | Real sustained RSS under production images not measured |
| SEC-006 cache memory | High-confidence Medium | **Substantially remediated locally**: byte budgets for asset bytes, decoded render images and PNG results; asset count per profile capped at 64 | Generic Steam-data cache remains count/TTL based; native allocator RSS not measured |
| SEC-007 path traversal | Conditional Low | **Remediated locally**: country code must match `^[a-z]{2}$` | Upstream field-control question is no longer needed for this sink |
| SEC-008 response size | Confirmed Low | **Remediated locally**: streamed 1 MiB post-decompression cap for HTML/JSON | Endpoint-specific content-type validation is future hardening |
| SEC-009 log injection | Confirmed Low | **Remediated locally**: CR/LF/tab escaped in metric fields | Privacy/retention policy remains operational work |
| SEC-010 supply/release | Hardening | **Improved locally**: release gate rejects dirty trees and tracked DB/exe/generated/cache artifacts | Dependency lock/SBOM/image digests remain open |
| SEC-011 privacy | Hardening | Open | Retention, full erasure and backups need production policy |
| SEC-012 deployment | Not verified | Open | Production manifest and controls were not supplied |

## Risk classification clarification

The numeric values in `SECURITY_FINDINGS.json` are CVSS 3.1 **base scores**. The report's Severity field is a separate **project-risk severity** that incorporates demonstrated reachability and existing platform/application controls. For example, SEC-004 has CVSS base 7.5/High but was rated project-risk Medium because render concurrency and queue size were already bounded and the simulation demonstrated degradation rather than a crash. This distinction should be encoded as separate fields in the next machine-readable report revision.

## Verification evidence

- Full local suite: 63 tests discovered; 59 passed and 4 PostgreSQL integration tests skipped because `PG_TEST_DATABASE_URL` was not configured; zero failures and zero expected failures.
- Python: 3.14.7 on Windows.
- HTTP tests use `httpx.MockTransport`; database authorization tests use fake asyncpg-like connections.
- A real in-memory 9000×1 PNG is rejected before conversion/resize. Mock geometry tests cover 24,000,000×1 for both network and cached-file paths.
- One-requester load: 500 submitted, 3 completed, 497 rejected before queue growth, peak 3 background tasks, no unexpected/lingering tasks.
- 500-requester load: 500 submitted, 100 completed, 400 rejected before task creation, peak 100 background tasks, peak render queue 97, no unexpected/lingering tasks.
- Release path check passed against 380 tracked files.

## Remaining gates

1. Run the four PostgreSQL integration tests against a disposable PostgreSQL instance; do not point them at production.
2. Measure process RSS with real Pillow rendering in an isolated staging environment and fixed public test assets.
3. Add connected-IP/DNS-rebinding enforcement or an egress proxy/firewall policy for asset fetches.
4. Commit/review the changes and build a clean source artifact through `scripts/build_release.py`.
5. Generate dependency lock hashes/SBOM and review the production deployment manifest.
