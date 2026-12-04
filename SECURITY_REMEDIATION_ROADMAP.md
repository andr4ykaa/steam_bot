# SteamPicBot — Security Remediation Roadmap

Date: 2026-10-25

## P0 — public-deployment blocker

| Action | Minimal change | Regression risk | Verification gate |
|---|---|---|---|
| Enforce redirect-safe outbound HTTP | Turn off automatic redirects; validate each `Location`, scheme, exact hostname, port and actually connected IP; cap hops; prevent credential forwarding; default `trust_env=False` | Steam CDN fallback/redirect behavior may change | Mock redirect/DNS matrix passes; legitimate known CDN paths pass |

No tracked-secret or tracked-database P0 exists at audited commit `b2e8e346…`: the GitHub tree contains neither `.env`, SQLite data nor generated profile images. Continue enforcing this with a release-manifest/secret check. PostgreSQL is the live database; SQLite is only an optional legacy import source.

## P1 — required before any public bot

| Action | Minimal change | Regression risk | Verification gate |
|---|---|---|---|
| Bound requester abuse | Add per-user/per-chat token bucket and concurrency caps, hard global task admission, fair queueing and explicit overload reply | Legitimate bursts may be throttled | Re-run `tests/manual/run_dos_simulation.py` with requester attribution: one-user flood is rejected before hundreds of tasks exist and cannot starve unrelated synthetic users |
| Harden Pillow boundary | Validate format, independent dimensions, aspect ratio, pixels, frames and decoded cost before conversion; apply to every remote/cache path | Some unusual legitimate artwork may be rejected | Malformed/extreme corpus is rejected within time/memory budget; normal fixtures render identically |
| Make cache limits cost-aware | Track total stored/decoded bytes and TTL in asset, render, PNG and Steam-data caches | Lower hit rate and higher upstream traffic | Deterministic byte-budget eviction and bounded RSS tests pass |
| Fix flag cache path construction | Permit only `[a-z]{2}` or use a hashed key; resolve and enforce root containment; use atomic writes | Previously cached nonstandard names may be missed | Traversal test passes on Windows and POSIX; cache migration/cleanup documented |
| Cap structured responses | Stream JSON/HTML and enforce endpoint-specific post-decompression limits and content types | Very large but valid Steam pages may fail | Oversize/chunked/compressed tests fail closed; normal maximum fixtures pass |
| Verify PostgreSQL authorization | Run disposable DB integration tests and separate migration credentials from runtime CRUD credentials | Deployment pipeline becomes two-stage | Isolation, UPSERT, rollback and erasure tests pass under least privilege |

## P2 — important hardening

| Action | Minimal change | Regression risk | Verification gate |
|---|---|---|---|
| Structured privacy-safe logging | Emit structured fields; normalize CR/LF/control characters; pseudonymize identifiers; redact URL query secrets | Dashboards/parsers need field migration | Log-injection regression passes; automated redaction tests cover all exception paths |
| Data minimization and retention | Set table/log/cache TTLs and implement documented complete erasure | Loss of analytics/history expected by users | Retention and erasure integration tests pass, including backup policy review |
| Reproducible dependencies | Add reviewed hash lock, SBOM, digest-pinned image and commit-pinned CI actions | More maintenance during upgrades | Clean hash-locked build plus SCA/SBOM policy passes |
| Production deployment manifest | Non-root/read-only where practical, resource limits, protected secrets/volumes, network isolation and restricted egress | Renderer/cache may require selected writable paths | Policy-as-code checks and restore/failover rehearsal pass |
| Separate legacy material | Move experiments/tools outside runtime distribution and make network experiments opt-in with mocks by default | Developer workflows change | Runtime artifact contains no experiment or executable tool paths |

## P3 — sustained assurance

- Add continuous URL/parser property tests and a curated malformed-image corpus.
- Add bounded chaos tests for DNS/TLS errors, cancellation, hung workers, DB disconnects and graceful shutdown.
- Record queue depth, per-user rejection, cache bytes, RSS, outbound host and decode failures without personal data.
- Schedule dependency/container scans and quarterly manual attack-chain review.
- Define security incident response for token compromise, data leakage and abusive traffic.
- Review changes to Telegram inline semantics, Steam asset hosts and Pillow security guidance before upgrades.

## Recommended implementation order

1. Fix redirect validation and add its complete mock test matrix.
2. Add per-user admission and hard task limits.
3. Harden image decoding/path containment and cost-aware caches.
4. Cap JSON/HTML and verify PostgreSQL under least privilege.
5. Complete logging/privacy/deployment/supply-chain controls.

No remediation requires or authorizes access to Daybreak. All verification can be performed locally with mocks, synthetic fixtures and a disposable database.
