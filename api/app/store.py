"""Where polls and votes live.

Two implementations with the same methods:
  * MemoryStore - a dict in RAM. For tests and quick hacking on a laptop. Data dies with the process.
  * SqliteStore - the real thing: one SQLite file (DATABASE_URL=sqlite:////data/tally.db).
                  Put that folder on a docker volume, or the data dies with the container.
"""

import logging
import os
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timezone
from enum import Enum

log = logging.getLogger("tally.store")


class VoteResult(str, Enum):
    OK = "ok"
    NO_POLL = "no_poll"
    NO_OPTION = "no_option"
    CLOSED = "closed"
    DUPLICATE = "duplicate"


class StoreUnavailable(RuntimeError):
    """The database cannot be reached right now."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _summary(poll: dict) -> dict:
    return {k: poll[k] for k in ("id", "question", "closed", "created_at", "total_votes")}


# --------------------------------------------------------------------------------------------
class MemoryStore:
    kind = "memory"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._polls: dict[int, dict] = {}
        self._votes: dict[int, dict[str, int]] = {}  # poll_id -> {voter_id: option_id}
        self._next_poll = 1
        self._next_option = 1

    def init(self, retries: int = 1) -> None:  # nothing to prepare
        return None

    def close(self) -> None:
        return None

    def ping(self) -> bool:
        return True

    def _render(self, poll: dict) -> dict:
        counts: dict[int, int] = {}
        for option_id in self._votes.get(poll["id"], {}).values():
            counts[option_id] = counts.get(option_id, 0) + 1
        options = [{"id": o["id"], "label": o["label"], "votes": counts.get(o["id"], 0)} for o in poll["options"]]
        return {
            "id": poll["id"],
            "question": poll["question"],
            "closed": poll["closed"],
            "created_at": poll["created_at"],
            "total_votes": sum(o["votes"] for o in options),
            "options": options,
        }

    def list_polls(self) -> list[dict]:
        with self._lock:
            polls = [self._render(p) for p in self._polls.values()]
        polls.sort(key=lambda p: p["id"], reverse=True)
        return [_summary(p) for p in polls]

    def create_poll(self, question: str, options: list[str]) -> dict:
        with self._lock:
            poll_id = self._next_poll
            self._next_poll += 1
            opts = []
            for label in options:
                opts.append({"id": self._next_option, "label": label})
                self._next_option += 1
            poll = {"id": poll_id, "question": question, "closed": False, "created_at": _now(), "options": opts}
            self._polls[poll_id] = poll
            self._votes[poll_id] = {}
            return self._render(poll)

    def get_poll(self, poll_id: int) -> dict | None:
        with self._lock:
            poll = self._polls.get(poll_id)
            return self._render(poll) if poll else None

    def vote(self, poll_id: int, option_id: int, voter_id: str) -> VoteResult:
        with self._lock:
            poll = self._polls.get(poll_id)
            if poll is None:
                return VoteResult.NO_POLL
            if option_id not in {o["id"] for o in poll["options"]}:
                return VoteResult.NO_OPTION
            if poll["closed"]:
                return VoteResult.CLOSED
            if voter_id in self._votes[poll_id]:
                return VoteResult.DUPLICATE
            self._votes[poll_id][voter_id] = option_id
            return VoteResult.OK

    def close_poll(self, poll_id: int) -> bool:
        with self._lock:
            poll = self._polls.get(poll_id)
            if poll is None:
                return False
            poll["closed"] = True
            return True

    def delete_poll(self, poll_id: int) -> bool:
        with self._lock:
            self._votes.pop(poll_id, None)
            return self._polls.pop(poll_id, None) is not None

    def stats(self) -> dict:
        with self._lock:
            return {"polls": len(self._polls), "votes": sum(len(v) for v in self._votes.values())}


# --------------------------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS polls (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    question    TEXT    NOT NULL,
    closed      INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE IF NOT EXISTS options (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    poll_id   INTEGER NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
    position  INTEGER NOT NULL,
    label     TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS votes (
    poll_id    INTEGER NOT NULL REFERENCES polls(id)   ON DELETE CASCADE,
    option_id  INTEGER NOT NULL REFERENCES options(id) ON DELETE CASCADE,
    voter_id   TEXT    NOT NULL,
    created_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (poll_id, voter_id)
);
CREATE INDEX IF NOT EXISTS options_poll_idx ON options (poll_id);
CREATE INDEX IF NOT EXISTS votes_option_idx ON votes (option_id);
"""

LIST_POLLS_SQL = """
SELECT p.id, p.question, p.closed, p.created_at,
       (SELECT count(*) FROM votes v WHERE v.poll_id = p.id) AS total_votes
FROM polls p
ORDER BY p.id DESC
LIMIT 200
"""

GET_POLL_SQL = """
SELECT p.id, p.question, p.closed, p.created_at,
       (SELECT count(*) FROM votes v WHERE v.poll_id = p.id) AS total_votes
FROM polls p
WHERE p.id = ?
"""

OPTIONS_SQL = """
SELECT o.id, o.label, count(v.voter_id)
FROM options o LEFT JOIN votes v ON v.option_id = o.id
WHERE o.poll_id = ?
GROUP BY o.id, o.label, o.position
ORDER BY o.position
"""


def sqlite_path(database_url: str) -> str:
    """sqlite:////data/tally.db -> /data/tally.db (absolute); sqlite:///tally.db -> tally.db (relative)."""
    if not database_url.startswith("sqlite:///"):
        raise ValueError("not a sqlite:/// URL")
    return database_url[len("sqlite:///"):]


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class SqliteStore:
    """All state lives in ONE file (put it on a docker volume). A new connection per operation:
    cheap for SQLite and safe with the API's thread pool."""

    kind = "sqlite"

    def __init__(self, url: str) -> None:
        self.path = sqlite_path(url)

    # -- lifecycle ------------------------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5)
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def init(self, retries: int = 30) -> None:
        """Create the database file and the tables if they are missing."""
        try:
            folder = os.path.dirname(os.path.abspath(self.path))
            os.makedirs(folder, exist_ok=True)
            with closing(self._connect()) as conn:
                conn.execute("PRAGMA journal_mode = WAL")   # readers never block the writer
                conn.executescript(SCHEMA)
                conn.commit()
        except (sqlite3.Error, OSError) as exc:
            raise StoreUnavailable(f"cannot open the database file {self.path}: {exc}") from exc
        log.info("SQLite database ready at %s", self.path)

    def close(self) -> None:
        return None

    def _run(self, fn):
        try:
            with closing(self._connect()) as conn:
                result = fn(conn)
                conn.commit()
                return result
        except sqlite3.Error as exc:
            raise StoreUnavailable(str(exc)) from exc

    def ping(self) -> bool:
        try:
            return self._run(lambda c: c.execute("SELECT count(*) FROM polls").fetchone() is not None)
        except StoreUnavailable:
            return False

    # -- queries --------------------------------------------------------------------------
    @staticmethod
    def _row_to_summary(row) -> dict:
        return {"id": row[0], "question": row[1], "closed": bool(row[2]),
                "created_at": _parse_time(row[3]), "total_votes": int(row[4])}

    def list_polls(self) -> list[dict]:
        rows = self._run(lambda c: c.execute(LIST_POLLS_SQL).fetchall())
        return [self._row_to_summary(r) for r in rows]

    def _get(self, conn, poll_id: int) -> dict | None:
        row = conn.execute(GET_POLL_SQL, (poll_id,)).fetchone()
        if row is None:
            return None
        poll = self._row_to_summary(row)
        opts = conn.execute(OPTIONS_SQL, (poll_id,)).fetchall()
        poll["options"] = [{"id": o[0], "label": o[1], "votes": int(o[2])} for o in opts]
        return poll

    def get_poll(self, poll_id: int) -> dict | None:
        return self._run(lambda c: self._get(c, poll_id))

    def create_poll(self, question: str, options: list[str]) -> dict:
        def tx(conn):
            poll_id = conn.execute("INSERT INTO polls (question) VALUES (?)", (question,)).lastrowid
            conn.executemany(
                "INSERT INTO options (poll_id, position, label) VALUES (?, ?, ?)",
                [(poll_id, position, label) for position, label in enumerate(options)],
            )
            return self._get(conn, poll_id)

        return self._run(tx)

    def vote(self, poll_id: int, option_id: int, voter_id: str) -> VoteResult:
        def tx(conn):
            row = conn.execute("SELECT closed FROM polls WHERE id = ?", (poll_id,)).fetchone()
            if row is None:
                return VoteResult.NO_POLL
            ok = conn.execute("SELECT 1 FROM options WHERE id = ? AND poll_id = ?", (option_id, poll_id)).fetchone()
            if ok is None:
                return VoteResult.NO_OPTION
            if row[0]:
                return VoteResult.CLOSED
            cur = conn.execute(
                "INSERT OR IGNORE INTO votes (poll_id, option_id, voter_id) VALUES (?, ?, ?)",
                (poll_id, option_id, voter_id),
            )
            return VoteResult.OK if cur.rowcount == 1 else VoteResult.DUPLICATE

        return self._run(tx)

    def close_poll(self, poll_id: int) -> bool:
        return self._run(lambda c: c.execute("UPDATE polls SET closed = 1 WHERE id = ?", (poll_id,)).rowcount == 1)

    def delete_poll(self, poll_id: int) -> bool:
        return self._run(lambda c: c.execute("DELETE FROM polls WHERE id = ?", (poll_id,)).rowcount == 1)

    def stats(self) -> dict:
        def q(conn):
            polls = conn.execute("SELECT count(*) FROM polls").fetchone()[0]
            votes = conn.execute("SELECT count(*) FROM votes").fetchone()[0]
            return {"polls": int(polls), "votes": int(votes), "sqlite": sqlite3.sqlite_version}

        return self._run(q)


def make_store(database_url: str):
    if database_url.startswith("memory://"):
        return MemoryStore()
    return SqliteStore(database_url)
