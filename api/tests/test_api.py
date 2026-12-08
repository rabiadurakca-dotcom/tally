import pytest

from app.config import ConfigError, docs_enabled, load_settings
from conftest import ADMIN, build_client


# ---- operations ------------------------------------------------------------------------------
def test_healthz_reports_store(client):
    r = client.get("/api/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "store": "memory", "db": "n/a"}


def test_version_shows_the_commit(client):
    body = client.get("/api/version").json()
    assert body["app"] == "tally"
    assert body["commit"] == "abc1234"


def test_api_responses_are_not_cached(client):
    assert client.get("/api/polls").headers["cache-control"] == "no-store"


# ---- configuration ---------------------------------------------------------------------------
def test_config_needs_a_database_url():
    with pytest.raises(ConfigError):
        load_settings({"ADMIN_TOKEN": "x" * 20})


def test_config_rejects_a_short_admin_token():
    with pytest.raises(ConfigError):
        load_settings({"DATABASE_URL": "memory://", "ADMIN_TOKEN": "short"})


def test_config_defaults():
    s = load_settings({"DATABASE_URL": "memory://", "ADMIN_TOKEN": "x" * 20})
    assert s.git_sha == "dev"
    assert s.db_connect_retries == 30


def test_docs_switch():
    assert docs_enabled({}) is True
    assert docs_enabled({"DOCS_ENABLED": "false"}) is False


# ---- admin auth ------------------------------------------------------------------------------
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong-token-wrong-token"}, {"Authorization": "x"}])
def test_creating_a_poll_needs_the_admin_token(client, headers):
    r = client.post("/api/polls", json={"question": "Tea or coffee?", "options": ["tea", "coffee"]}, headers=headers)
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


def test_stats_are_admin_only(client, poll):
    assert client.get("/api/admin/stats").status_code == 401
    body = client.get("/api/admin/stats", headers=ADMIN).json()
    assert body["polls"] == 1 and body["votes"] == 0 and body["store"] == "memory"


# ---- polls -----------------------------------------------------------------------------------
def test_create_and_read_a_poll(client, poll):
    assert poll["question"] == "Best editor?"
    assert [o["label"] for o in poll["options"]] == ["vim", "emacs", "nano"]
    assert poll["total_votes"] == 0 and poll["closed"] is False
    assert client.get(f"/api/polls/{poll['id']}").json() == poll


def test_list_is_newest_first(client):
    for q in ("First question?", "Second question?"):
        client.post("/api/polls", json={"question": q, "options": ["a", "b"]}, headers=ADMIN)
    assert [p["question"] for p in client.get("/api/polls").json()] == ["Second question?", "First question?"]


@pytest.mark.parametrize(
    "payload",
    [
        {"question": "Only one option?", "options": ["a"]},
        {"question": "Too many?", "options": list("abcdefg")},
        {"question": "Same twice?", "options": ["yes", "YES"]},
        {"question": "x" * 201, "options": ["a", "b"]},
        {"question": "Empty option?", "options": ["a", "   "]},
    ],
)
def test_bad_polls_are_rejected(client, payload):
    assert client.post("/api/polls", json=payload, headers=ADMIN).status_code == 422


def test_unknown_poll_is_404(client):
    assert client.get("/api/polls/999").status_code == 404


# ---- voting ----------------------------------------------------------------------------------
def test_vote_counts(client, poll):
    vim = poll["options"][0]["id"]
    r = client.post(f"/api/polls/{poll['id']}/votes", json={"option_id": vim, "voter_id": "browser-one"})
    assert r.status_code == 201
    assert r.json()["options"][0]["votes"] == 1 and r.json()["total_votes"] == 1


def test_one_vote_per_browser(client, poll):
    vim, emacs = poll["options"][0]["id"], poll["options"][1]["id"]
    url = f"/api/polls/{poll['id']}/votes"
    assert client.post(url, json={"option_id": vim, "voter_id": "browser-one"}).status_code == 201
    assert client.post(url, json={"option_id": emacs, "voter_id": "browser-one"}).status_code == 409
    assert client.post(url, json={"option_id": emacs, "voter_id": "browser-two"}).status_code == 201
    assert client.get(f"/api/polls/{poll['id']}").json()["total_votes"] == 2


def test_vote_for_an_option_of_another_poll_is_404(client, poll):
    r = client.post(f"/api/polls/{poll['id']}/votes", json={"option_id": 9999, "voter_id": "browser-one"})
    assert r.status_code == 404


def test_vote_on_unknown_poll_is_404(client):
    assert client.post("/api/polls/42/votes", json={"option_id": 1, "voter_id": "browser-one"}).status_code == 404


def test_voter_id_is_validated(client, poll):
    r = client.post(f"/api/polls/{poll['id']}/votes", json={"option_id": 1, "voter_id": "<script>"})
    assert r.status_code == 422


def test_closed_poll_refuses_votes(client, poll):
    assert client.post(f"/api/polls/{poll['id']}/close").status_code == 401
    assert client.post(f"/api/polls/{poll['id']}/close", headers=ADMIN).json()["closed"] is True
    r = client.post(f"/api/polls/{poll['id']}/votes", json={"option_id": poll["options"][0]["id"], "voter_id": "late-voter"})
    assert r.status_code == 409


def test_delete_poll(client, poll):
    assert client.delete(f"/api/polls/{poll['id']}").status_code == 401
    assert client.delete(f"/api/polls/{poll['id']}", headers=ADMIN).status_code == 204
    assert client.get(f"/api/polls/{poll['id']}").status_code == 404


# ---- the database going away -----------------------------------------------------------------
class BrokenStore:
    kind = "sqlite"

    def init(self, retries=1):
        pass

    def close(self):
        pass

    def ping(self):
        return False

    def list_polls(self):
        from app.store import StoreUnavailable

        raise StoreUnavailable("unable to open database file")


def test_healthz_is_503_when_the_database_is_down():
    with build_client(store=BrokenStore()) as c:
        r = c.get("/api/healthz")
        assert r.status_code == 503
        assert r.json() == {"status": "error", "store": "sqlite", "db": "down"}
        assert c.get("/api/polls").status_code == 503


def test_secrets_can_come_from_files(tmp_path):
    token_file = tmp_path / "admin_token"
    token_file.write_text("file-based-admin-token-123\n")
    s = load_settings({"DATABASE_URL": "memory://", "ADMIN_TOKEN_FILE": str(token_file)})
    assert s.admin_token == "file-based-admin-token-123"


def test_unreadable_secret_file_is_a_clear_error(tmp_path):
    with pytest.raises(ConfigError, match="ADMIN_TOKEN_FILE"):
        load_settings({"DATABASE_URL": "memory://", "ADMIN_TOKEN_FILE": str(tmp_path / "missing")})
