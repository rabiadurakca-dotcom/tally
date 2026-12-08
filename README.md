# tally

**Live polls.** Ask a question, share the link, watch the votes land.

Built by the tally product team. This README is for developers working on the app.
**Putting tally into production? Start with [PROJECT.md](PROJECT.md).**

## What's inside

```
api/        the HTTP API: Python 3.14 + FastAPI. Every route lives under /api.
web/        the front end: plain HTML, CSS and JavaScript files. No build step.
scripts/    devserver.py, a laptop-only web server (see "Run it on your laptop").
```

How the pieces talk to each other:

```
browser ──► web server ──► static files from web/        /   /p/<id>   /app.js   /style.css ...
                     └──► /api/...  ──►  API :8000  ──►  SQLite file (DATABASE_URL)
```

The browser only ever calls **same-origin** `/api/...`. The API sends no CORS headers, so
whatever serves `web/` must also forward `/api/` to the API.

## Run it on your laptop

You need Python 3.14.

```bash
cd api
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

# a real database: one SQLite file (created on first start)
DATABASE_URL=sqlite:///tally-dev.db ADMIN_TOKEN=dev-admin-token-123456 uvicorn app.main:app --reload
# or the in-memory store (everything is gone when you stop it): DATABASE_URL=memory://
```

In a second terminal, from the repo root:

```bash
python scripts/devserver.py            # open http://127.0.0.1:8080
```

`devserver.py` serves `web/`, answers `/p/<id>` with `poll.html` and forwards `/api/` to the API
on port 8000. It is a convenience for laptops only: no TLS, no limits, no security headers.

## Configuration

Everything is configured with environment variables.

| Variable | Required | Default | What it does |
|---|---|---|---|
| `DATABASE_URL` | yes | | `sqlite:////data/tally.db`: a SQLite file (four slashes = an absolute path; the folder must be writable). `memory://` = in-memory store (laptops and tests). |
| `ADMIN_TOKEN` | yes | | Bearer token for creating, closing and deleting polls. At least 16 characters: the API refuses to start without one. |
| `GIT_SHA` | no | `dev` | The commit the API was built from. Shown by `/api/version` and in the page footer. |
| `DOCS_ENABLED` | no | `true` | Serves the interactive API docs at `/api/docs` and `/api/openapi.json`. |

Secrets can also be read from files (e.g. mounted read-only): set `ADMIN_TOKEN_FILE=/run/secrets/admin_token`
instead of `ADMIN_TOKEN`.

## Notes for whoever runs this in production

From the app team, everything we know about how tally behaves:

- **Start command:** from `api/`, with the packages in `api/requirements.txt` installed:
  `uvicorn app.main:app --host 127.0.0.1 --port 8000`.
  uvicorn listens on `127.0.0.1` unless you pass `--host`: right when the web server runs next to it.
- **State:** all of it is in ONE file, the SQLite database named by `DATABASE_URL`. Keep that file's folder on
  persistent storage, or every restart starts empty. The API itself can be restarted or replaced at any time.
- **Schema:** on start-up the API creates the file and its tables if they are missing. No migration step.
- **Health:** `GET /api/healthz` returns `200 {"status":"ok","store":"sqlite","db":"up"}`, or `503` when the
  database file can't be used.
- **Disk:** the API writes only the database file (and SQLite's `-wal`/`-shm` files next to it). Logs go to stdout/stderr.
- **Backups:** `python -m app.dbtool dump` writes a consistent SQL dump of the database to stdout while the API
  keeps running; `python -m app.dbtool restore` reads one from stdin and replaces all polls and votes with it.
  Both use `DATABASE_URL`.
- **The front end** is a folder of plain files. The web server has to:
  1. serve the files in `web/`,
  2. answer `/p/<number>` with `web/poll.html` (poll pages are routed in the browser),
  3. forward `/api/...` to the API with the path unchanged.

## API

| Method | Path | Auth | What it does |
|---|---|---|---|
| `GET` | `/api/healthz` | | Health of the API and its database |
| `GET` | `/api/version` | | App version and commit |
| `GET` | `/api/polls` | | Polls, newest first (max 200) |
| `POST` | `/api/polls` | admin | Create: `{"question": "...", "options": ["...", "..."]}` (2 to 6 options) → `201` |
| `GET` | `/api/polls/{id}` | | One poll with its vote counts |
| `POST` | `/api/polls/{id}/votes` | | Vote: `{"option_id": 3, "voter_id": "<random id>"}` → `201`; `409` if already voted or closed |
| `POST` | `/api/polls/{id}/close` | admin | Stop voting |
| `DELETE` | `/api/polls/{id}` | admin | Delete the poll and its votes → `204` |
| `GET` | `/api/admin/stats` | admin | Counts, store type, uptime |

**admin** = header `Authorization: Bearer <ADMIN_TOKEN>`. The browser keeps a random `voter_id` in
localStorage: one vote per browser per poll.

## Tests

```bash
cd api
pytest                  # the API on the in-memory store, plus the SQLite store on a temporary file
```

## Dependencies

Every version is pinned: `api/requirements.txt` (runtime, direct and transitive) and
`api/requirements-dev.txt` (adds the test tools). Nothing else is needed at runtime: SQLite comes with Python.
