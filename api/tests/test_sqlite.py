"""The real store: a SQLite file. Each test gets its own file in a temporary folder."""

import io
import os

import pytest

from app import dbtool
from app.store import SqliteStore, StoreUnavailable, VoteResult
from conftest import ADMIN, build_client


@pytest.fixture
def db_url(tmp_path):
    return f"sqlite:///{(tmp_path / 'data' / 'tally.db').as_posix()}"


@pytest.fixture
def sqlite_client(db_url):
    with build_client(store=SqliteStore(db_url)) as c:
        yield c


def test_health_reports_sqlite(sqlite_client):
    r = sqlite_client.get("/api/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "store": "sqlite", "db": "up"}


def test_full_flow(sqlite_client):
    r = sqlite_client.post("/api/polls", json={"question": "Tabs or spaces?", "options": ["tabs", "spaces"]}, headers=ADMIN)
    assert r.status_code == 201
    poll = r.json()
    option = poll["options"][1]["id"]
    assert sqlite_client.post(f"/api/polls/{poll['id']}/votes", json={"option_id": option, "voter_id": "voter-0001"}).status_code == 201
    assert sqlite_client.post(f"/api/polls/{poll['id']}/votes", json={"option_id": option, "voter_id": "voter-0001"}).status_code == 409
    got = sqlite_client.get(f"/api/polls/{poll['id']}").json()
    assert got["total_votes"] == 1 and got["options"][1]["votes"] == 1
    assert sqlite_client.post(f"/api/polls/{poll['id']}/close", headers=ADMIN).status_code == 200
    assert sqlite_client.post(f"/api/polls/{poll['id']}/votes", json={"option_id": option, "voter_id": "voter-0002"}).status_code == 409
    assert sqlite_client.delete(f"/api/polls/{poll['id']}", headers=ADMIN).status_code == 204
    assert sqlite_client.get(f"/api/polls/{poll['id']}").status_code == 404


def test_data_survives_a_new_store(db_url):
    first = SqliteStore(db_url)
    first.init()
    poll = first.create_poll("Still here?", ["yes", "no"])
    assert first.vote(poll["id"], poll["options"][0]["id"], "voter-0001") == VoteResult.OK

    second = SqliteStore(db_url)     # a restarted container opens the same file
    second.init()
    again = second.get_poll(poll["id"])
    assert again["question"] == "Still here?" and again["total_votes"] == 1
    assert second.stats()["polls"] == 1


def test_dump_and_restore(db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    store = SqliteStore(db_url)
    store.init()
    keep = store.create_poll("Keep me", ["a", "b"])
    out = io.StringIO()
    dbtool.dump(out)
    dumped = out.getvalue()
    assert dumped.startswith(dbtool.HEADER) and "CREATE TABLE" in dumped

    store.delete_poll(keep["id"])
    store.create_poll("Added after the backup", ["x", "y"])
    dbtool.restore(io.StringIO(dumped))

    polls = store.list_polls()
    assert [p["question"] for p in polls] == ["Keep me"]
    assert store.get_poll(keep["id"])["options"][0]["label"] == "a"


def test_restore_refuses_other_files(db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    with pytest.raises(SystemExit):
        dbtool.restore(io.StringIO("DROP TABLE polls;"))


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs a non-root POSIX user")
def test_unwritable_folder_fails_at_startup(tmp_path):
    folder = tmp_path / "ro"
    folder.mkdir()
    folder.chmod(0o500)
    with pytest.raises(StoreUnavailable):
        SqliteStore(f"sqlite:///{(folder / 'tally.db').as_posix()}").init()
