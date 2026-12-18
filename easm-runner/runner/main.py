"""The runner's HTTP API. Start it with ``uvicorn --factory runner.main:create_app``.

Every /v1 route needs ``Authorization: Bearer $EASM_RUNNER_TOKEN``. Answers are
``no-store``; errors are ``{"detail": <fixed text>, "code": <code>}``. The runner refuses
to start without Nmap, or without a way to open raw sockets (runner/toolchain.py).
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends
from fastapi import FastAPI
from fastapi import Request
from fastapi import Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from runner import PROFILES
from runner import SCHEMA
from runner import __version__
from runner import discover
from runner import probe
from runner import scan
from runner.errors import RunnerError
from runner.errors import http_error_handler
from runner.errors import runner_error_handler
from runner.errors import validation_error_handler
from runner.jobs import JobManager
from runner.jobs import KindRunner
from runner.models import JobPayload
from runner.profiles import process_rate
from runner.security import require_token
from runner.settings import Settings
from runner.sources import DEFAULT_SOURCES
from runner.sources import OPT_IN_SOURCES
from runner.toolchain import Toolchain
from runner.toolchain import ToolchainError
from runner.toolchain import detect

logger = logging.getLogger("easm_runner")

RUNNERS: dict[str, KindRunner] = {"scan": scan.run, "discover": discover.run, "probe": probe.run}


def create_app(
    settings: Settings | None = None,
    toolchain: Toolchain | None = None,
    runners: dict[str, KindRunner] | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    manager = JobManager(settings, toolchain, runners or RUNNERS)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not settings.token_configured:
            logger.warning("EASM_RUNNER_TOKEN is missing or shorter than 32 characters: every /v1 request will be refused")
        if manager.toolchain is None:
            try:
                manager.toolchain = await detect(settings)
            except ToolchainError as error:
                logger.error("the runner can't start: %s", error)
                raise
        for warning in manager.toolchain.warnings:
            logger.warning("toolchain: %s", warning)
        await manager.startup()
        logger.info(
            "EASM runner %s ready (Nmap %s, raw sockets by %s)",
            __version__,
            manager.toolchain.nmap_version,
            manager.toolchain.raw_mode,
        )
        yield
        await manager.shutdown()

    app = FastAPI(title="CoPilot EASM runner", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.jobs = manager
    app.add_exception_handler(RunnerError, runner_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)

    @app.middleware("http")
    async def no_store(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    authorized = [Depends(require_token)]

    @app.get("/healthz")
    async def healthz() -> dict:
        """Liveness, for Docker's health check. Says nothing else."""
        return {"status": "ok"}

    @app.get("/v1/health", dependencies=authorized)
    async def health() -> dict:
        return {
            "status": "ok",
            "runner_version": __version__,
            "schema": SCHEMA,
            **manager.toolchain.public(),
            "profiles": list(PROFILES),
            "packet_budget": settings.packet_budget,
            "max_concurrent": settings.max_concurrent,
            "process_rate": process_rate(settings.packet_budget, settings.max_concurrent),
            "running": manager.active_count(),
            "jobs": len(manager.jobs),
            "user_agent": settings.user_agent,
            "public_addresses": list(settings.public_addresses),
            "resolvers": list(settings.resolvers),
            "sources": {"default": list(DEFAULT_SOURCES), "opt_in": list(OPT_IN_SOURCES)},
        }

    @app.post("/v1/jobs", status_code=202, dependencies=authorized)
    async def start_job(payload: JobPayload) -> dict:
        job = await manager.start(payload.root)
        return job.public()

    @app.get("/v1/jobs/{job_id}", dependencies=authorized)
    async def job_status(job_id: str) -> dict:
        return manager.get(job_id).public()

    @app.get("/v1/jobs/{job_id}/result", dependencies=authorized)
    async def job_result(job_id: str) -> FileResponse:
        """The summary, then one record a line (README, "The result")."""
        return FileResponse(manager.result_path(manager.with_result(job_id)), media_type="application/x-ndjson")

    @app.delete("/v1/jobs/{job_id}", status_code=204, dependencies=authorized)
    async def delete_job(job_id: str) -> Response:
        await manager.delete(job_id)
        return Response(status_code=204)

    return app
