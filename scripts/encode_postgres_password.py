"""Encode an existing PostgreSQL password for use in DATABASE_URL."""

from __future__ import annotations

from getpass import getpass
from urllib.parse import quote


def encode_password(password: str) -> str:
    """Percent-encode every character that can be special inside a URL."""
    return quote(password, safe="")


def quote_sql_string(value: str) -> str:
    """Return a PostgreSQL string literal with embedded quotes escaped."""
    return "'" + value.replace("'", "''") + "'"


def main() -> None:
    password = getpass("Enter the existing PostgreSQL password: ")
    if not password:
        raise SystemExit("Password must not be empty.")

    encoded_password = encode_password(password)

    print()
    print("Run this command in pgAdmin as an administrator:")
    print(
        "ALTER ROLE steam_bot_app WITH LOGIN PASSWORD "
        f"{quote_sql_string(password)};"
    )
    print()
    print("Encoded password for DATABASE_URL:")
    print(encoded_password)
    print()
    print("Add this line to .env:")
    print(
        "DATABASE_URL="
        f"postgresql://steam_bot_app:{encoded_password}@127.0.0.1:5432/steam_bot"
    )


if __name__ == "__main__":
    main()
