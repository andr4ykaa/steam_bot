# KILLCRITIC Security Audit — SteamPicBot

> **Remediation update (2026-10-26):** this document preserves the baseline audit of commit `b2e8e346`. P1 fixes are currently present in the local working tree and verified in `SECURITY_REMEDIATION_VERIFICATION.md`; they are not yet part of the audited commit or a published release. The separately supplied `steam_bot(1).zip` failed the public-release audit documented in `ZIP_AUDIT.md`.

Audit date: 2026-10-25
Audited target: GitHub repository `https://github.com/andr4ykaa/steam_bot`, commit `b2e8e346df5bfbbff5ce81f50836b216743a85df`
Release verdict: **CONDITIONAL PASS**
Security score: **62/100**

> Scope boundary: this audit did not access, query or interact with Daybreak infrastructure, accounts, APIs, endpoints or data. The GitHub `main` SHA was verified read-only and matched local `origin/main`. Tests used the matching checkout, public vendor documentation, mocks and synthetic fixtures. Repository visibility is not assumed. Real Telegram/Steam credentials were not used or validated.

## 1. Executive summary

The application has several meaningful controls: parameterized PostgreSQL operations, ownership predicates on history queries, HTML escaping in user-facing Telegram paths, an initial exact-host asset allowlist, streamed size limits for binary assets, bounded render concurrency, a bounded global render queue, single-flight deduplication and retry rules that avoid replaying ambiguous send operations. The installed application dependency set had no known advisory in `pip-audit` on the audit date.

The live database is **PostgreSQL through asyncpg**. SQLite is not used by the running bot; it appears only in the documented optional one-time migration utility for older installations. The ignored local `.sqlite3` file, local `.env`, generated images and untracked tools are not present in the audited GitHub commit and are therefore not findings against the tracked repository state.

No Critical or High finding was substantiated in the audited GitHub commit. The application nevertheless violates important defense invariants: redirects leave the validated asset origin without revalidation, inline background-task creation has no admission cap, image validation permits extreme geometry, caches are limited by item count rather than memory cost, JSON/HTML bodies are unbounded after decompression, and log fields accept newline injection. Redirect SSRF is rated Medium because the mock PoC proves missing hop validation, while normal Telegram users were not shown to control a Valve CDN redirect. Country-code traversal is Low/Conditional for the same reason.

Immediate decision: the reviewed GitHub source commit is conditionally acceptable, but a public bot deployment should wait for redirect validation, per-user admission/fairness, hard task limits, image/caching hardening and a reviewed production deployment. Continue keeping `.env`, runtime databases, generated images and caches outside Git.

## 2. Scope and limitations

### Included

- Python application code under `src/`, startup code and configuration.
- Telegram handlers, callbacks, inline state, rendering and service notifications.
- Steam API/HTML clients, URL handling, asset cache and Pillow renderer.
- PostgreSQL repository, schema initialization and optional one-time SQLite-to-PostgreSQL migration code.
- Tests, scripts, experiments, Docker Compose, workflow/release and dependency inputs.
- Git tracked history for credential-pattern checks.
- Published Git tree at the verified commit. Ignored/untracked local files were checked only to ensure they were absent from GitHub.

### Deliberately excluded or not verified

- Daybreak: no consent was available and no Daybreak territory was entered.
- Real Steam/Telegram traffic, token validity and attacks against either platform.
- Production PostgreSQL contents or mutation; no production connection was attempted.
- Container build/runtime and Trivy image/filesystem scan: Docker/Trivy were unavailable.
- Production infrastructure: only a local PostgreSQL Compose service was supplied.
- PostgreSQL integration cases: four tests were skipped because no disposable `PG_TEST_DATABASE_URL` was configured.
- Current GitHub Actions run status was NOT VERIFIED: unauthenticated GitHub API access returned 404, while read-only Git transport confirmed the branch SHA. The workflow definition itself was reviewed and provisions disposable PostgreSQL on Python 3.11/3.13.
- Real DNS rebinding, cloud metadata access, slowloris and resource exhaustion against external systems; only local mocks were used.
- Runtime contents of the deployed PostgreSQL service, backups and production logs.

Where evidence is insufficient, this report says **NOT VERIFIED** rather than PASS.

## 3. Method and evidence standard

The review combined full-code tracing, trust-boundary analysis, local static analysis, dependency audit, no-ignore secret pattern scanning, tracked-history inspection and deterministic negative tests. A scanner result was never treated as an exploit by itself.

Statuses used:

- **CONFIRMED** — a defect or violated security invariant was reproduced safely.
- **HIGH CONFIDENCE** — code path and impact are well supported, but a destructive/full-scale reproduction was intentionally omitted.
- **CONDITIONAL** — the sink exists, but exploitation requires an external precondition not established in the normal product route.
- **HARDENING** — useful protection without a demonstrated present exploit.
- **FALSE POSITIVE** — a suspicion was disproved or made non-security-relevant by context.
- **NOT VERIFIED** — evidence is insufficient.

Severity reflects realistic reachability and controls, not the most alarming possible CWE label. CVSS values are supplementary.

### Published-versus-local clarification

The remote `main` reference resolved to `b2e8e346df5bfbbff5ce81f50836b216743a85df`, exactly matching local `origin/main` and `HEAD` at verification time. `git ls-tree`/`git ls-files` confirmed that `.env`, `src/database_logics/steam_bot.sqlite3`, `src/generated/`, `experiments/steam_logics/test.py` and `cloc-2.08.exe` are not part of that commit. The first four are ignored by repository rules where applicable; `cloc-2.08.exe` is merely an untracked local file.

Consequently, local credential-shaped values and legacy/runtime data are hygiene observations for the workstation, not GitHub vulnerabilities and not release blockers for this commit. No rotation claim is made solely because those private local files exist. Rotation is warranted only if the local files were actually shared or otherwise exposed.

## 4. Architecture, assets and threat model

### Data-flow diagram

```text
Untrusted Telegram user / group / inline context
        |
        | text, callback_data, inline query, Telegram metadata
        v
aiogram router, filters, handlers, middleware
        |  validation/escaping varies by route
        v
ProfileGenerationService -----> PostgreSQL
        |                       user/chat/profile/history data
        | bounded global queue, single-flight, thread pool
        v
Steam API + Steam Community HTML
        | API key, JSON/HTML, external asset URLs
        v
HTTP client -> asset allowlist -> memory/disk caches
        | redirects currently auto-followed without hop revalidation
        v
Pillow renderer -> generated PNG -> Telegram Bot API
        |
        +---- metrics/logs and optional service-chat notifications
```

### Security assets

- Telegram bot token, Steam Web API keys and PostgreSQL credentials.
- Telegram user/chat identifiers, names, usernames, chat titles and context identifiers.
- Steam identifiers, profile metadata, history, location and ban-related fields.
- Generated profile images, cached external assets and operational logs.
- Bot availability: render workers, event loop, HTTP connection pool, memory and disk.

### Trust boundaries and controls

| Transition | Untrusted data | Existing control | Principal gap |
|---|---|---|---|
| Telegram → handlers | text, inline query, callback payload, identity/context | aiogram parsing, action filters, selected normalization, HTML escaping | no per-user admission/fairness; background task registry unbounded |
| Handler → Steam lookup | Steam ID/vanity/profile URL | parser extracts known forms; API endpoints are constructed internally | large/pathological upstream responses still affect parser/memory |
| Steam response → asset fetch | JSON/HTML fields and asset URL | HTTPS exact/suffix host allowlist on initial URL; 16 MiB binary cap | redirect hops, connected IP and proxy environment not validated |
| Asset → Pillow | compressed bytes and cached files | 25M pixel-area check on remote helper | independent dimensions/aspect/frames/decoded bytes and all-path coverage missing |
| Handler → PostgreSQL | Telegram/Steam values | asyncpg positional parameters; owner predicates | production least privilege/SSL/retention not supplied |
| Data → Telegram HTML | names, input, errors | `html.escape` in reviewed output paths | length/privacy policy requires operational controls |
| Data → logs/service chat | profile input, IDs, errors | service message HTML escaping; HTTP safe-URL masking in normal errors | CR/LF log injection, excessive identifiers, retention unspecified |

### Attacker models evaluated

- Anonymous/ordinary Telegram user issuing messages, callbacks and inline queries.
- Group participant pressing another user's public inline button.
- One user generating many distinct profile requests or force-refresh variants.
- Owner of a Steam profile controlling the fields Steam permits them to edit.
- Malicious/compromised upstream response in a mock transport.
- Reader of a mistakenly published workspace/archive.
- Operator deploying with unsafe proxy, secrets, database or container settings.

## 5. Detailed findings

### SEC-003 — Redirect targets bypass asset URL validation

- **Severity / confidence / status:** Medium / High / CONFIRMED invariant; CONDITIONAL end-to-end exploit
- **CWE / CVSS:** CWE-918; CVSS 3.1 `AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N` = 5.9
- **Files/functions:** `http_client.py:39-52`, `asset_cache.py:49-90,153`; `_create_client`, `_create_async_client`, `AsyncAssetCache.get`, `_fetch_with_fallbacks`, `_is_allowed_asset_url`
- **Boundary:** Steam-controlled asset URL → outbound network
- **Attacker-controlled input:** a redirect response from an initially allowlisted asset origin. Normal user control over such a Valve response was not established.
- **Attack path:** allowlisted HTTPS URL → `_is_allowed_asset_url` passes → `follow_redirects=True` → direct or multi-hop mocked redirect to HTTP link-local/loopback host → response bytes returned.
- **Sink:** `httpx` outbound connection.
- **Existing protection:** initial URL must use HTTPS and match expected Steam CDN hostnames; asset body is streamed and capped at 16 MiB; HTTP timeouts and pool limits exist.
- **Bypass:** `Location` targets are followed inside `httpx` without re-entering the allowlist. Connected IP is not validated. Stage-two configuration testing also confirmed the created client has `trust_env=True`.
- **PoC:** direct and multi-hop tests in `test_security_regressions.py` and `test_security_stage2.py` use `MockTransport`; they perform no real network request.
- **Actual / expected:** current code requests the forbidden mock URL and returns bytes; safe code must reject before dispatch.
- **Impact:** conditional internal-resource read/interaction and credential-routing risk. The Steam API key is not normally appended to asset URLs, limiting this chain.
- **Fix:** manual redirect loop with a small cap; validate scheme, exact host, port and each resolved/connected address; block local/private/special ranges; prevent host-changing credential forwarding; use `trust_env=False` unless a trusted proxy is explicitly configured.
- **Side effects:** legitimate CDN changes/redirects will require allowlist maintenance.
- **Regression:** cover single/multi-hop, downgrade, IPv4/IPv6, trailing dot, IDNA, userinfo, unusual ports and DNS rebinding-resistant connection behavior.

### SEC-004 — Unbounded inline background tasks and no per-user admission

- **Severity / confidence / status:** Medium / High / CONFIRMED
- **CWE:** CWE-400, CWE-770
- **Files/functions:** `background_tasks.py:10-54`, `inline.py:137`, `config.py:95`; `BackgroundTaskRegistry.create`
- **Boundary:** anonymous Telegram traffic → event-loop tasks/render capacity
- **Input/path/sink:** many distinct inline/profile requests → task creation and global render queue → memory, task scheduler and shared workers.
- **Existing protection:** render queue max 100, default concurrency 3, bounded thread pool, distinct queue/render timeouts and single-flight for identical normalized input. Timed-out thread work correctly retains its worker slot until actual completion, preventing hidden oversubscription.
- **Bypass:** background tasks are created before/around the bounded expensive stage with no hard registry admission; distinct profile inputs bypass single-flight; no requester identity is available to fair scheduling.
- **PoC:** `test_inline_background_registry_has_a_hard_admission_limit` created 250 waiting tasks. A separate controlled harness then submitted 500 synthetic requests without network access.
- **Actual / expected:** with 500 unique inputs, concurrency 3, queue 100, a 5-second queue timeout and 250-ms mock render, 160 completed and 340 timed out; p50 latency was 5.0 seconds and p95 11.5 seconds. Peak background tasks reached 500 while queue and active renders correctly stayed at 100 and 3. There were no unexpected errors or lingering tasks. With 500 duplicate inputs, single-flight produced one render and all callers completed. Expected safe behavior adds per-user admission before hundreds of tasks exist while preserving these global controls.
- **Impact:** queue starvation and availability loss for other users. Telegram platform throttling and the global queue reduce severity.
- **Fix:** per-user/chat token bucket, per-user concurrency, bounded registry, fair queueing, overload response and retry budget.
- **Side effects:** legitimate bursts may be throttled; limits require telemetry/tuning.
- **Regression:** one-user flood must not starve a second synthetic user; task and queue counts must never exceed declared limits.

### SEC-005 — Incomplete Pillow geometry and path coverage

- **Severity / confidence / status:** Medium / High / CONFIRMED invariant; CONDITIONAL remote exploit
- **CWE / CVSS:** CWE-400, CWE-770; 5.9
- **Files/functions:** `renderer.py:288-308,371-388`; `_open_remote_image`, `_load_flag`
- **Boundary:** compressed/upstream image → decoder, conversion and resize memory
- **Input/path/sink:** image dimensions/content → `Image.open` → area check → `convert`/`resize`.
- **Existing protection:** remote image area above 25,000,000 pixels is rejected; asset downloads are capped at 16 MiB; current Pillow is 13.0.0.
- **Bypass:** area alone permits extreme independent dimensions/aspect ratios, e.g. `24,000,000 x 1`; local cached flag loading follows another path. A 25M RGBA buffer is roughly 100 MB before copies/overhead.
- **PoC:** mocked extreme dimensions passed the remote guard in `test_remote_image_rejects_extreme_dimensions_even_below_pixel_cap`; a second-stage regression proved the cached-file loader accepts the same geometry without applying that guard at all.
- **Actual / expected:** conversion was reached; safe behavior is rejection before conversion/resize.
- **Impact:** worker memory/CPU exhaustion; multiple concurrent images and caches amplify it.
- **Fix:** cap width, height, area, aspect, frames, allowed formats and decoded bytes; treat Pillow bomb warnings as errors; validate before `load`/`convert` and on every cache path.
- **Side effects:** unusual legitimate images may be rejected; thresholds should match final card geometry.
- **Regression:** malformed/extreme corpus with deterministic time/RSS limits.

### SEC-006 — Cache capacity does not bound memory cost

- **Severity / confidence / status:** Medium / High / HIGH CONFIDENCE
- **CWE:** CWE-400, CWE-770
- **Files:** `asset_cache.py:34,127-136`, `renderer.py:86-124`, `config.py:99-155`
- **Boundary:** many unique Steam/profile assets → process memory/disk
- **Path/sink:** distinct public profiles → unique URLs/HTML/data → count-bounded LRU caches → resident memory.
- **Existing protection:** entry-count caps, TTLs for several caches and a 512 MiB disk cleanup target.
- **Gap:** bytes and decoded-image cost are not part of admission/eviction. `256 * 16 MiB` gives a rough 4 GiB theoretical asset-byte ceiling before image/Python overhead. The render-image and 4,096-entry Steam-data caches create additional pressure.
- **Verification:** design-level bound is confirmed; destructive OOM was intentionally not attempted, so practical exploitation remains HIGH CONFIDENCE rather than CONFIRMED.
- **Impact:** memory pressure, swapping, OOM and bot outage.
- **Fix:** coordinated byte-cost budgets, endpoint/entry caps, TTL, admission rejection and RSS/cache metrics.
- **Side effects:** lower hit rates and more upstream requests.
- **Regression:** deterministic byte-budget eviction and post-load memory recovery test.

### SEC-007 — Country code can escape the flag cache directory

- **Severity / confidence / status:** Low / Medium / CONDITIONAL
- **CWE:** CWE-22
- **File/function:** `renderer.py:371-388`; `_load_flag`
- **Boundary:** Steam profile field → local filesystem path
- **Path/sink:** `loccountrycode` → `FLAGS_DIR / f"{code}.gif"` → open/write.
- **Existing protection:** no strict validation in this function. Normal Steam country-code semantics appear constrained, which is the major external protection.
- **PoC:** a temporary-directory test passed `../escaped` and caused a pre-existing image outside the flag root to be opened.
- **Actual / expected:** escaped path was consumed; expected rejection or a contained hashed name.
- **Impact:** conditional file read/write/overwrite with image parsing, limited by filename suffix and process permissions.
- **Exploitability caveat:** arbitrary country-code control through the real Telegram → Steam route was not proven, so this is not rated as a directly exploitable High/Medium traversal.
- **Fix:** accept `^[a-z]{2}$`, otherwise hash/reject; resolve the path and require containment; use atomic no-follow writes.
- **Regression:** traversal, Windows separators/reserved names, Unicode and symlink/reparse-point tests.

### SEC-008 — JSON/HTML response bodies are unbounded

- **Severity / confidence / status:** Low / High / CONFIRMED
- **CWE / CVSS:** CWE-400; 3.7
- **File/functions:** `http_client.py:131-148,176-193`; sync/async JSON and text helpers
- **Boundary:** fixed Steam origin response → process memory/parser
- **Existing protection:** timeouts, connection limits and robust 16 MiB streamed binary helper.
- **Gap:** `.json()`/`.text` buffer decompressed content without endpoint cap or strict content type.
- **PoC:** mocked 2 MiB HTML was accepted completely by `async_get_text`.
- **Exploitability:** a malicious/compromised upstream or network trust failure is required; normal users do not directly host these fixed endpoint responses.
- **Impact:** memory/CPU pressure and parser failure.
- **Fix:** stream with compressed and decompressed byte budgets, validate `Content-Type`, reject early using `Content-Length` but do not trust it alone.
- **Regression:** oversized/chunked/compressed/missing-length/slow/invalid JSON cases.

### SEC-009 — Log injection and unnecessary identifier exposure

- **Severity / confidence / status:** Low / High / CONFIRMED
- **CWE:** CWE-117, CWE-532
- **Files:** `metrics.py:18-34`, `service_notifications.py:78-117`
- **Boundary:** Telegram user/Steam input → operator log/service chat
- **Path/sink:** profile input with newline → `_format_fields` concatenation → text log line.
- **Existing protection:** service-chat HTML fields are escaped. HTTP error wrapping masks a query parameter exactly named `key` in the normal displayed URL.
- **PoC:** newline input produced a second apparent log line in `test_metric_fields_cannot_inject_new_log_lines`.
- **Impact:** misleading logs and unnecessary retention of profile inputs/Telegram identifiers. No automated security decision based on forged log text was found.
- **Fix:** structured logs, CR/LF/control normalization, redaction, identifier pseudonymization, access controls and TTLs. Keep debug tracebacks disabled in production because underlying request objects may retain original URLs.
- **Regression:** injection/redaction tests on success, retry and exception paths.

### SEC-010 — Non-reproducible dependency and build inputs

- **Severity / confidence / status:** Low / High / HARDENING
- **CWE:** CWE-1104, CWE-494
- **Files:** `requirements.txt`, `compose.yaml`, workflows, tracked download experiments
- **Evidence:** installed app versions were aiogram 3.31.0, Pillow 13.0.0, httpx 0.28.1, BeautifulSoup 4.15.0 and asyncpg 0.32.0. `pip-audit 2.10.1` found zero known vulnerabilities among 26 resolved application dependencies. Requirements are ranges without hashes; PostgreSQL uses a mutable tag; action tags are not commit-pinned.
- **Legacy material:** static analysis found dynamic URL/download patterns in tracked resource-download experiments. These are developer utilities rather than the production route and should not be included in a minimal runtime image.
- **Impact:** future resolution drift, compromised/mutable inputs and enlarged attack surface; no current dependency CVE was found.
- **Fix:** hash lock, SBOM, digest/commit pinning, clean artifact manifest and removal of dev tools/experiments.

### SEC-011 — Data retention and erasure are incomplete

- **Severity / confidence / status:** Low / Medium / HARDENING
- **CWE:** CWE-359
- **Files:** `database.py`, `commands.py`
- **Evidence:** clear-history behavior covers history tables, but no supplied policy establishes TTL or full erasure for Telegram users/chats, Steam snapshots, logs, caches and backups.
- **Existing protection:** user-scoped history deletion and parameterized database access.
- **Impact:** privacy/compliance exposure after the original purpose ends.
- **Fix:** purpose/TTL inventory, minimization, comprehensive deletion where required and documented backup/log lifecycle.
- **Verification:** disposable PostgreSQL and actual backup policy are required; currently NOT VERIFIED.

### SEC-012 — Production deployment is not verifiable

- **Severity / status:** Informational / NOT VERIFIED
- **Evidence:** local Compose binds PostgreSQL to `127.0.0.1:5432`, which is a positive local-development control. No production bot container, resource limits, non-root/read-only policy, egress rules, secret store, TLS database policy, backup/restore configuration or production logging policy was supplied.
- **Conclusion:** this is insufficient evidence, not proof of an insecure production deployment.
- **Fix/gate:** provide a separate production manifest and architecture for security review and policy-as-code tests.

## 6. Areas reviewed with no substantiated vulnerability

- **SQL injection:** recent CRUD uses asyncpg positional parameters. Bandit's dynamic-SQL warning occurs in migration code where identifiers come from fixed tables/schema metadata; no attacker-controlled identifier path was shown. Classified false positive for injection.
- **History IDOR:** reviewed history queries bind the current Telegram user ID; context history also binds `chat_instance`. No cross-user data retrieval path was found.
- **Inline token entropy/race:** `secrets.token_urlsafe(12)` provides about 96 random bits, entries expire and `pop` is single-use without an intervening `await`. Public inline buttons can be pressed/consumed by another participant, but that matches public Telegram semantics and does not reveal private history.
- **Telegram HTML injection:** reviewed external values are escaped in captions/messages/service notifications. Length/availability and privacy are separate operational concerns.
- **Callback integrity:** unexpected actions are filtered. A modified public Steam ID triggers at most generation of public profile data; it did not create an authorization bypass.
- **Initial asset allowlist:** exact/suffix host logic rejected suffix-confusion properties in 100 Hypothesis examples. The weakness begins after a valid origin redirects.
- **Binary asset size:** sync/async byte helpers check declared and streamed/decompressed bytes up to 16 MiB. This does not cover JSON/HTML helpers.
- **Queue/thread timeouts:** the implementation avoids freeing a slot while an unkillable worker thread still runs, which prevents hidden concurrency growth.
- **Queue and cancellation:** the bounded render queue rejects work when full; cancelling one single-flight waiter does not cancel shared work; registry shutdown cancels and forgets pending tasks.
- **Controlled DoS outcome:** the application degraded by rejecting 68% of 500 unique synthetic requests under production-like queue timeout, but it did not crash, exceed render/queue bounds or leak registered tasks. This supports Medium rather than High severity.
- **PostgreSQL/Telegram ownership:** fake-connection tests confirmed that context-history selects bind both the acting Telegram user and `chat_instance`, both history deletes bind the acting user, and the inline callback passes `callback.from_user.id` rather than callback-controlled data.
- **HTTP fail-closed controls:** a spoofed small `Content-Length` did not bypass the streamed byte cap, and malformed JSON returned the documented empty result without escaping an exception.
- **SHA-1 scanner alerts:** SHA-1 is used as a non-security cache filename, not authentication/signature material; collision resistance is not relied upon.

## 7. Automated analysis results

| Tool | Version and scope | Result | Triage |
|---|---|---|---|
| Bandit | 1.9.4; tracked runtime/migration/download utility paths | 9 raw: 2 High, 4 Medium, 3 Low | High SHA-1 reports are non-security cache keys; migration identifiers are fixed; `urlopen` utility URLs are HTTPS/internal templates; remaining Low alerts are non-exploitable in context |
| Semgrep | 1.182.1; 208 rules | 4 raw findings in tracked files; 10 in the broader no-ignore workspace scan | Tracked findings overlap Bandit: two SHA-1 cache IDs and two developer download utilities; no new production Critical/High |
| pip-audit | 2.10.1; `requirements.txt` resolution | 26 dependencies, 0 known vulnerabilities | clean at audit time, not a future guarantee |
| pip-audit local | 2.10.1; environment before audit-tool additions | 57 packages, 0 known vulnerabilities | includes development packages |
| Secret/history equivalent | audited Git tree plus tracked Git history | no credential-shaped values found in the audited commit/history | ignored private local files are outside the GitHub finding scope |
| unittest | Python 3.14.7 | 55 total: 42 ordinary pass, 4 skip, 9 expected failure | skips are live PostgreSQL; expected failures are deliberate proofs |
| coverage | 7.17.0 | 44% overall | callbacks reached 40%, HTTP client 63%, database 31%; several Telegram routes and renderer still need coverage |
| Hypothesis | 6.170.9 | 100 suffix-confusion examples pass | broader URL grammar still needed |
| Trivy | unavailable | NOT VERIFIED | filesystem/container scan required in CI |
| Gitleaks | unavailable | equivalent scanner used | standard scanner still recommended |
| Syft/CycloneDX SBOM | unavailable | NOT VERIFIED | release gate missing |

The alternate plain `pytest` discovery pattern also collects manual/experimental files with import-time behavior. The documented/CI `unittest discover -p "test_*.py"` path avoids them. This is test hygiene, not a demonstrated production vulnerability; rename/manual-guard such scripts to reduce accidental execution.

## 8. Dependency and public-source verification

- HTTPX documents that environment variables are used by default and can be disabled with `trust_env=False`: [HTTPX Environment Variables](https://www.python-httpx.org/environment_variables/).
- HTTPX does not follow redirects by default at the library level, but this project explicitly enables them; behavior and API options are documented in [Redirects](https://www.python-httpx.org/compatibility/) and the [HTTPX API](https://www.python-httpx.org/api/).
- Pillow recommends defense against decompression bombs, excessive CPU use and parser complexity; limits should be selected for the application rather than relying on defaults alone: [Pillow security handbook](https://pillow.readthedocs.io/en/stable/handbook/security.html).
- Published repository and verified branch: [andr4ykaa/steam_bot](https://github.com/andr4ykaa/steam_bot).

## 9. Attack-chain review

### Chain A — availability degradation

One user submits many distinct profile/inline requests → single-flight does not collapse unique keys → unbounded background tasks accumulate ahead of/around the bounded global queue → unique external assets and decoded images churn count-only caches → high memory, worker occupation and latency → service outage. Queue/concurrency limits slow this chain but do not provide requester fairness or a total memory budget.

### Chain B — compromised upstream to internal fetch

Compromised/hostile allowed CDN response → redirect to private/link-local target → automatic redirect bypasses initial allowlist → response bytes enter cache/Pillow. The code-level chain is reproduced with a mock, but ordinary Telegram/Steam users were not shown to control the allowed CDN response. This is therefore Medium/Conditional rather than High.

### Chain C — malformed upstream image amplification

Allowed upstream supplies a compact image with extreme geometry → 25M area-only check passes → conversion/resize and several count-only caches amplify memory → concurrent render jobs exhaust availability. End-to-end upstream control remains conditional; the defensive invariant failure is confirmed.

## 10. Final category table

| Category | Findings | Maximum severity | Verification status |
|---|---:|---|---|
| SSRF / HTTP | 2 | Medium | redirect bypass and body cap CONFIRMED; DNS rebinding/real upstream CONDITIONAL |
| Input validation | 2 | Low | path sink CONFIRMED, real Steam control CONDITIONAL; initial URL property tests PASS |
| Image processing | 2 | Medium | geometry bypass CONFIRMED; full malformed corpus pending |
| Telegram / Authorization | 1 | Medium | abuse CONFIRMED; no history IDOR found; handler coverage incomplete |
| DoS / Concurrency | 3 | Medium | task PoC and design bounds confirmed; destructive OOM not attempted |
| PostgreSQL | 1 | Low | static parameterization reviewed; four integration tests NOT VERIFIED |
| Secrets / Privacy | 2 | Low | no secrets found in the audited commit/history; retention/log privacy gaps remain |
| Dependencies | 1 | Low | current pip-audit clean; future resolution not pinned |
| Deployment | 1 | Informational | local loopback DB positive; production NOT VERIFIED |
| Supply chain | 1 | Low | current dependency audit clean; locking, Trivy and SBOM remain gaps |

Counts overlap where one finding spans categories.

## 11. Security score and release decision

The 62/100 score is a prioritization aid, not certification. Starting from 100, the assessment subtracts for four confirmed/high-confidence Medium availability/network/image risks, privacy/logging/supply-chain weaknesses and major dynamic-coverage gaps. Points are retained for concrete queue/size/escaping/SQL controls, PostgreSQL parameterization, a clean audited-tree/history check, clean current SCA and the absence of a substantiated Critical/High exploit.

**Release verdict: CONDITIONAL PASS for the audited source commit.** No secret, SQLite database or generated profile image was found in the audited Git tree. This is not approval for an unrestricted public bot deployment: the Medium redirect, task-admission and image/cache risks require P1 remediation first.

### Top 10 risks

1. Redirect targets bypass outbound asset allowlisting.
2. No per-user admission/fairness and unbounded inline background tasks.
3. Pillow validation permits extreme geometry and misses cached paths.
4. Memory caches have no total byte/decoded-cost budget.
5. JSON/HTML responses have no post-decompression size cap.
6. Country code reaches a filesystem path without strict containment.
7. Log-line injection and unnecessary user identifier/input retention.
8. Personal-data retention/erasure semantics are incomplete.
9. Dependency/container/build inputs are not fully reproducible.
10. Production deployment controls were not supplied for verification.

## 12. Production readiness

- **Local private run:** acceptable with private runtime secrets, PostgreSQL configured as documented and appropriate filesystem permissions. Do not distribute the working directory as a release artifact.
- **Small closed group:** conditionally acceptable after redirect validation plus per-user/task limits, image limits and byte-budget caches. Monitor memory, queues and outbound hosts.
- **Public Telegram bot:** not ready. Complete all P0/P1 gates, PostgreSQL integration/least-privilege tests, production manifest review, current container/SCA scan, SBOM and bounded-load tests.

Mandatory release gates are detailed in `SECURITY_REMEDIATION_ROADMAP.md` and `SECURITY_TEST_PLAN.md`.

## 13. KILLCRITIC against itself

Every serious claim was challenged again:

- **Published-artifact recheck:** remote `main` matches the reviewed local commit. `.env`, the legacy local SQLite file, generated images, ignored experimental key file and `cloc-2.08.exe` are not tracked. The former SEC-001/SEC-002 High findings were retracted from GitHub scope rather than defended as hypotheticals.
- **Database architecture recheck:** `src/database_logics/database.py` uses asyncpg/PostgreSQL, Compose provides PostgreSQL, and README explicitly states the live bot uses PostgreSQL only. SQLite is limited to the optional read-only legacy migration source and its tests.
- **No Critical:** there is no proven unauthenticated remote code execution, direct database takeover, active credential compromise or demonstrated normal-user SSRF to an internal service.
- **SSRF recheck:** the allowlist correctly rejects initial suffix confusion and normal asset URLs originate from Steam. Only a malicious/redirecting allowed origin or equivalent network compromise completes the chain. Severity remains Medium/Conditional.
- **Traversal recheck:** the local sink is reproducible, but Steam controls country-code semantics. Without arbitrary normal-user control, Low/Conditional is appropriate.
- **DoS recheck:** Telegram throttling, queue max 100, concurrency 3, single-flight and correct timed-out-worker accounting materially reduce impact. They do not solve per-user starvation or task/cache cost, so Medium remains appropriate.
- **Scanner recheck:** SHA-1 cache-name and fixed migration-SQL alerts were rejected as false positives. No scanner count was converted mechanically into a finding.
- **Missed-boundary review:** sync renderer callers, cache re-entry, environment proxies, service-chat notifications, ignored files and test collection were checked because these are common cross-component gaps.

## 14. Executive decision

The audited GitHub source commit may remain in the repository: no secrets, SQLite database or generated profile images were found in it. Before operating the bot publicly, remediate redirect validation, requester admission and image/cache resource controls, then validate PostgreSQL and the production manifest in disposable infrastructure. No Daybreak access is needed or permitted.
