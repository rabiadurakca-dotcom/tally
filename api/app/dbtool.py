"""Back up and restore the tally database (SQLite) as plain SQL, from inside the container.

    docker exec tally python -m app.dbtool dump | gzip > ~/backups/tally-$(date +%F-%H%M).sql.gz
    gunzip -c ~/backups/<file>.sql.gz | docker exec -i tally python -m app.dbtool restore

`dump` reads a consistent snapshot while the app keeps running. `restore` replaces all polls,
options and votes with the ones in the dump. Both use DATABASE_URL, like the app.
"""

import os
import sqlite3
import sys
from contextlib import closing

from .store import sqlite_path

HEADER = "-- tally database dump (SQLite)"
TABLES = ("votes", "options", "polls")   # children first


def _path() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    try:
        return sqlite_path(url)
    except ValueError:
        sys.exit(f"dbtool: DATABASE_URL must be sqlite:///..., got {url!r}")


def dump(out=sys.stdout) -> None:
    path = _path()
    if not os.path.exists(path):
        sys.exit(f"dbtool: no database at {path}")
    with closing(sqlite3.connect(path, timeout=5)) as conn:
        out.write(HEADER + "\n")
        for line in conn.iterdump():
            out.write(line + "\n")


def restore(src=sys.stdin) -> None:
    sql = src.read()
    if not sql.startswith(HEADER) or "CREATE TABLE" not in sql:
        sys.exit("dbtool: that is not a tally dump (it must start with: " + HEADER + ")")
    with closing(sqlite3.connect(_path(), timeout=5)) as conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.executescript("".join(f"DROP TABLE IF EXISTS {t};" for t in TABLES))
        conn.executescript(sql)
        conn.execute("PRAGMA foreign_keys = ON")
        polls = conn.execute("SELECT count(*) FROM polls").fetchone()[0]
    print(f"restored {polls} polls", file=sys.stderr)


def main(argv: list[str]) -> None:
    command = argv[1] if len(argv) > 1 else ""
    if command == "dump":
        dump()
    elif command == "restore":
        restore()
    else:
        sys.exit("usage: python -m app.dbtool dump | restore")


if __name__ == "__main__":
    main(sys.argv)
