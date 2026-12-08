"""tally - live polls. The HTTP API.

Every route lives under /api. The browser front end (../web) only ever calls same-origin /api/...,
so in production something has to serve web/ AND forward /api/ to this process.

Run (dev):         uvicorn app.main:app --reload
Run (production):  uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

import hmac
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

from .config import APP_NAME, APP_VERSION, ConfigError, Settings, docs_enabled, load_settings
from .models import PollCreate, PollOut, PollSummary, VoteIn
from .store import StoreUnavailable, VoteResult, make_store

log = logging.getLogger("tally")


def create_app(settings: Settings | None = None, store=None) -> FastAPI:
    show_docs = docs_enabled()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            s = settings or load_settings()
        except ConfigError as exc:
            log.error("configuration error: %s", exc)
            raise
        st = store or make_store(s.database_url)
        st.init(retries=s.db_connect_retries)
        app.state.settings = s
        app.state.store = st
        app.state.started_at = datetime.now(timezone.utc)
        log.info("tally %s (commit %s) ready, store=%s", APP_VERSION, s.git_sha, st.kind)
        yield
        st.close()

    app = FastAPI(
        title="tally API",
        version=APP_VERSION,
        lifespan=lifespan,
        docs_url="/api/docs" if show_docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if show_docs else None,
    )

    # ---- plumbing -----------------------------------------------------------------------
    @app.middleware("http")
    async def no_store_for_api(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/") and not request.url.path.startswith("/api/docs"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(StoreUnavailable)
    async def store_down(_: Request, exc: StoreUnavailable):
        log.error("database unavailable: %s", exc)
        return JSONResponse({"detail": "database unavailable, try again shortly"}, status_code=503)

    def get_store(request: Request):
        return request.app.state.store

    def require_admin(request: Request, authorization: str | None = Header(default=None)) -> None:
        expected = request.app.state.settings.admin_token
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(token.encode(), expected.encode()):
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "admin token required", headers={"WWW-Authenticate": "Bearer"}
            )

    # ---- operations ---------------------------------------------------------------------
    @app.get("/api/healthz", tags=["ops"])
    def healthz(request: Request, response: Response):
        st = request.app.state.store
        up = st.ping()
        if not up:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "status": "ok" if up else "error",
            "store": st.kind,
            "db": ("up" if up else "down") if st.kind == "sqlite" else "n/a",
        }

    @app.get("/api/version", tags=["ops"])
    def version(request: Request):
        s = request.app.state.settings
        return {
            "app": APP_NAME,
            "version": APP_VERSION,
            "commit": s.git_sha,
            "started_at": request.app.state.started_at.isoformat(timespec="seconds"),
        }

    # ---- polls --------------------------------------------------------------------------
    @app.get("/api/polls", response_model=list[PollSummary], tags=["polls"])
    def list_polls(st=Depends(get_store)):
        return st.list_polls()

    @app.post(
        "/api/polls",
        response_model=PollOut,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(require_admin)],
        tags=["admin"],
    )
    def create_poll(body: PollCreate, st=Depends(get_store)):
        return st.create_poll(body.question, body.options)

    @app.get("/api/polls/{poll_id}", response_model=PollOut, tags=["polls"])
    def get_poll(poll_id: int, st=Depends(get_store)):
        poll = st.get_poll(poll_id)
        if poll is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "poll not found")
        return poll

    @app.post("/api/polls/{poll_id}/votes", response_model=PollOut, status_code=status.HTTP_201_CREATED, tags=["polls"])
    def vote(poll_id: int, body: VoteIn, st=Depends(get_store)):
        result = st.vote(poll_id, body.option_id, body.voter_id)
        if result is VoteResult.NO_POLL:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "poll not found")
        if result is VoteResult.NO_OPTION:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "option not found in this poll")
        if result is VoteResult.CLOSED:
            raise HTTPException(status.HTTP_409_CONFLICT, "this poll is closed")
        if result is VoteResult.DUPLICATE:
            raise HTTPException(status.HTTP_409_CONFLICT, "you already voted in this poll")
        return st.get_poll(poll_id)

    @app.post("/api/polls/{poll_id}/close", response_model=PollOut, dependencies=[Depends(require_admin)], tags=["admin"])
    def close_poll(poll_id: int, st=Depends(get_store)):
        if not st.close_poll(poll_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "poll not found")
        return st.get_poll(poll_id)

    @app.delete(
        "/api/polls/{poll_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        dependencies=[Depends(require_admin)],
        tags=["admin"],
    )
    def delete_poll(poll_id: int, st=Depends(get_store)):
        if not st.delete_poll(poll_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "poll not found")
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.get("/api/admin/stats", dependencies=[Depends(require_admin)], tags=["admin"])
    def stats(request: Request, st=Depends(get_store)):
        started = request.app.state.started_at
        return {
            **st.stats(),
            "store": st.kind,
            "uptime_seconds": int(time.time() - started.timestamp()),
        }

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app()
