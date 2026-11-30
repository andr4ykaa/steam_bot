# SteamPicBot — P1 remediation verification

Initial verification: 2026-10-26
Last revalidated: 2026-11-19
Baseline commit: `b2e8e346df5bfbbff5ce81f50836b216743a85df`
State: pull request #1 on `codex/security-p1`, not yet merged or released
Daybreak boundary: no Daybreak system, account, endpoint or data was accessed

## Outcome

The concrete PoCs for redirect escape, DNS rebinding at connect time, unbounded inline task admission, extreme Pillow geometry, cached-image policy bypass, flag path traversal, unbounded HTML/JSON bodies and log-line injection now pass as positive security regressions. Legitimate same-origin Steam profile redirects are allowed without reopening cross-origin redirect SSRF. Asset, rendered-image and PNG-result caches have byte budgets; per-profile asset fan-out is capped. A real-Pillow synthetic rendering gate measures process RSS.

This is a **local P1 remediation pass**, not production certification. A release remains pending until these changes are reviewed, committed, deployed in a controlled environment and production observability is checked.

## Finding status

| ID | Baseline | Local remediation result | Residual/not verified |
|---|---|---|---|
| SEC-003 redirects/SSRF | Confirmed Medium | **Remediated locally**: automatic redirects disabled, every hop revalidated, HTML/JSON redirects restricted to the original HTTPS origin, asset redirects restricted by the asset allowlist, max 3 hops, `trust_env=False`; DNS answers fail closed on any non-public address and the socket backend connects to the validated IP literal while preserving TLS SNI | Production egress filtering remains recommended as defense in depth |
| SEC-004 admission | Confirmed Medium | **Remediated locally**: global task cap 100, per-user cap 3, requester-aware service admission, bounded rejection logs | Production fairness and Telegram platform behavior not verified |
| SEC-005 Pillow | Confirmed Medium | **Remediated locally**: common decoder for network and cached files; width, height, pixels, aspect, format and decompression-warning checks; 80 real-Pillow render iterations passed the RSS gate | Production-image corpus and long-running host behavior remain staging checks |
| SEC-006 cache memory | High-confidence Medium | **Substantially remediated locally**: byte budgets for asset bytes, decoded render images and PNG results; asset count per profile capped at 64; measured cache bytes stayed within the configured 64 MiB limit | Generic Steam-data cache remains count/TTL based |
| SEC-007 path traversal | Conditional Low | **Remediated locally**: country code must match `^[a-z]{2}$` | Upstream field-control question is no longer needed for this sink |
| SEC-008 response size | Confirmed Low | **Remediated locally**: streamed 1 MiB post-decompression cap for HTML/JSON | Endpoint-specific content-type validation is future hardening |
| SEC-009 log injection | Confirmed Low | **Remediated locally**: CR/LF/tab escaped in metric fields | Privacy/retention policy remains operational work |
| SEC-010 supply/release | Hardening | **Substantially improved locally**: hash-locked production and audit dependencies, SoupSieve >=4, `pip-audit` CI, immutable action SHAs, Dependabot, CODEOWNERS, SECURITY policy, and release path gate | SBOM, container image digest and repository branch protection remain open |
| SEC-011 privacy | Hardening | Open | Retention, full erasure and backups need production policy |
| SEC-012 deployment | Not verified | **Improved locally**: Docker preserves the legacy `steam_bot` bootstrap role and uses a separate `steam_bot_app` runtime role with explicit `NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION` restrictions; the upgrade transfers only application-object ownership and CI runs the real repository initializer before and after migration | Production manifest and effective production privileges remain unverified |

## Risk classification clarification

The numeric values in `SECURITY_FINDINGS.json` are CVSS 3.1 **base scores**. The report's Severity field is a separate **project-risk severity** that incorporates demonstrated reachability and existing platform/application controls. For example, SEC-004 has CVSS base 7.5/High but was rated project-risk Medium because render concurrency and queue size were already bounded and the simulation demonstrated degradation rather than a crash. This distinction should be encoded as separate fields in the next machine-readable report revision.

## Verification evidence

- Full local suite: 75 tests discovered; 71 passed and 4 PostgreSQL integration tests skipped because `PG_TEST_DATABASE_URL` was not configured; zero failures and zero expected failures.
- Python: 3.14.7 on Windows.
- HTTP tests use `httpx.MockTransport`; database authorization tests use fake asyncpg-like connections.
- A real in-memory 9000×1 PNG is rejected before conversion/resize. Mock geometry tests cover 24,000,000×1 for both network and cached-file paths.
- One-requester load: 500 submitted, 3 completed, 497 rejected before queue growth, peak 3 background tasks, no unexpected/lingering tasks.
- 500-requester load: 500 submitted, 100 completed, 400 rejected before task creation, peak 100 background tasks, peak render queue 97, no unexpected/lingering tasks.
- Hash-locked dependency audit: `No known vulnerabilities found`; the resolved SoupSieve version is 4.1.2.
- DNS pinning regressions reject private-only and mixed public/private answers and prove that both sync and async socket backends receive the validated IP literal instead of the hostname.
- Real Pillow RSS gate: 80 unique full renders, 64 MiB decoded-image cache budget, 49.48 MiB baseline RSS, 110.25 MiB peak RSS, 60.77 MiB peak growth, 60.38 MiB final growth; pass thresholds were 192 MiB peak growth and 128 MiB final growth. Assets were deterministic in-memory PNGs and no network was used.

## Remaining gates

1. Confirm the updated pull-request workflow passes all four PostgreSQL integration tests against its disposable PostgreSQL service; do not point them at production.
2. Repeat the RSS gate with the intended production Pillow build and an approved fixed staging image corpus before release.
3. Keep an outbound firewall/egress policy in production as defense in depth for the in-process DNS pinning control.
4. Review/merge the pull request and build a clean source artifact through `scripts/build_release.py`.
5. Generate an SBOM, pin the production container image by digest, enable branch protection and review the production deployment manifest.
