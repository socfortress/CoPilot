"""Fixed error codes and texts.

A response never carries a request's values, a tool's own messages or anything a scanned
host sent: failures are a code and a fixed text, and a refused request names only the
fields that were wrong and the kind of problem.
"""

from __future__ import annotations

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from runner import KINDS

MESSAGES = {
    "not_configured": "The runner has no EASM_RUNNER_TOKEN of at least 32 characters, so it accepts no requests.",
    "unauthorized": "Missing or wrong bearer token.",
    "invalid_request": "The request is not valid.",
    "refused_target": "An address is not one the runner may scan: it isn't public, or its range is too wide.",
    "too_many_targets": "The request names more addresses or names than one job may take.",
    "busy": "The runner is already running as many jobs as it may. Try again later.",
    "too_many_jobs": "The runner is holding too many finished jobs. Delete some, then try again.",
    "not_found": "No such job.",
    "not_ready": "The job has no result yet.",
    "no_raw_socket": "Nmap could not open a raw socket for its SYN or UDP scan. Check the container's NET_RAW and no-new-privileges (the README's Nmap section).",
    "nmap_failed": "Nmap stopped with an error.",
    "tool_failed": "A discovery or probe tool stopped with an error.",
    "output_invalid": "A tool's output could not be read.",
    "timeout": "The job ran past its time limit and was stopped.",
    "cancelled": "The job was cancelled.",
    "internal": "The runner failed unexpectedly.",
}


class RunnerError(Exception):
    def __init__(self, status_code: int, code: str, fields: list[dict] | None = None) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.fields = fields


def error_body(code: str) -> dict:
    return {"detail": MESSAGES[code], "code": code}


async def runner_error_handler(_request: Request, error: RunnerError) -> JSONResponse:
    body = error_body(error.code)
    if error.fields:
        body["fields"] = error.fields
    return JSONResponse(body, status_code=error.status_code)


def field_name(location) -> str:
    """A field's dotted path without FastAPI's ``body`` and the job kind Pydantic puts first
    for a tagged union (``targets.3``, not ``body.scan.targets.3``)."""
    parts = list(location)
    if parts and parts[0] == "body":
        parts = parts[1:]
    if parts and parts[0] in KINDS:
        parts = parts[1:]
    return ".".join(str(part) for part in parts)[:200] or "request"


async def validation_error_handler(_request: Request, error: RequestValidationError) -> JSONResponse:
    # FastAPI's default answer echoes each invalid value back. Name the fields and the kind
    # of problem only (an address that isn't public is "not_public", never the address).
    fields = []
    for item in error.errors()[:50]:
        fields.append({"field": field_name(item.get("loc", ())), "problem": str(item.get("type", "invalid"))[:64]})
    return JSONResponse({**error_body("invalid_request"), "fields": fields}, status_code=422)


async def http_error_handler(_request: Request, error: StarletteHTTPException) -> JSONResponse:
    if error.status_code == 404:
        return JSONResponse({"detail": "Not Found", "code": "not_found"}, status_code=404)
    if error.status_code == 405:
        return JSONResponse({"detail": "Method Not Allowed", "code": "invalid_request"}, status_code=405)
    return JSONResponse({"detail": "Request failed", "code": "invalid_request"}, status_code=error.status_code)
