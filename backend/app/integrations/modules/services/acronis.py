import asyncio
import time
from typing import Dict
from typing import Optional

import httpx
from loguru import logger

from app.integrations.modules.schema.acronis import CollectAcronis

MODULE_URL = "http://copilot-acronis-module/collect"
MODULE_IMAGE = "ghcr.io/socfortress/copilot-acronis-module:latest"
MODULE_TIMEOUT_SECONDS = 120
#: How long a customer counts as still being collected after CoPilot stopped waiting for the module.
STILL_COLLECTING_SECONDS = 15 * 60
#: How long a customer is left alone after the module answered: what it shipped takes a moment to be
#: searchable (Graylog's output batches, the indexer's refresh), and a collection started before
#: then would not find it in the index and ship it again.
SETTLE_SECONDS = 30
COUNTS = ("incidents", "detections", "alerts")

#: One collection per customer at a time, in this process. The module skips what the customer's
#: index already holds, so two collections at once would both ship what neither had shipped yet,
#: and the new incidents would raise their alerts twice.
_collections: Dict[str, asyncio.Lock] = {}
#: Until when (`_monotonic()`) a customer is left alone: its last collection's events may not be in
#: the index yet, or the module may still be shipping a collection CoPilot stopped waiting for (the
#: module goes on with a request whose caller has gone).
_busy_until: Dict[str, float] = {}


def _monotonic() -> float:
    return time.monotonic()


def _key(customer_code: str) -> str:
    return customer_code.casefold()


def collection_lock(customer_code: str) -> asyncio.Lock:
    """The lock held while a customer is collected, by the scheduled job or the analyst route."""
    return _collections.setdefault(_key(customer_code), asyncio.Lock())


def collection_running(customer_code: str) -> bool:
    """Whether a collection of the customer is under way or has just ended: by this process now, or
    within `SETTLE_SECONDS` of the module's answer, or `STILL_COLLECTING_SECONDS` of CoPilot giving
    up on it."""
    if collection_lock(customer_code).locked():
        return True
    until = _busy_until.get(_key(customer_code))
    if until is None:
        return False
    if _monotonic() < until:
        return True
    _busy_until.pop(_key(customer_code), None)
    return False


def _hold(customer_code: str, seconds: float) -> None:
    key = _key(customer_code)
    _busy_until[key] = max(_busy_until.get(key, 0.0), _monotonic() + seconds)


def _gave_up(customer_code: str, what: str) -> "AcronisModuleError":
    _hold(customer_code, STILL_COLLECTING_SECONDS)
    return AcronisModuleError(
        f"{what} It may still be collecting, so this customer is not collected again for {STILL_COLLECTING_SECONDS // 60} minutes.",
    )


def _counts(body) -> Optional[Dict[str, int]]:
    """The module's counts, or None if its answer isn't an object with all three as whole numbers
    of at least 0 (the module always sends them)."""
    if not isinstance(body, dict):
        return None
    counts = {name: body.get(name) for name in COUNTS}
    for value in counts.values():
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return None
    return counts


class AcronisModuleError(RuntimeError):
    """A collection the module did not complete.

    Its message is CoPilot's own sentence, or the module's `detail`, which is a fixed sentence
    naming what failed (never a credential or Acronis' answer), so it can be shown to the caller. A
    network error's own text goes to the log only.
    """


async def post_to_copilot_acronis_module(data: CollectAcronis) -> Dict[str, int]:
    """Run one collection in the copilot-acronis-module container; returns its counts.

    Raises:
        AcronisModuleError: when the container can't be reached (it is optional and not in the
            default docker-compose stack), doesn't answer in time, or answers with an error or
            with something other than its counts. Once the request may have reached it, a failure
            to answer leaves the customer counted as being collected (`collection_running`), and
            so does any answer, for `SETTLE_SECONDS`.
    """
    # `data` renders its credentials as `SecretStr('**********')`; `data.to_wire()` must never be logged.
    logger.info(f"Sending POST request to {MODULE_URL} for customer {data.customer_code} ({data.time_range})")
    try:
        # Never through a host proxy: the body carries the customer's Acronis secret and the indexer's
        # password, in plain HTTP on the Docker network.
        async with httpx.AsyncClient(trust_env=False) as client:
            response = await client.post(MODULE_URL, json=data.to_wire(), timeout=MODULE_TIMEOUT_SECONDS)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        # Never sent: nothing is under way.
        logger.error(f"Could not reach the Acronis module at {MODULE_URL} ({type(exc).__name__}): {exc}")
        raise AcronisModuleError(
            f"Could not reach the Acronis module at {MODULE_URL}. This container is optional and is not started by the "
            f"default docker-compose stack: run {MODULE_IMAGE} as copilot-acronis-module on the same Docker network as "
            "copilot-backend to enable Acronis collection.",
        ) from exc
    except httpx.TimeoutException as exc:
        logger.error(f"The Acronis module did not answer within {MODULE_TIMEOUT_SECONDS} seconds ({type(exc).__name__})")
        raise _gave_up(data.customer_code, f"The Acronis module did not answer within {MODULE_TIMEOUT_SECONDS} seconds.") from exc
    except httpx.HTTPError as exc:
        logger.error(f"The connection to the Acronis module failed ({type(exc).__name__}): {exc}")
        raise _gave_up(data.customer_code, "The connection to the Acronis module failed before it answered.") from exc

    _hold(data.customer_code, SETTLE_SECONDS)
    if response.is_success:
        try:
            counts = _counts(response.json())
        except ValueError:
            counts = None
        if counts is None:
            logger.error(f"The Acronis module answered HTTP {response.status_code} with something other than its counts")
            raise AcronisModuleError("The Acronis module's answer could not be read.")
        return counts
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, str) and detail:
        raise AcronisModuleError(f"The Acronis module answered HTTP {response.status_code}: {detail[:1000]}")
    raise AcronisModuleError(f"The Acronis module answered HTTP {response.status_code}")
