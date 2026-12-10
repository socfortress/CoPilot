"""The customer org's Shuffle notifications, read only (SB-28): failed workflow runs, app errors and the like, as
Shuffle records them, for the Shuffle app's head in Apps & Actions and a failed Shuffle block's recovery card.

- **One bounded read.** ``ShuffleClient.list_notifications`` (``GET /api/v1/notifications``, under ``SMALL_CAP``), all
  within ``NOTIFICATIONS_DEADLINE_SECONDS``. Shuffle has no paging or limit there (on OpenSearch its newest 1000): an
  answer over the cap is read once more with ``?status=unread`` (``unread_only``); still over it is a fixed 502.
- **Never a write.** Shuffle's mark-as-read and clear routes are never called; nothing is cached or remembered, and no
  read slot is held (like SB-17's browse: each request costs one Shuffle read).
- **Org filter.** Shuffle uses the ``Org-Id`` header only when it can; otherwise it answers for the key's user's own
  org (perhaps the parent org), so every item is kept only when its own ``org_id`` is this org's
  (``domain.shuffle.project_notifications``, fail closed), and a user's personal ones are dropped.
- **Scrubbed.** Every string without the key, the org id, an authorization value, a user id, an e-mail address or any
  URL's query; never the org id or name, a user id, the image or the tags. Links are rebuilt on Shuffle's UI
  (``PLAYBOOKS_SHUFFLE_UI_URL``, else the connector's URL) with their path only.

The routes have already checked the customer (``require_visible_customer``), resolved its org (``resolve_target``: SB-1's
shared org refused before any call), closed the DB session and asked Shuffle whether the org has sub-organizations
(SB-14, ``read``). This module refuses a shared org again for ``data`` (``require_unshared``), so even
``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG`` never lists another customer's notifications. A 429 is ``BrowseRefusal(503)``; a
Shuffle without the API (404) a 502 of its own; any other failure the caller's ``ShuffleError``. Nothing of the answer is
logged.
"""
from __future__ import annotations

import asyncio
import os
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple
from urllib.parse import urlsplit

from loguru import logger

from app.playbooks.domain import shuffle as S
from app.playbooks.services.shuffle_catalogue import cached_workflows
from app.playbooks.services.shuffle_client import ShuffleClient
from app.playbooks.services.shuffle_client import ShuffleError
from app.playbooks.services.shuffle_client import ShuffleTarget
from app.playbooks.services.shuffle_client import _usable_url
from app.playbooks.services.shuffle_client import require_unshared
from app.playbooks.services.shuffle_datastore_browse import BrowseRefusal
from app.time_utils import now_utc


def ui_base(target: ShuffleTarget) -> Optional[str]:
    """Shuffle's UI address: ``PLAYBOOKS_SHUFFLE_UI_URL`` when set and usable, else the connector's URL (the rule of
    ``shuffle_library.credential_setup_url``)."""
    return _usable_url(os.environ.get("PLAYBOOKS_SHUFFLE_UI_URL")) or _usable_url(target.base_url)


def _host(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    try:
        return urlsplit(url).hostname
    except ValueError:
        return None


def _workflow_names(target: ShuffleTarget) -> Dict[str, str]:
    """The org's workflow names CoPilot already holds (never a Shuffle call): ``{}`` when none are cached."""
    listing = cached_workflows(target)
    if listing is None:
        return {}
    return {wid: info.name for wid, info in listing.workflows.items() if isinstance(info.name, str)}


async def _read(target: ShuffleTarget) -> Tuple[List[Dict[str, Any]], bool]:
    async with ShuffleClient(target) as client:
        try:
            return await client.list_notifications(), False
        except ShuffleError as exc:
            if not exc.over_cap:
                raise
        logger.warning("Response Builder Shuffle notifications: the answer was over the cap; reading unread ones only")
        return await client.list_notifications(unread_only=True), True


async def read_notifications(target: ShuffleTarget, limit: int) -> Dict[str, Any]:
    """The org's newest notifications (1 to ``MAX_NOTIFICATIONS_LIMIT``), projected and scrubbed
    (``domain.shuffle.project_notifications``), with ``unread_only``, ``note``, ``limit`` and ``checked_at``. Raises
    ``BrowseRefusal`` (429: 503; still over the cap: 502; no notifications API: 502) or ``ShuffleError``."""
    limit = max(1, min(int(limit), S.MAX_NOTIFICATIONS_LIMIT))
    require_unshared(target, "data")
    try:
        async with asyncio.timeout(S.NOTIFICATIONS_DEADLINE_SECONDS):
            raw, unread_only = await _read(target)
    except TimeoutError:
        logger.warning("Response Builder Shuffle notifications timed out")
        raise ShuffleError("timeout") from None
    except ShuffleError as exc:
        if exc.kind == "notifications_rate_limited":
            raise BrowseRefusal(
                503,
                S.NOTIFICATIONS_RATE_LIMITED,
                S.DATASTORE_BROWSE_RATE_LIMITED_CODE,
                retry_after=S.BROWSE_RETRY_AFTER_SECONDS,
            ) from None
        if exc.over_cap:
            raise BrowseRefusal(502, S.NOTIFICATIONS_TOO_LARGE, S.NOTIFICATIONS_TOO_LARGE_CODE) from None
        if exc.kind == "not_found":
            raise BrowseRefusal(502, S.NOTIFICATIONS_UNSUPPORTED, S.NOTIFICATIONS_UNSUPPORTED_CODE) from None
        raise
    base = ui_base(target)
    hosts = tuple(h for h in (_host(base), _host(_usable_url(target.base_url))) if h)
    listing = S.project_notifications(
        raw,
        target.org_id,
        S.target_secrets(target),
        limit,
        ui_base=base,
        allowed_hosts=hosts,
        workflow_names=_workflow_names(target),
    )
    return {
        **listing,
        "unread_only": unread_only,
        "note": S.NOTIFICATIONS_UNREAD_ONLY_NOTE if unread_only else S.NOTIFICATIONS_ORDER_NOTE,
        "limit": limit,
        "checked_at": now_utc().isoformat(),
    }
