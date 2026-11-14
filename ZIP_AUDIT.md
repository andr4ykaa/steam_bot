# SteamPicBot — audit of `steam_bot(1).zip`

Audit date: 2026-10-26
Artifact: `steam_bot(1).zip` supplied separately from the repository
SHA-256: `5FC9944131AFAFFDA584057C5D95BD9F5F43DBE8BB1075288F04C96283C7066D`
Public-release verdict: **FAIL**

## Scope and safety

The archive was inspected locally and read-only. No executable from the archive was run. SQLite was queried only through a temporary read-only copy to obtain aggregate row counts; no record contents or personal identifiers were printed. No Steam, Telegram, Daybreak, PostgreSQL or other network service was contacted.

## Inventory

| Observation | Result |
|---|---:|
| ZIP entries | 587 |
| File entries | 545 |
| Uncompressed size | 54,265,190 bytes |
| Unsafe rooted/traversal paths | 0 |
| `steam_bot.sqlite3` | 57,344 bytes |
| Generated files | 97 |
| Generated images | 81 |
| Generated image bytes | 39,664,106 bytes (~37.83 MiB) |
| `cloc-2.08.exe` | 10,002,797 bytes |
| `.github/workflows` | absent |
| Security regression tests from the audit | absent |

Aggregate legacy SQLite counts:

| Table | Rows |
|---|---:|
| `steam_users` | 19 |
| `telegram_users` | 3 |
| `telegram_chats` | 2 |
| `telegram_profile_history` | 15 |
| `telegram_context_profile_history` | 19 |

## Decision

The archive must not be published or sent to an untrusted recipient. It contains a legacy database with user-related records, generated images and an unrelated executable. It also does not reproduce the audited Git state because the workflow and security regression tests referenced by the audit are absent.

This finding is separate from the GitHub source-tree audit: the same artifacts were not tracked in the audited Git commit. PostgreSQL remains the application's live database; the SQLite file is legacy data accidentally included in this ZIP.

## Release gate

Use `scripts/build_release.py` after reviewing and committing the intended source state. The script builds only from tracked Git files, refuses dirty worktrees, blocks SQLite/database/executable/generated/cache artifacts and refuses to overwrite an existing archive.

```powershell
.\.venv\Scripts\python.exe scripts\build_release.py --check-only
.\.venv\Scripts\python.exe scripts\build_release.py --output dist\steam_bot-source.zip
```

Do not delete or alter the original archive until any retention or forensic need has been decided. Its hash above identifies the exact artifact reviewed.
