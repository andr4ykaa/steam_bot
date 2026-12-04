# Privacy and data-retention policy

SteamPicBot is self-hosted. The operator of each public instance is the data
controller for that instance and must set `PRIVACY_CONTACT` to a reachable
contact before accepting public users.

## Data processed

The bot stores Telegram user IDs, public Telegram names/usernames and language,
group IDs/titles/usernames, requested Steam inputs, Telegram `file_id` values,
request timestamps and counters. It also stores snapshots of public Steam
profile data needed to build cards. Optional service notifications are disabled
from including personal data by default.

## Default retention

- Profile and inline-context history: 30 days.
- Inactive Telegram user and chat metadata: 90 days.
- Unreferenced Steam profile snapshots: 90 days.
- In-memory rate-limit state: one configured rate-limit window (60 seconds by
  default).

The application runs cleanup at startup and every six hours. Operators may
shorten these periods through `.env`; increasing them for a public instance
requires updating the user-facing notice.

Users can run `/clear` to remove profile history and `/delete_me` to remove both
history and their Telegram identity row from the live database. Sending a new
message recreates the minimum row needed to operate the bot.

## Logs, service notifications, and backups

Raw personal fields in structured application metrics are replaced with a
short SHA-256 digest by default. Keep `LOG_PERSONAL_DATA=false` and
`SERVICE_NOTIFICATIONS_INCLUDE_PERSONAL_DATA=false` for public instances unless
users have been given a separate, explicit disclosure.

The application does not create database backups or persistent log files by
itself. For a public instance, the operator should:

- encrypt backups and restrict access to the operator;
- retain backups for no more than 30 days;
- retain infrastructure logs for no more than 14 days;
- propagate live-database deletions when backups expire or are restored;
- never use production data in development or testing.

Telegram and Steam process data under their own terms and privacy policies.
SteamPicBot cannot delete data retained independently by those services.
