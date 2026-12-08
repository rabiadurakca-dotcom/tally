import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.store import MemoryStore  # noqa: E402

ADMIN_TOKEN = "test-admin-token-0123456789"
ADMIN = {"Authorization": f"Bearer {ADMIN_TOKEN}"}


def build_client(store=None, git_sha="abc1234"):
    settings = Settings(database_url="memory://", admin_token=ADMIN_TOKEN, git_sha=git_sha)
    return TestClient(create_app(settings=settings, store=store or MemoryStore()))


@pytest.fixture
def client():
    with build_client() as c:
        yield c


@pytest.fixture
def poll(client):
    r = client.post("/api/polls", json={"question": "Best editor?", "options": ["vim", "emacs", "nano"]}, headers=ADMIN)
    assert r.status_code == 201, r.text
    return r.json()
