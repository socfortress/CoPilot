import httpx
from loguru import logger

from app.integrations.modules.schema.acronis import CollectAcronis

MODULE_URL = "http://copilot-acronis-module/collect"
MODULE_IMAGE = "ghcr.io/socfortress/copilot-acronis-module:latest"


async def post_to_copilot_acronis_module(data: CollectAcronis) -> dict:
    """Run one collection in the copilot-acronis-module container.

    Raises:
        RuntimeError: when the container can't be reached (it is optional and not in the default
            docker-compose stack) or answers with an error. The module's own `detail` is a fixed
            sentence naming what failed (never a credential or Acronis' answer), so it is kept.
    """
    # `data` renders its credentials as `SecretStr('**********')`; `data.to_wire()` must never be logged.
    logger.info(f"Sending POST request to {MODULE_URL} for customer {data.customer_code} ({data.time_range})")
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(MODULE_URL, json=data.to_wire(), timeout=120)
    except httpx.ConnectError as exc:
        raise RuntimeError(
            f"Could not reach the Acronis module at {MODULE_URL} ({exc}). This container is optional and is not "
            f"started by the default docker-compose stack: run {MODULE_IMAGE} as copilot-acronis-module on the same "
            "Docker network as copilot-backend to enable Acronis collection.",
        ) from exc

    if response.is_success:
        return response.json()
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if isinstance(detail, str) and detail:
        raise RuntimeError(f"The Acronis module answered HTTP {response.status_code}: {detail[:1000]}")
    raise RuntimeError(f"The Acronis module answered HTTP {response.status_code}")
