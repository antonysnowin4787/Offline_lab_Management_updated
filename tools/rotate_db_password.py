"""Give the database user a new random password and save it in .env.

Run from the project folder:   python tools/rotate_db_password.py

It connects with the current DATABASE_URL from .env, changes that user's
password in PostgreSQL, and rewrites the DATABASE_URL line in .env.
Nobody needs to remember the new password: the app reads it from .env.
Restart the server afterwards.
"""
import secrets
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg2
from psycopg2 import sql
from dotenv import dotenv_values

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def main():
    if not ENV_FILE.exists():
        sys.exit(f"❌ {ENV_FILE} not found.")
    url = dotenv_values(ENV_FILE).get("DATABASE_URL")
    if not url:
        sys.exit("❌ DATABASE_URL is missing in .env.")

    parts = urlsplit(url)
    if not parts.username:
        sys.exit("❌ DATABASE_URL has no user name in it.")
    new_password = secrets.token_urlsafe(24)   # letters, digits, - and _ only: safe in a URL

    if "--as-superuser" in sys.argv:
        # Recovery: the password in .env no longer works, so sign in as the
        # PostgreSQL administrator instead (the password set when PostgreSQL was installed).
        import getpass
        admin_password = getpass.getpass("Password of the PostgreSQL 'postgres' user: ")
        conn = psycopg2.connect(host=parts.hostname or "localhost", port=parts.port or 5432,
                                dbname=parts.path.lstrip("/") or "postgres", user="postgres",
                                password=admin_password)
    else:
        try:
            conn = psycopg2.connect(url)
        except psycopg2.OperationalError:
            sys.exit("❌ The password in .env does not work. Run again with --as-superuser:\n"
                     "   python tools/rotate_db_password.py --as-superuser")
    try:
        with conn.cursor() as cur:
            cur.execute(sql.SQL("ALTER ROLE {} WITH PASSWORD {}").format(
                sql.Identifier(parts.username), sql.Literal(new_password)))
        conn.commit()
    finally:
        conn.close()

    host = parts.hostname or "localhost"
    netloc = f"{parts.username}:{new_password}@{host}" + (f":{parts.port}" if parts.port else "")
    new_url = urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))

    # Check the new password works before saving it
    psycopg2.connect(new_url).close()

    lines = ENV_FILE.read_text(encoding="utf-8").splitlines()
    lines = [f"DATABASE_URL={new_url}" if line.startswith("DATABASE_URL=") else line for line in lines]
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"✅ New password set for database user '{parts.username}' and saved in .env.")
    print("   Restart the server so it uses the new password.")


if __name__ == "__main__":
    main()
