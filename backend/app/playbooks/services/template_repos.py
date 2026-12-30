"""Playbook templates read from GitHub repos (#1473), the way CoPilot Searches reads its detections.

Two kinds of source, both public or private GitHub repos holding template files (``services.template_files``), one
``.json`` per template, in any folder (the folder is shown as the template's path in the Library):

* **SOCFortress's repo**, ``PLAYBOOK_TEMPLATES_REPO`` (default ``socfortress/CoPilot-Playbook-Templates``) on
  ``PLAYBOOK_TEMPLATES_BRANCH`` (``main``), read with ``GITHUB_TOKEN`` when set. Its templates are every customer's, like
  the built-in ones; one with a built-in template's slug replaces it, so a template can be fixed without a release.
  ``PLAYBOOK_TEMPLATES_ENABLED=false`` reads nothing (an air-gapped deployment keeps the built-in templates).
* **A customer's own repo**: a pointer (repo, branch, optional read token, enabled) an admin sets per customer, kept in
  MinIO (bucket ``playbook-templates``, ``custom-repos/<customer_code>.json``) like CoPilot Searches' custom repos, never
  in the database. Its templates are that customer's only: listed and loaded only for someone who can see the customer,
  under ids ``template:custom:<customer_code>:<slug>`` (no ``/``: the id travels in a URL path).

Every file is checked as a save would check it (``template_files.parse_template_file``); a file that fails is skipped
and reported on its source's status (path and a fixed reason), never offered, and never costs the others. What can't be
read keeps what it had, and says why: a source (a revoked token doesn't empty the Library) and a single file whose
download fails (its template would vanish, or fall back to an older built-in one). Such a read is done again after
``RETRY_TTL`` rather than ``TTL``. The cache refreshes in the background (``BackgroundRefreshMixin``): a listing never
waits on GitHub.
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import re
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import NamedTuple
from typing import Optional
from urllib.parse import quote

import httpx
from loguru import logger

from app.integrations.copilot_searches.services.cache_support import (
    BackgroundRefreshMixin,
)
from app.playbooks.services.template_files import PROBLEM_UNREADABLE
from app.playbooks.services.template_files import parse_template_file

DEFAULT_REPO = "socfortress/CoPilot-Playbook-Templates"
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
BRANCH_RE = re.compile(r"^[A-Za-z0-9_./-]{1,200}$")
CUSTOM_PREFIX = "template:custom:"
#: At most this many template files are read from one repo, and this many at a time.
MAX_FILES = 500
FETCH_CONCURRENCY = 8
FETCH_ATTEMPTS = 2
#: After this many downloads fail in a row, a read doesn't try the rest: GitHub is limiting CoPilot, or only its API can be
#: reached (a firewall), and every file would wait for its own timeouts.
GIVE_UP_AFTER = 16
TIMEOUT_SECONDS = 20.0
#: How long a read is good for, and how long one that missed something (a source, a file, the customers' repo pointers).
TTL = timedelta(hours=1)
RETRY_TTL = timedelta(minutes=5)
#: Files a repo holds that aren't templates.
_NOT_TEMPLATES = re.compile(r"(^|/)(\.|schema/|package(-lock)?\.json$|tsconfig\.json$)")

BUCKET = "playbook-templates"
PREFIX = "custom-repos/"

#: Tests replace this with an ``httpx.MockTransport``.
_transport: Optional[httpx.AsyncBaseTransport] = None


def _env_bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    return default if v is None else v.strip().lower() not in ("0", "false", "no", "off", "")


def canonical_repo() -> Optional[Dict[str, Any]]:
    """SOCFortress's template repo, or None when reading it is switched off."""
    if not _env_bool("PLAYBOOK_TEMPLATES_ENABLED", True):
        return None
    repo = (os.getenv("PLAYBOOK_TEMPLATES_REPO") or DEFAULT_REPO).strip()
    branch = (os.getenv("PLAYBOOK_TEMPLATES_BRANCH") or "main").strip()
    if not REPO_RE.match(repo) or not BRANCH_RE.match(branch):
        logger.warning("Playbook templates: PLAYBOOK_TEMPLATES_REPO or _BRANCH is not a valid GitHub repo/branch")
        return None
    return {"repo": repo, "branch": branch, "token": None}


def _headers(token: Optional[str]) -> Dict[str, str]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "CoPilot-playbook-templates"}
    tok = token or os.getenv("GITHUB_TOKEN")
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    return headers


@dataclass
class SourceState:
    """What one source gave at its last read."""

    key: str  # "socfortress" or "customer:<code>"
    kind: str  # "socfortress" | "customer"
    repo: str
    branch: str
    customer_code: Optional[str] = None
    ok: bool = False
    error: Optional[str] = None
    fetched_at: Optional[str] = None
    templates: List[Dict[str, Any]] = field(default_factory=list)
    skipped: List[Dict[str, str]] = field(default_factory=list)
    truncated: bool = False
    #: False when something of it couldn't be read that may be read in a few minutes.
    complete: bool = False

    def status(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "kind": self.kind,
            "repo": self.repo,
            "branch": self.branch,
            "customer_code": self.customer_code,
            "ok": self.ok,
            "error": self.error,
            "fetched_at": self.fetched_at,
            "template_count": len(self.templates),
            "skipped": list(self.skipped),
            "truncated": self.truncated,
        }


class FetchProblem(Exception):
    """A repo that couldn't be read, with a fixed text for its status."""


class _File(NamedTuple):
    """One file of a read: its template, or why there is none. ``missed``: it couldn't be downloaded. ``again``: asking
    again in a few minutes may help."""

    path: str
    template: Optional[Dict[str, Any]] = None
    problem: Optional[str] = None
    missed: bool = False
    again: bool = False


def _checked(path: str, raw: bytes) -> _File:
    """A downloaded file through ``parse_template_file``: a check that raises skips that file, never the repo."""
    try:
        return _File(path, *parse_template_file(raw))
    except Exception as exc:
        logger.warning(f"Playbook templates: checking {path} failed ({type(exc).__name__})")
        return _File(path, None, PROBLEM_UNREADABLE)


async def _download(client: httpx.AsyncClient, repo: str, branch: str, path: str) -> _File:
    """One file, tried up to ``FETCH_ATTEMPTS`` times: a refused connection, a timeout or a 5xx is often gone at once.
    Any other answer is not (a rate limit least of all)."""
    file = _File(path)
    for _ in range(FETCH_ATTEMPTS):
        try:
            r = await client.get(f"https://raw.githubusercontent.com/{repo}/{branch}/{quote(path)}")
        except httpx.HTTPError:
            file = _File(path, None, "could not be downloaded", missed=True, again=True)
            continue
        if r.status_code == 200:
            return _checked(path, r.content)
        file = _File(path, None, f"could not be downloaded ({r.status_code})", missed=True, again=r.status_code != 404)
        if r.status_code < 500:
            break
    return file


async def fetch_repo_templates(repo: str, branch: str, token: Optional[str], before: Iterable[Dict[str, Any]] = ()) -> Dict[str, Any]:
    """Every template file of ``repo`` at ``branch``: ``{templates, skipped, truncated, complete}``, each template with its
    ``path`` (the file's folder, ``windows/sysmon/event-10-process-access``). ``before``: the templates an earlier read of
    the same repo and branch gave. A file still in the repo that can't be downloaded keeps the one it had, and is listed
    in ``skipped`` with the reason. ``complete``: nothing is worth asking for again soon. Raises ``FetchProblem``."""
    if not REPO_RE.match(repo or "") or not BRANCH_RE.match(branch or ""):
        raise FetchProblem("Not a valid GitHub repo (owner/name) or branch.")
    async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, headers=_headers(token), transport=_transport, follow_redirects=False) as client:
        try:
            resp = await client.get(f"https://api.github.com/repos/{repo}/git/trees/{branch}", params={"recursive": "1"})
        except httpx.HTTPError as exc:
            raise FetchProblem(f"Could not reach GitHub ({type(exc).__name__}).") from None
        if resp.status_code == 404:
            raise FetchProblem("Repo or branch not found, or the token can't read it.")
        if resp.status_code in (401, 403):
            raise FetchProblem(f"GitHub refused the request ({resp.status_code}): check the token, or the rate limit.")
        if resp.status_code != 200:
            raise FetchProblem(f"GitHub answered {resp.status_code}.")
        try:
            answer = resp.json()
        except ValueError:
            answer = None
        tree = answer.get("tree") if isinstance(answer, dict) else None
        if not isinstance(tree, list):
            raise FetchProblem("GitHub's answer was not readable.")
        paths = sorted(
            item["path"]
            for item in tree
            if isinstance(item, dict)
            and item.get("type") == "blob"
            and isinstance(item.get("path"), str)
            and item["path"].endswith(".json")
            and not _NOT_TEMPLATES.search(item["path"])
        )
        truncated = len(paths) > MAX_FILES
        paths = paths[:MAX_FILES]
        sem = asyncio.Semaphore(FETCH_CONCURRENCY)

        failed_in_a_row = 0

        async def one(path: str) -> _File:
            nonlocal failed_in_a_row
            async with sem:
                if failed_in_a_row >= GIVE_UP_AFTER:
                    return _File(path, None, "could not be downloaded", missed=True, again=True)
                file = await _download(client, repo, branch, path)
                failed_in_a_row = failed_in_a_row + 1 if file.again else 0
                return file

        files = await asyncio.gather(*(one(p) for p in paths))
    earlier = {t["file"]: t for t in before}
    templates: List[Dict[str, Any]] = []
    skipped: List[Dict[str, str]] = []
    seen: Dict[str, str] = {}
    for path, template, problem, missed, _again in files:
        if missed and path in earlier:
            template = earlier[path]
            skipped.append({"path": path, "reason": f"{problem}: the version read before is kept"})
        if template is None:
            skipped.append({"path": path, "reason": problem or "not a template"})
            continue
        if template["slug"] in seen:
            skipped.append({"path": path, "reason": f"slug already used by {seen[template['slug']]}"})
            continue
        seen[template["slug"]] = path
        folder = path.rsplit("/", 1)[0] if "/" in path else ""
        templates.append({**template, "path": folder, "file": path})
    complete = not any(f.again for f in files)
    return {"templates": templates, "skipped": skipped, "truncated": truncated, "complete": complete}


# --- customer repo pointers (MinIO) ------------------------------------------------------------------------------


def normalize_pointer(cfg: Dict[str, Any], customer_code: str) -> Dict[str, Any]:
    return {
        "customer_code": customer_code,
        "repo": str(cfg.get("repo") or "").strip(),
        "branch": str(cfg.get("branch") or "main").strip() or "main",
        "token": cfg.get("token") or None,
        "enabled": bool(cfg.get("enabled", True)),
    }


def redact_pointer(record: Dict[str, Any]) -> Dict[str, Any]:
    """A pointer safe to return: whether a token is set, never the token."""
    return {
        "customer_code": record.get("customer_code"),
        "repo": record.get("repo"),
        "branch": record.get("branch"),
        "enabled": bool(record.get("enabled", True)),
        "has_token": bool(record.get("token")),
    }


def _object_name(customer_code: str) -> str:
    return f"{PREFIX}{customer_code}.json"


async def _minio():
    from app.data_store.data_store_session import create_session

    client = await create_session()
    if not await client.bucket_exists(BUCKET):
        await client.make_bucket(BUCKET)
    return client


async def list_pointers() -> List[Dict[str, Any]]:
    import aiohttp

    client = await _minio()
    out: List[Dict[str, Any]] = []
    async with aiohttp.ClientSession() as http:
        async for obj in client.list_objects(BUCKET, prefix=PREFIX, recursive=True):
            # miniopy_async yields None for an empty listing (the correlation store guards the same way)
            name = getattr(obj, "object_name", None) if obj is not None else None
            if not name or not name.endswith(".json"):
                continue
            code = name[len(PREFIX) : -len(".json")]
            try:
                resp = await client.get_object(BUCKET, name, http)
                data = await resp.read()
                resp.close()
                out.append(normalize_pointer(json.loads(data), code))
            except Exception as exc:  # one unreadable record never hides the others
                logger.warning(f"Playbook templates: skipping an unreadable repo pointer ({type(exc).__name__})")
    return out


async def get_pointer(customer_code: str) -> Optional[Dict[str, Any]]:
    for p in await list_pointers():
        if p["customer_code"] == customer_code:
            return p
    return None


async def save_pointer(customer_code: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
    record = normalize_pointer(cfg, customer_code)
    body = json.dumps(record).encode("utf-8")
    client = await _minio()
    await client.put_object(BUCKET, _object_name(customer_code), io.BytesIO(body), len(body), content_type="application/json")
    return record


async def delete_pointer(customer_code: str) -> None:
    client = await _minio()
    try:
        await client.remove_object(BUCKET, _object_name(customer_code))
    except Exception as exc:
        logger.warning(f"Playbook templates: could not delete a repo pointer ({type(exc).__name__})")


# --- the cache ---------------------------------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(timezone.utc)


class TemplateRepoCache(BackgroundRefreshMixin):
    """The templates of every source at its last read. Built-in templates are never here (``library``)."""

    def __init__(self) -> None:
        self._sources: Dict[str, SourceState] = {}
        self._last_refresh: Optional[datetime] = None
        #: Whether the last read got everything: every source, every file, and the customers' repo pointers.
        self._complete = False
        self._lock = asyncio.Lock()

    @property
    def is_stale(self) -> bool:
        return self._last_refresh is None or _now() - self._last_refresh > (TTL if self._complete else RETRY_TTL)

    async def _read(self, state: SourceState, token: Optional[str]) -> SourceState:
        old = self._sources.get(state.key)
        if old is not None and (old.repo, old.branch) != (state.repo, state.branch):
            old = None  # another repo's templates are never this one's
        try:
            got = await fetch_repo_templates(state.repo, state.branch, token, before=old.templates if old else ())
        except Exception as exc:  # never let one source stop the refresh
            # Keep what it had: a revoked token, a GitHub outage or a bug here doesn't empty the Library.
            if isinstance(exc, FetchProblem):
                state.error = str(exc)
            else:
                logger.warning(f"Playbook templates: reading {state.key} failed ({type(exc).__name__})")
                state.error = "Could not read the repo."
            if old is not None:
                state.templates, state.skipped = old.templates, old.skipped
                state.fetched_at, state.truncated = old.fetched_at, old.truncated
            return state
        state.ok, state.error = True, None
        state.templates, state.skipped, state.truncated = got["templates"], got["skipped"], got["truncated"]
        state.complete = got["complete"]
        state.fetched_at = _now().isoformat()
        for t in state.templates:
            t["source"] = state.kind
            t["source_repo"] = state.repo
            t["customer_code"] = state.customer_code
        return state

    async def refresh(self) -> None:
        async with self._lock:
            sources: Dict[str, SourceState] = {}
            canon = canonical_repo()
            jobs = []
            if canon is not None:
                jobs.append(self._read(SourceState("socfortress", "socfortress", canon["repo"], canon["branch"]), canon["token"]))
            try:
                pointers = await list_pointers()
            except Exception as exc:
                logger.warning(f"Playbook templates: the customer repo pointers could not be read ({type(exc).__name__})")
                pointers = None
            if pointers is None:
                # MinIO unreadable: keep every customer source as it was
                sources.update({k: v for k, v in self._sources.items() if v.kind == "customer"})
            else:
                for p in pointers:
                    if not p.get("enabled") or not p.get("repo"):
                        continue
                    code = p["customer_code"]
                    jobs.append(
                        self._read(SourceState(f"customer:{code}", "customer", p["repo"], p["branch"], customer_code=code), p.get("token")),
                    )
            for state in await asyncio.gather(*jobs):
                sources[state.key] = state
            self._complete = pointers is not None and all(s.complete for s in sources.values())
            self._sources = sources
            self._last_refresh = _now()
            total = sum(len(s.templates) for s in sources.values())
            logger.info(f"Playbook templates: {total} template(s) from {len(sources)} repo(s)")

    def socfortress_templates(self) -> List[Dict[str, Any]]:
        s = self._sources.get("socfortress")
        return list(s.templates) if s else []

    def customer_templates(self, customer_code: str) -> List[Dict[str, Any]]:
        s = self._sources.get(f"customer:{customer_code}")
        return list(s.templates) if s else []

    def customer_codes(self) -> List[str]:
        return sorted(s.customer_code for s in self._sources.values() if s.kind == "customer" and s.customer_code)

    def statuses(self) -> List[Dict[str, Any]]:
        return [s.status() for s in sorted(self._sources.values(), key=lambda s: (s.kind != "socfortress", s.key))]

    def reset(self) -> None:
        """Tests: forget every source."""
        self._sources = {}
        self._last_refresh = None
        self._complete = False


template_repo_cache = TemplateRepoCache()


def custom_template_id(customer_code: str, slug: str) -> str:
    return f"{CUSTOM_PREFIX}{customer_code}:{slug}"


def parse_custom_template_id(item_id: str) -> Optional[tuple]:
    """``(customer_code, slug)`` for ``template:custom:<code>:<slug>``, else None."""
    if not item_id.startswith(CUSTOM_PREFIX):
        return None
    rest = item_id[len(CUSTOM_PREFIX) :]
    code, sep, slug = rest.rpartition(":")
    return (code, slug) if sep and code and slug else None
