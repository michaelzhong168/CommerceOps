import fcntl
import logging
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from hmac import compare_digest
from pathlib import Path
from threading import Event, Thread

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import RequestResponseEndpoint
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import Response

from app.agent.runtime import LangGraphInspection
from app.application.inspection import Conflict, InspectionService, ResourceMissing
from app.infrastructure.csv_import import read_dataset
from app.infrastructure.knowledge_store import SQLiteKnowledgeStore
from app.infrastructure.semantic_embedding import local_encoder
from app.infrastructure.sqlite_store import SQLiteInspectionStore
from app.presentation.api import api_router
from app.presentation.knowledge_api import knowledge_router

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = Path(__file__).with_name("infrastructure") / "sample.csv"
LOG = logging.getLogger(__name__)


def create_app(
    database: Path | None = None,
    *,
    allowed_hosts: tuple[str, ...] = ("localhost", "127.0.0.1"),
    frontend: Path | None = ROOT / "apps" / "web" / "dist",
    desktop_token: str | None = None,
) -> FastAPI:
    database = (
        database
        or Path(
            os.environ.get("COMMERCEOPS_DB", str(ROOT / ".commerceops" / "workspace.sqlite3"))
        ).resolve()
    )
    store = SQLiteInspectionStore(database)
    knowledge = SQLiteKnowledgeStore(store, local_encoder())
    sample_csv = SAMPLE.read_bytes()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with database.with_suffix(database.suffix + ".lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise RuntimeError("CommerceOps already uses this workspace database") from error
            store.initialize()
            knowledge.initialize()
            sample = read_dataset("Amazon US · 7 日样例", sample_csv)
            store.save_dataset(replace(sample, id="sample", source="sample"))
            service = InspectionService(store, LangGraphInspection())
            stopping = Event()

            def work(action: Callable[[], bool], failure_message: str) -> None:
                while not stopping.is_set():
                    try:
                        if action():
                            continue
                    except Exception:
                        LOG.exception(failure_message)
                        stopping.wait(2)
                    stopping.wait(0.2)

            workers = [
                Thread(
                    target=work,
                    name="inspection-worker",
                    args=(service.run_next, "Inspection worker could not access the task queue"),
                )
            ]
            if knowledge.encoder is not None:
                workers.append(
                    Thread(
                        target=work,
                        name="knowledge-indexer",
                        args=(knowledge.index_batch, "Local semantic indexing failed"),
                    )
                )
            for worker in workers:
                worker.start()
            try:
                yield
            finally:
                stopping.set()
                for worker in workers:
                    worker.join()

    app = FastAPI(title="CommerceOps", version="2.1.5", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts))

    @app.middleware("http")
    async def local_access(request: Request, call_next: RequestResponseEndpoint) -> Response:
        bootstrap = False
        if desktop_token is not None:
            bootstrap = (
                request.method == "GET"
                and request.url.path == "/"
                and compare_digest(
                    request.headers.get("X-CommerceOps-Session", "").encode(),
                    desktop_token.encode(),
                )
            )
            authenticated = compare_digest(
                request.cookies.get("commerceops_session", "").encode(), desktop_token.encode()
            )
            if not (bootstrap or authenticated):
                return JSONResponse({"detail": "请从桌面应用打开工作区。"}, status_code=403)
        if request.method in {"POST", "DELETE"}:
            origin = request.headers.get("origin")
            if origin and origin != str(request.base_url).rstrip("/"):
                return JSONResponse({"detail": "仅允许从当前工作区提交。"}, status_code=403)
        response = await call_next(request)
        if desktop_token is not None:
            response.headers["Cache-Control"] = "no-store"
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; object-src 'none'; base-uri 'none'; "
                "frame-ancestors 'none'; form-action 'self'"
            )
            if bootstrap:
                response.set_cookie(
                    "commerceops_session", desktop_token, httponly=True, samesite="strict"
                )
        return response

    @app.exception_handler(ResourceMissing)
    async def missing(_request: Request, error: ResourceMissing) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=404)

    @app.exception_handler(Conflict)
    async def conflict(_request: Request, error: Conflict) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=409)

    app.include_router(api_router(store, sample_csv))
    app.include_router(knowledge_router(knowledge))
    if frontend is not None and frontend.is_dir():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="web")
    return app


app = create_app()
