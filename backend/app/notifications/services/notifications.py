"""
Notification routing service — CRUD for routes, the dispatch loop, and
a read-only view over the dispatch log.

The dispatch loop is the heart of the module. It's called via
`POST /notifications/dispatch` (Talon's after-investigation hook) and
walks every enabled route for the customer, filters by trigger and
severity, formats the message body per channel, calls the appropriate
dispatcher, and records the outcome in `notification_dispatch_log`. The
log row is what gives us idempotency — re-dispatching the same
(route, dedupe_key) pair is a no-op. The key travels on the event, so
each trigger decides its own dedupe semantics.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime
from itertools import groupby
from operator import itemgetter
from typing import Any
from typing import Awaitable
from typing import Callable
from typing import Collection
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple
from uuid import uuid4

from fastapi import HTTPException
from loguru import logger
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import and_
from sqlalchemy import desc
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.customer_portal.services.ai_reports import is_ai_reports_enabled
from app.db.universal_models import CustomerNotificationRoute
from app.db.universal_models import CustomerShuffleIntegration
from app.db.universal_models import NotificationDispatchLog
from app.db.universal_models import NotificationTemplate
from app.notifications.channels import DispatchContext
from app.notifications.channels import SendResult
from app.notifications.channels import get_channel
from app.notifications.channels.base import RenderedMessage
from app.notifications.channels.shuffle import get_shuffle_connector
from app.notifications.channels.webhook import full_report_for_route
from app.notifications.schema.events import EntityType
from app.notifications.schema.events import NotificationEvent
from app.notifications.schema.events import event_from_dispatch_request
from app.notifications.schema.notifications import AI_SOURCED_TRIGGERS
from app.notifications.schema.notifications import ATTACK_SURFACE_TRIGGERS
from app.notifications.schema.notifications import AUTOMATION_TRIGGERS
from app.notifications.schema.notifications import CARD_TRIGGERS
from app.notifications.schema.notifications import DUAL_SCOPE_TRIGGERS
from app.notifications.schema.notifications import INTERNAL_ONLY_ROUTE_TRIGGERS
from app.notifications.schema.notifications import INTERNAL_TRIGGERS
from app.notifications.schema.notifications import SEVERITY_ORDER
from app.notifications.schema.notifications import SLA_TRIGGERS
from app.notifications.schema.notifications import DispatchOutcome
from app.notifications.schema.notifications import DispatchRequest
from app.notifications.schema.notifications import DispatchResponse
from app.notifications.schema.notifications import DispatchStatus
from app.notifications.schema.notifications import NotificationChannel
from app.notifications.schema.notifications import NotificationRouteCreate
from app.notifications.schema.notifications import NotificationRouteUpdate
from app.notifications.schema.notifications import NotificationScope
from app.notifications.schema.notifications import NotificationSeverity
from app.notifications.schema.notifications import NotificationTrigger
from app.notifications.schema.notifications import ShuffleApp
from app.notifications.schema.notifications import ShuffleIntegrationCreate
from app.notifications.schema.notifications import ShuffleIntegrationUpdate
from app.notifications.schema.notifications import ShuffleOrg
from app.notifications.services.ai_report_context import named_report_id
from app.notifications.services.ai_report_context import safe_load_ai_report_context
from app.notifications.services.dispatchers import (
    list_shuffle_apps as shuffle_apps_client,
)
from app.notifications.services.dispatchers import (
    list_shuffle_orgs as shuffle_orgs_client,
)
from app.notifications.services.dispatchers import (
    verify_shuffle_org as verify_shuffle_org_client,
)
from app.notifications.services.event_builders import attack_surface_sample_event
from app.notifications.services.event_builders import wazuh_rules_sample_event
from app.notifications.services.payload_v1 import ai_report_v1_for_route
from app.notifications.services.payload_v1 import ai_report_v1_json
from app.notifications.services.payload_v1 import report_permitted_for_route
from app.notifications.services.rendering import MENTIONS_REPORT_VAR
from app.notifications.services.rendering import render_body
from app.notifications.services.templates import SLA_SAMPLE_CONTEXT
from app.notifications.services.templates import assert_template_usable
from app.notifications.services.templates import automation_sample_context
from app.notifications.services.templates import build_branding_context
from app.notifications.services.templates import card_sample_context
from app.notifications.services.templates import ops_sample_context
from app.notifications.services.templates import resolve_template_for_route

# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------


async def list_routes(customer_code: str, session: AsyncSession) -> List[CustomerNotificationRoute]:
    """All routes for a customer, newest-first. UI list source."""
    result = await session.execute(
        select(CustomerNotificationRoute)
        .where(CustomerNotificationRoute.customer_code == customer_code)
        .order_by(desc(CustomerNotificationRoute.created_at)),
    )
    return result.scalars().all()


async def get_route(route_id: int, customer_code: str, session: AsyncSession) -> CustomerNotificationRoute:
    """Single route, scoped by customer to keep the tenant boundary
    explicit at lookup time."""
    result = await session.execute(
        select(CustomerNotificationRoute).where(
            CustomerNotificationRoute.id == route_id,
            CustomerNotificationRoute.customer_code == customer_code,
        ),
    )
    route = result.scalars().first()
    if not route:
        raise HTTPException(status_code=404, detail="Route not found")
    return route


def _refuse_internal_only_trigger(scope: str, trigger: Any) -> None:
    """A customer route may not be saved with an internal-only trigger (`talon_ops_finding`): it
    resolves against internal routes only, so the route would never fire, and what it carries is
    the SOC's alone (talon-analyst D96). A 400 the operator can act on, not silent dead config."""
    value = trigger.value if hasattr(trigger, "value") else trigger
    if scope != NotificationScope.INTERNAL.value and value in INTERNAL_ONLY_ROUTE_TRIGGERS:
        raise HTTPException(status_code=400, detail=f"{value!r} is for internal routes only: it never reaches a customer's route.")


def _enforce_scope_invariant(scope: str, customer_code: Optional[str]) -> Optional[str]:
    """A customer route must name a tenant; an internal route must not.

    Returning the coerced code keeps the two callers from drifting. Raising a
    400 rather than silently fixing it: a client sending scope='internal' with a
    customer_code has a bug worth surfacing.
    """
    if scope == NotificationScope.INTERNAL.value:
        if customer_code:
            raise HTTPException(status_code=400, detail="An internal-scope route must not name a customer.")
        return None
    if not customer_code:
        raise HTTPException(status_code=400, detail="A customer-scope route requires a customer_code.")
    return customer_code


async def list_internal_routes(session: AsyncSession) -> List[CustomerNotificationRoute]:
    """Every internal-scope route. Deployment-wide — they belong to no tenant."""
    result = await session.execute(
        select(CustomerNotificationRoute)
        .where(CustomerNotificationRoute.scope == NotificationScope.INTERNAL.value)
        .order_by(desc(CustomerNotificationRoute.created_at)),
    )
    return result.scalars().all()


async def get_internal_route(route_id: int, session: AsyncSession) -> CustomerNotificationRoute:
    """Single internal route. Scoped in the query rather than trusting the id,
    so a customer route's id can't be reached through the internal endpoints."""
    result = await session.execute(
        select(CustomerNotificationRoute).where(
            CustomerNotificationRoute.id == route_id,
            CustomerNotificationRoute.scope == NotificationScope.INTERNAL.value,
        ),
    )
    route = result.scalars().first()
    if not route:
        raise HTTPException(status_code=404, detail="Internal route not found")
    return route


def _reject_shuffle_for_internal(payload_channel: Optional[str]) -> None:
    """Shuffle is unavailable to internal routes.

    `shuffle_integration_id` is an FK to `customer_shuffle_integration`, which is
    per-customer — a route belonging to no tenant has no integration to point
    at. Caught here rather than at dispatch, where it would surface as a
    confusing "integration is missing" failure.
    """
    if payload_channel == NotificationChannel.SHUFFLE.value:
        raise HTTPException(
            status_code=400,
            detail=(
                "Shuffle is not available for internal routes: a Shuffle integration belongs to a "
                "specific customer, and an internal route belongs to none. Use webhook or email."
            ),
        )


async def create_internal_route(
    payload: NotificationRouteCreate,
    created_by: Optional[str],
    session: AsyncSession,
) -> CustomerNotificationRoute:
    """Create a route that belongs to no tenant.

    Forces scope='internal' rather than trusting the payload — these endpoints
    are the internal surface by definition, and honouring a 'customer' scope
    here would create a route with no customer_code that the customer-scoped
    dispatch path could never find.
    """
    _reject_shuffle_for_internal(payload.channel.value)
    if payload.scope != NotificationScope.INTERNAL:
        raise HTTPException(status_code=400, detail="This endpoint creates internal-scope routes only.")

    if payload.template_id:
        await assert_template_usable(
            payload.template_id,
            channel=payload.channel.value,
            trigger=payload.trigger.value,
            customer_code=None,
            session=session,
        )

    route = CustomerNotificationRoute(
        customer_code=None,
        scope=NotificationScope.INTERNAL.value,
        recipient_mode=payload.recipient_mode.value,
        notify_on_self_assign=payload.notify_on_self_assign,
        name=payload.name,
        trigger=payload.trigger.value,
        channel=payload.channel.value,
        destination=payload.destination or "",
        min_severity=payload.min_severity.value,
        format_template=payload.format_template,
        template_id=payload.template_id,
        enabled=payload.enabled,
        created_by=created_by,
        shuffle_integration_id=None,
        config=json.dumps(payload.config or {}),
    )
    session.add(route)
    await session.commit()
    await session.refresh(route)
    return route


async def update_internal_route(
    route_id: int,
    payload: NotificationRouteUpdate,
    session: AsyncSession,
) -> CustomerNotificationRoute:
    route = await get_internal_route(route_id, session)
    data = payload.model_dump(exclude_unset=True)

    new_channel = data.get("channel")
    new_channel_value = new_channel.value if hasattr(new_channel, "value") else (new_channel or route.channel)
    _reject_shuffle_for_internal(new_channel_value)

    # Scope and customer_code are fixed for these routes; silently ignoring an
    # attempt to change them would let a PATCH strand the route in a scope its
    # dispatch path can't reach.
    if "scope" in data and data["scope"] != NotificationScope.INTERNAL:
        raise HTTPException(status_code=400, detail="An internal route's scope cannot be changed.")
    data.pop("scope", None)

    if "config" in data or "channel" in data or "recipient_mode" in data:
        provider = get_channel(new_channel_value)
        if provider is None:
            raise HTTPException(status_code=400, detail=f"Unsupported channel: {new_channel_value}")
        raw_config = data.get("config")
        if raw_config is None and "config" not in data:
            raw_config = json.loads(route.config) if route.config else {}
        try:
            data["config"] = provider.config_schema.model_validate(raw_config or {}).model_dump()
        except PydanticValidationError as e:
            raise HTTPException(status_code=400, detail=f"Invalid config for channel '{new_channel_value}': {e}") from e

        mode = data.get("recipient_mode")
        mode_value = mode.value if hasattr(mode, "value") else (mode or route.recipient_mode)
        if mode_value not in provider.supports_recipient_modes:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Channel '{new_channel_value}' does not support recipient_mode '{mode_value}' "
                    f"(supported: {sorted(provider.supports_recipient_modes)})"
                ),
            )

    # An explicit null detaches the template; only a real id needs checking.
    # Re-checked when the channel or trigger changes too, because either can
    # invalidate an attachment that was valid when it was made.
    effective_template_id = data.get("template_id", route.template_id)
    if effective_template_id and {"template_id", "channel", "trigger"} & data.keys():
        new_trigger = data.get("trigger")
        await assert_template_usable(
            effective_template_id,
            channel=new_channel_value,
            trigger=new_trigger.value if hasattr(new_trigger, "value") else (new_trigger or route.trigger),
            customer_code=None,
            session=session,
        )

    for field, value in data.items():
        if hasattr(value, "value"):
            value = value.value
        if field == "config":
            value = json.dumps(value or {})
        if field == "destination" and value is None:
            value = ""
        setattr(route, field, value)
    route.updated_at = datetime.utcnow()

    await session.commit()
    await session.refresh(route)
    return route


async def delete_internal_route(route_id: int, session: AsyncSession) -> None:
    route = await get_internal_route(route_id, session)
    await session.delete(route)
    await session.commit()


async def create_route(
    customer_code: str,
    payload: NotificationRouteCreate,
    created_by: Optional[str],
    session: AsyncSession,
) -> CustomerNotificationRoute:
    # Shuffle-channel sanity check: the integration must exist AND
    # belong to the same customer. Pydantic validators caught the "is
    # the field present" question; this catches the cross-tenant version.
    if payload.channel == NotificationChannel.SHUFFLE:
        await _ensure_integration_belongs_to_customer(payload.shuffle_integration_id, customer_code, session)

    resolved_code = _enforce_scope_invariant(payload.scope.value, customer_code)
    _refuse_internal_only_trigger(payload.scope.value, payload.trigger)

    if payload.template_id:
        await assert_template_usable(
            payload.template_id,
            channel=payload.channel.value,
            trigger=payload.trigger.value,
            customer_code=resolved_code,
            session=session,
        )

    route = CustomerNotificationRoute(
        customer_code=resolved_code,
        scope=payload.scope.value,
        recipient_mode=payload.recipient_mode.value,
        notify_on_self_assign=payload.notify_on_self_assign,
        name=payload.name,
        trigger=payload.trigger.value,
        channel=payload.channel.value,
        # `destination` is non-null in the DB; webhook routes may omit it,
        # so coalesce to empty string rather than NULL.
        destination=payload.destination or "",
        min_severity=payload.min_severity.value,
        format_template=payload.format_template,
        template_id=payload.template_id,
        enabled=payload.enabled,
        created_by=created_by,
        shuffle_integration_id=payload.shuffle_integration_id,
        config=json.dumps(payload.config or {}),
    )
    session.add(route)
    await session.commit()
    await session.refresh(route)
    return route


async def update_route(
    route_id: int,
    customer_code: str,
    payload: NotificationRouteUpdate,
    session: AsyncSession,
) -> CustomerNotificationRoute:
    route = await get_route(route_id, customer_code, session)

    # Pydantic v1 vs v2 parity — exclude_unset returns only the fields
    # the client actually sent so a PATCH that omits `enabled` doesn't
    # accidentally re-flag it.
    data = payload.model_dump(exclude_unset=True)

    # If the PATCH switches the channel to Shuffle (or re-points an
    # existing Shuffle route at a different integration), the new
    # integration must belong to the same customer.
    new_integration_id = data.get("shuffle_integration_id", route.shuffle_integration_id)
    new_channel = data.get("channel")
    if hasattr(new_channel, "value"):
        new_channel_value = new_channel.value
    else:
        new_channel_value = new_channel or route.channel
    if new_channel_value == NotificationChannel.SHUFFLE.value and new_integration_id:
        await _ensure_integration_belongs_to_customer(new_integration_id, customer_code, session)

    # `config` is validated against the channel the route will HAVE after this
    # PATCH — which may be the row's current channel when the PATCH doesn't
    # change it. NotificationRouteUpdate can't do this itself: it has no view of
    # the stored row.
    if "config" in data or "channel" in data or "recipient_mode" in data:
        provider = get_channel(new_channel_value)
        if provider is None:
            raise HTTPException(status_code=400, detail=f"Unsupported channel: {new_channel_value}")
        raw_config = data.get("config")
        if raw_config is None and "config" not in data:
            # Channel changed but config didn't — re-validate what's stored, so
            # switching to a channel the existing config can't satisfy is caught
            # here rather than at dispatch time.
            raw_config = json.loads(route.config) if route.config else {}
        try:
            data["config"] = provider.config_schema.model_validate(raw_config or {}).model_dump()
        except PydanticValidationError as e:
            raise HTTPException(status_code=400, detail=f"Invalid config for channel '{new_channel_value}': {e}") from e

        mode = data.get("recipient_mode")
        mode_value = mode.value if hasattr(mode, "value") else (mode or route.recipient_mode)
        if mode_value not in provider.supports_recipient_modes:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Channel '{new_channel_value}' does not support recipient_mode '{mode_value}' "
                    f"(supported: {sorted(provider.supports_recipient_modes)})"
                ),
            )

    # Scope and customer_code have to move together.
    new_scope = data.get("scope")
    new_scope_value = new_scope.value if hasattr(new_scope, "value") else (new_scope or route.scope)
    if "scope" in data:
        data["customer_code"] = _enforce_scope_invariant(
            new_scope_value,
            None if new_scope_value == NotificationScope.INTERNAL.value else (route.customer_code or customer_code),
        )
    _refuse_internal_only_trigger(new_scope_value, data.get("trigger") or route.trigger)

    # Same rule as the internal path: an explicit null detaches, a real id is
    # re-checked whenever the channel or trigger moves under it.
    effective_template_id = data.get("template_id", route.template_id)
    if effective_template_id and {"template_id", "channel", "trigger"} & data.keys():
        new_trigger = data.get("trigger")
        await assert_template_usable(
            effective_template_id,
            channel=new_channel_value,
            trigger=new_trigger.value if hasattr(new_trigger, "value") else (new_trigger or route.trigger),
            customer_code=data.get("customer_code", route.customer_code),
            session=session,
        )

    for field, value in data.items():
        # Enums: write the underlying string into the DB column.
        if hasattr(value, "value"):
            value = value.value
        # config is a dict in the schema but a JSON-string column in the DB.
        if field == "config":
            value = json.dumps(value or {})
        # destination is NOT NULL in the DB; a webhook PATCH legitimately
        # sends it as null (webhooks don't use it) — coalesce to "".
        if field == "destination" and value is None:
            value = ""
        setattr(route, field, value)

    route.updated_at = datetime.utcnow()

    await session.commit()
    await session.refresh(route)
    return route


async def delete_route(route_id: int, customer_code: str, session: AsyncSession) -> None:
    route = await get_route(route_id, customer_code, session)
    await session.delete(route)
    await session.commit()


# ---------------------------------------------------------------------------
# Shuffle integrations (Phase 2)
# ---------------------------------------------------------------------------


async def _ensure_integration_belongs_to_customer(
    integration_id: int,
    customer_code: str,
    session: AsyncSession,
) -> CustomerShuffleIntegration:
    """Tenant-boundary check for Shuffle integration references.

    Used at route create/update time. Without this, a malicious or
    typo'd `shuffle_integration_id` could silently route customer A's
    notifications through customer B's Shuffle org. Failing closed with
    a 400 is the right answer — the route never persists.
    """
    result = await session.execute(
        select(CustomerShuffleIntegration).where(
            CustomerShuffleIntegration.id == integration_id,
            CustomerShuffleIntegration.customer_code == customer_code,
        ),
    )
    integration = result.scalars().first()
    if not integration:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Shuffle integration {integration_id} not found for "
                f"customer {customer_code}. Cross-tenant references are "
                f"refused — create the integration on the target customer first."
            ),
        )
    return integration


async def list_shuffle_integrations(customer_code: str, session: AsyncSession) -> List[CustomerShuffleIntegration]:
    result = await session.execute(
        select(CustomerShuffleIntegration)
        .where(CustomerShuffleIntegration.customer_code == customer_code)
        .order_by(desc(CustomerShuffleIntegration.created_at)),
    )
    return result.scalars().all()


async def get_shuffle_integration(integration_id: int, customer_code: str, session: AsyncSession) -> CustomerShuffleIntegration:
    return await _ensure_integration_belongs_to_customer(integration_id, customer_code, session)


async def create_shuffle_integration(
    customer_code: str,
    payload: ShuffleIntegrationCreate,
    created_by: Optional[str],
    session: AsyncSession,
) -> CustomerShuffleIntegration:
    integration = CustomerShuffleIntegration(
        customer_code=customer_code,
        display_name=payload.display_name,
        shuffle_org_id=payload.shuffle_org_id,
        enabled=payload.enabled,
        created_by=created_by,
    )
    session.add(integration)
    await session.commit()
    await session.refresh(integration)
    return integration


async def update_shuffle_integration(
    integration_id: int,
    customer_code: str,
    payload: ShuffleIntegrationUpdate,
    session: AsyncSession,
) -> CustomerShuffleIntegration:
    integration = await _ensure_integration_belongs_to_customer(integration_id, customer_code, session)
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(integration, field, value)
    integration.updated_at = datetime.utcnow()
    await session.commit()
    await session.refresh(integration)
    return integration


async def delete_shuffle_integration(integration_id: int, customer_code: str, session: AsyncSession) -> None:
    integration = await _ensure_integration_belongs_to_customer(integration_id, customer_code, session)
    # Refuse if any routes still reference this integration — better to
    # surface the dependency than silently leave routes pointing at a
    # missing FK that the dispatch loop will then have to skip.
    result = await session.execute(
        select(CustomerNotificationRoute).where(CustomerNotificationRoute.shuffle_integration_id == integration_id),
    )
    referencing = result.scalars().all()
    if referencing:
        names = ", ".join(r.name for r in referencing[:5])
        raise HTTPException(
            status_code=409,
            detail=(
                f"Integration is referenced by {len(referencing)} route(s) "
                f"({names}{'…' if len(referencing) > 5 else ''}). Delete "
                f"or re-point those routes first."
            ),
        )
    await session.delete(integration)
    await session.commit()


async def list_apps_for_integration(
    integration_id: int,
    customer_code: str,
    session: AsyncSession,
) -> List[ShuffleApp]:
    """Fetch the Shuffle app catalog scoped to this customer's org.

    Used by the route form's app picker. Roundtrip is short (Shuffle
    returns the catalog quickly) and the result is small, so we don't
    cache — fresh data on every form open is fine for v1.
    """
    integration = await _ensure_integration_belongs_to_customer(integration_id, customer_code, session)
    base_url, api_key = await get_shuffle_connector(session)
    ok, apps_raw, error = await shuffle_apps_client(
        base_url=base_url,
        api_key=api_key,
        org_id=integration.shuffle_org_id,
    )
    if not ok:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to fetch apps from Shuffle: {error}",
        )
    # Forward only the fields the UI needs; ignore extra metadata that
    # Shuffle returns (versioning, ownership info, internal ids).
    apps: List[ShuffleApp] = []
    for raw in apps_raw:
        if not isinstance(raw, dict):
            continue
        if not raw.get("id") or not raw.get("name"):
            continue
        apps.append(
            ShuffleApp(
                id=str(raw.get("id")),
                name=str(raw.get("name")),
                description=raw.get("description"),
                large_image=raw.get("large_image"),
            ),
        )
    return apps


async def verify_integration(integration_id: int, customer_code: str, session: AsyncSession) -> dict:
    integration = await _ensure_integration_belongs_to_customer(integration_id, customer_code, session)
    base_url, api_key = await get_shuffle_connector(session)
    ok, app_count, error = await verify_shuffle_org_client(
        base_url=base_url,
        api_key=api_key,
        org_id=integration.shuffle_org_id,
    )
    return {
        "success": ok,
        "message": "Shuffle integration reachable" if ok else "Shuffle integration check failed",
        "org_id": integration.shuffle_org_id,
        "app_count": app_count,
        "error": error,
    }


async def list_orgs(session: AsyncSession) -> List[ShuffleOrg]:
    """List every Shuffle org the deployment's admin Bearer can see.

    Used by the integration form's org-picker dropdown so admins pick
    a real org instead of pasting a UUID. Not customer-scoped — the
    caller's auth gate (admin/analyst scope) is the only access check;
    each org is then attached to a specific customer via the
    integration row at create time.
    """
    base_url, api_key = await get_shuffle_connector(session)
    ok, orgs_raw, error = await shuffle_orgs_client(base_url=base_url, api_key=api_key)
    if not ok:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to fetch orgs from Shuffle: {error}",
        )
    # Forward only the fields the UI needs. Shuffle's full org payload
    # carries internal billing/users/region state we don't want leaking
    # through.
    orgs: List[ShuffleOrg] = []
    for raw in orgs_raw:
        if not isinstance(raw, dict):
            continue
        if not raw.get("id") or not raw.get("name"):
            continue
        # `creator_org` is set on sub-orgs to the parent's UUID and
        # empty/None on top-level orgs. We forward it as-is so the UI
        # can render a "(sub-org)" hint without re-querying.
        creator_org = raw.get("creator_org")
        if creator_org in ("", "PARENT_ORG_ID"):  # ignore placeholder fixtures
            creator_org = None
        orgs.append(
            ShuffleOrg(
                id=str(raw.get("id")),
                name=str(raw.get("name")),
                description=raw.get("description") or None,
                role=raw.get("role") or None,
                creator_org=creator_org,
            ),
        )
    return orgs


# ---------------------------------------------------------------------------
# Dispatch log (read-only)
# ---------------------------------------------------------------------------


async def list_dispatch_log(
    customer_code: str,
    session: AsyncSession,
    limit: int = 100,
) -> List[NotificationDispatchLog]:
    """Recent dispatch history for a customer. Defaults to 100 rows
    so the audit-log tab in the UI loads quickly even for noisy
    customers."""
    result = await session.execute(
        select(NotificationDispatchLog)
        .where(NotificationDispatchLog.customer_code == customer_code)
        .order_by(desc(NotificationDispatchLog.dispatched_at))
        .limit(limit),
    )
    return result.scalars().all()


# ---------------------------------------------------------------------------
# Dispatch — the core loop Talon invokes
# ---------------------------------------------------------------------------


def _severity_meets(report_severity: str, route_min: str) -> bool:
    """Inclusive severity comparison.

    A route with `min_severity="High"` fires when the report is High or
    Critical. SEVERITY_ORDER is sorted ascending — a higher index = more
    severe.
    """
    try:
        return SEVERITY_ORDER.index(report_severity) >= SEVERITY_ORDER.index(route_min)
    except ValueError:
        # Unknown severity string — fail closed. Better to drop a
        # notification than fire it on bad input.
        logger.warning(
            f"Unknown severity in routing comparison " f"(report={report_severity!r}, route_min={route_min!r}); " f"skipping route.",
        )
        return False


def _trigger_applies(report_trigger: str, route_trigger: str) -> bool:
    """Decide whether a route's trigger matches the dispatch event type.

    Triggers represent the kind of event that caused the dispatch
    (currently only `investigation_complete`, with more event types
    arriving as we add hooks for analyst review / IOC enrichment /
    scheduled sweeps). Severity filtering lives in `min_severity`,
    not here — this function is purely an event-type equality check.

    Routes with stale `severity_critical_or_high` values from earlier
    schemas are treated as `investigation_complete` so they keep
    firing instead of being silently filtered out.
    """
    if route_trigger == "severity_critical_or_high":
        # Backward compat: legacy enum value, treat as the catch-all
        # event type so existing routes don't go dark on upgrade.
        return report_trigger == NotificationTrigger.INVESTIGATION_COMPLETE.value
    return route_trigger == report_trigger


#: `ai_report` as a name of its own, not the start of `ai_report_v1`.
_MENTIONS_AI_REPORT = re.compile(r"ai_report(?!_v1)")


async def _ai_reports_permitted(trigger: str, customer_code: str, session: AsyncSession) -> bool:
    """Whether AI-written findings may be delivered to this customer.

    `customer_portal_ai_report_settings` is the operator's opt-in switch for
    publishing AI analyst output to an end customer. It is enforced on the
    portal's read paths (`app/customer_portal/services/ai_reports.py`), but a
    notification route is a *second* way the same content reaches the same
    customer — so the same switch has to gate it, or the notification channel
    becomes a way around the opt-out. See issue #1001.

    We call the portal service's own predicate rather than re-querying the
    table, so the two enforcement points cannot drift apart. (This is the
    auth-scope sidestep pattern from CLAUDE.md: scope checks live on the route
    handler, so calling the service function directly is both safe and the
    documented approach.)

    Returns True for non-AI triggers — the switch governs AI-written content,
    not alert-creation or assignment notifications.
    """
    if trigger not in AI_SOURCED_TRIGGERS:
        return True
    return await is_ai_reports_enabled(customer_code, session)


def _ai_report_section(event: NotificationEvent) -> str:
    """The AI report appended to a default body, or "" when there is none.

    Exists so that ticking "Include the AI investigation report" on a route with
    **no template at all** still delivers the report. Without this, the checkbox
    would only work for routes an operator had already customised — which is
    exactly the case where they least need help.

    Emits the report markdown verbatim. On email that is turned into real HTML
    downstream (the message is flagged `markdown` when this section is present);
    on chat channels markdown is already the native format.
    """
    report = (event.context or {}).get("ai_report")
    if not report:
        return ""

    body = report.get("markdown") or report.get("summary") or ""
    if not body.strip():
        return ""

    heading = "*AI investigation*"
    severity = report.get("severity")
    if severity:
        heading = f"*AI investigation* — assessed severity: *{severity}*"
    return "\n".join(["", "---", "", heading, "", body.strip()])


def _format_default_body(event: NotificationEvent) -> str:
    """The channel default body, plus the AI report when one was requested.

    Split from `_format_default_body_core` so every per-trigger branch gains the
    report section without repeating the append at three return sites.
    """
    return _format_default_body_core(event) + _ai_report_section(event)


def _sla_timing(late: bool, ctx: Dict[str, Any]) -> str:
    """ "15 min overdue" / "30 min left", or nothing when the context does not say."""
    if late:
        return f"{ctx['overdue_minutes']} min overdue" if ctx.get("overdue_minutes") is not None else ""
    return f"{ctx['remaining_minutes']} min left" if ctx.get("remaining_minutes") is not None else ""


def _format_default_body_core(event: NotificationEvent) -> str:
    """Default message body when a route sets no `format_template`.

    Markdown-ish: readable as-is in Slack, Teams and a plaintext email. Per-
    trigger wording, because "AI investigation complete" is wrong for an
    assignment and "assigned to" is wrong for an alert landing.

    The investigation_complete branch reproduces the pre-#1006 text exactly —
    it is what existing customers already receive.
    """
    trig = event.trigger.value
    ctx = event.context or {}

    if trig in SLA_TRIGGERS:
        what = "Case" if event.entity_type == EntityType.CASE else "Alert"
        late = trig == NotificationTrigger.SLA_BREACHED.value
        heading = "SLA breached" if late else "SLA at risk"
        when = _sla_timing(late, ctx)
        label = ctx.get("title") or event.subject
        parts = [
            f"*{heading}* — {ctx.get('clock', 'resolve')} target, severity *{event.severity.value}*" + (f" ({when})" if when else ""),
            "",
            f"{what}: #{event.entity_id}" + (f" — {label}" if label else ""),
        ]
        if event.customer_code:
            parts.append(f"Customer: `{event.customer_code}`")
        parts.append(f"Assigned to: {event.assignee_username or 'nobody'}")
        if ctx.get("due_at"):
            parts.append(f"Due: {ctx['due_at']} UTC")
        if event.link_url:
            parts.extend(["", f"Open in CoPilot: {event.link_url}"])
        return "\n".join(parts)

    if trig == NotificationTrigger.CUSTOMER_QUESTION.value:
        what = "Case" if event.entity_type == EntityType.CASE else "Alert"
        label = ctx.get("title")
        parts = [
            f"*Customer question* — urgency *{ctx.get('urgency', 'normal')}*",
            "",
            f"{what}: #{event.entity_id}" + (f" — {label}" if label else ""),
        ]
        if event.customer_code:
            parts.append(f"Customer: `{event.customer_code}`")
        parts.append(f"Asked by: {ctx.get('asked_by') or event.actor_username or 'a portal user'}")
        if ctx.get("question"):
            parts.extend(["", f"> {ctx['question']}"])
        if event.link_url:
            parts.extend(["", f"Open in CoPilot: {event.link_url}"])
        return "\n".join(parts)
    if trig == NotificationTrigger.TALON_OPS_FINDING.value:
        return _ops_finding_body(event)
    if trig in AUTOMATION_TRIGGERS:
        return _automation_body(event)
    if trig in CARD_TRIGGERS:
        return _card_body(event)
    if trig == NotificationTrigger.WAZUH_RULE_PACK_RELEASED.value:
        return _wazuh_rules_body(event)
    if trig in ATTACK_SURFACE_TRIGGERS:
        return _attack_surface_body(event)

    if trig in INTERNAL_TRIGGERS:
        what = {
            "alert_assigned": "Alert",
            "case_assigned": "Case",
            "case_task_assigned": "Task",
        }.get(trig, "Item")
        label = ctx.get("title") or event.subject
        parts = [
            f"*{what} assigned* — {event.assignee_username or 'unassigned'}",
            "",
            f"{what}: #{event.entity_id}" + (f" — {label}" if label else ""),
        ]
        if event.customer_code:
            parts.append(f"Customer: `{event.customer_code}`")
        if event.actor_username:
            parts.append(f"Assigned by: {event.actor_username}")
        if event.summary:
            parts.extend(["", event.summary.strip()])
        if event.link_url:
            parts.extend(["", f"Open in CoPilot: {event.link_url}"])
        return "\n".join(parts)

    if trig == NotificationTrigger.ALERT_CREATED.value:
        parts = [
            f"*New alert* — severity: *{event.severity.value}*",
            "",
            f"Customer: `{event.customer_code}`",
            f"Alert: #{event.entity_id}" + (f" — {event.subject}" if event.subject else ""),
        ]
        if ctx.get("asset_name"):
            parts.append(f"Asset: {ctx['asset_name']}")
        if ctx.get("rule_level") is not None:
            parts.append(f"Rule level: {ctx['rule_level']}")
        if event.summary:
            parts.extend(["", event.summary.strip()])
        if event.link_url:
            parts.extend(["", f"Open in CoPilot: {event.link_url}"])
        return "\n".join(parts)

    if trig == NotificationTrigger.AI_REPORT_REVIEWED.value:
        # Its own wording rather than falling through to the investigation
        # branch, which would announce "AI investigation complete" for the
        # second time about the same alert and bury what actually changed —
        # that a human has now checked it.
        parts = [
            f"*AI report reviewed* — severity: *{event.severity.value}*",
            "",
            f"Customer: `{event.customer_code}`",
            f"Alert: #{event.entity_id}" + (f" — {ctx.get('alert_name')}" if ctx.get("alert_name") else ""),
        ]
        if ctx.get("reviewer"):
            parts.append(f"Reviewed by: {ctx['reviewer']}")
        if ctx.get("verdict"):
            parts.append(f"Verdict: {ctx['verdict']}")
        if event.summary:
            parts.extend(["", event.summary.strip()])
        if event.link_url:
            parts.extend(["", f"Open in CoPilot: {event.link_url}"])
        return "\n".join(parts)

    # investigation_complete — unchanged wording, existing customers see this.
    alert_name = ctx.get("alert_name")
    parts = [
        f"*AI investigation complete* — severity: *{event.severity.value}*",
        "",
        f"Customer: `{event.customer_code}`",
        f"Alert: #{event.entity_id}" + (f" — {alert_name}" if alert_name else ""),
        "",
        event.summary.strip(),
    ]
    if event.link_url:
        parts.extend(["", f"Full report: {event.link_url}"])
    return "\n".join(parts)


def _ops_finding_body(event: NotificationEvent) -> str:
    """The default body of a Talon ops finding: code's fields only. The model's `why` and
    `recommendation` are left out (they are untrusted text, and Teams and chat channels render a
    default body as Markdown); they are in `context.ops_finding` for a template or a receiver."""
    block = (event.context or {}).get("ops_finding") or {}
    parts = [
        f"*Talon ops finding* — severity: *{event.severity.value}*",
        "",
        f"Finding: #{event.entity_id}" + (f" — {block.get('title')}" if block.get("title") else ""),
        f"Job: {block.get('job') or 'unknown'}" + (f" ({block['kind']})" if block.get("kind") else ""),
        f"Customer: `{event.customer_code}`" if event.customer_code else "Scope: the platform",
    ]
    if block.get("status"):
        parts.append(f"Status: {block['status']}")
    if block.get("first_seen") or block.get("last_seen"):
        parts.append(f"First seen: {block.get('first_seen') or 'unknown'} · last seen: {block.get('last_seen') or 'unknown'}")
    if event.summary:
        parts.extend(["", event.summary.strip()])
    if event.link_url:
        parts.extend(["", f"Open in CoPilot: {event.link_url}"])
    return "\n".join(parts)


def _automation_body(event: NotificationEvent) -> str:
    """The default body of a Talon automation event (talon-analyst AP-2b, D104): CoPilot's own fields
    only. The customer and the model are code spans, so a Markdown channel never links them."""
    block = (event.context or {}).get("automation") or {}
    earned = event.trigger.value == NotificationTrigger.TALON_AUTOMATION_EARNED.value
    level, customer = block.get("level"), block.get("customer_code") or event.customer_code
    heading = f"*Talon automation* — level {level} has earned auto" if earned else f"*Talon automation* — level {level} demoted to propose"
    parts = [heading, "", f"Customer: `{customer}`"]
    if not earned and block.get("reason"):
        parts.append(f"Why: {block['reason']}")
    if block.get("decided") is not None:
        parts.append(
            f"Agreement: {block.get('agreed')} of {block.get('decided')} decisions (lower bound {block.get('lower_bound')}, "
            f"floor {block.get('floor')})",
        )
    if block.get("model"):
        parts.append(f"Investigation model: `{block['model']}`")
    parts.extend(["", "An admin can now turn auto on." if earned else "Only an admin can turn auto back on."])
    if event.link_url:
        parts.extend(["", f"Open in CoPilot: {event.link_url}"])
    return "\n".join(parts)


def _wazuh_rules_body(event: NotificationEvent) -> str:
    """The default body of a SOCFortress Wazuh rules release (#1447): the signed manifest's own pack titles."""
    block = (event.context or {}).get("wazuh_rules") or {}
    count = block.get("changed_pack_count") or 0
    parts = [
        f"*SOCFortress Wazuh rules* — release {block.get('sequence')} changed {count} pack{'' if count == 1 else 's'}",
        "",
        f"Since release {block.get('previous_sequence')}:",
    ]
    parts.extend(f"- {p.get('title')} (`{p.get('id')}`)" for p in block.get("changed_packs") or [])
    if count > len(block.get("changed_packs") or []):
        parts.append(f"- and {count - len(block.get('changed_packs') or [])} more")
    parts.extend(["", "Nothing changes on the Wazuh manager until an admin installs an update."])
    if event.link_url:
        parts.extend(["", f"Open in CoPilot: {event.link_url}"])
    return "\n".join(parts)


#: An exposure Nmap couldn't tell by what answers
_BY_NUMBER = "only the port's number says so"


def _attack_surface_body(event: NotificationEvent) -> str:
    """The default body of what an external scan found new (#1468): CoPilot's own words. The customer, the addresses
    and the names are code spans, so a Markdown channel never links them."""
    block = (event.context or {}).get("attack_surface") or {}
    services, exposures, count = block.get("services") or [], block.get("exposures") or [], block.get("count") or 0
    if event.trigger == NotificationTrigger.ATTACK_SURFACE_NEW_SERVICES:
        heading = f"*{'New service' if count == 1 else f'{count} new services'}* — nothing answered there when a scan last looked"
    elif count == 1:
        heading = f"*New exposure* — severity: *{event.severity.value}*"
    else:
        heading = f"*{count} new exposures* — highest severity: *{event.severity.value}*"
    parts = [
        heading,
        "",
        f"Customer: `{block.get('customer_code') or event.customer_code}`",
        f"Found by: {block.get('found_by') or 'a scan'}",
    ]
    if services:
        parts.append("")
        for asset, found in groupby(services, key=itemgetter("asset")):
            parts.append(f"- `{asset}`: " + ", ".join(_port_words(service, service["name"]) for service in found))
    for (severity, title, advice), found in groupby(exposures, key=itemgetter("severity", "title", "remediation")):
        parts.extend(["", f"*{severity}* — {title}"])
        parts.extend(f"- `{e['asset']}`: {_port_words(e, None if e['identified'] else _BY_NUMBER)}" for e in found)
        parts.extend(["", f"What to do: {advice}"])
    more = count - len(services or exposures)
    if more > 0:
        parts.extend(["", f"And {more} more."])
    if event.link_url:
        parts.extend(["", f"Open in CoPilot: {event.link_url}"])
    return "\n".join(parts)


def _port_words(entry: Dict[str, Any], note: Optional[str]) -> str:
    """ "443/tcp", "443/tcp (https)", "443/tcp (https, open again)"."""
    notes = [text for text in (note, "open again" if entry["returned"] else None) if text]
    return f"{entry['port']}/{entry['transport']}" + (f" ({', '.join(notes)})" if notes else "")


def _card_body(event: NotificationEvent) -> str:
    """The default body of a Talon card event (talon-analyst AP-5-6): CoPilot's mirror of the card
    only, never the model's reason. The customer, artifact, host and model are code spans, so a
    Markdown channel never links them."""
    block = (event.context or {}).get("talon_card") or {}
    expiring = event.trigger.value == NotificationTrigger.TALON_CARD_EXPIRING.value
    heading = "*Talon card expiring* — nobody has decided it yet" if expiring else "*Talon card waiting* — a collection to decide"
    parts = [heading, "", f"Customer: `{block.get('customer_code') or event.customer_code}`", f"Alert: #{event.entity_id}"]
    if block.get("level") is not None:
        parts.append(f"Automation level: {block['level']}")
    parts.append(f"Collection: `{block.get('artifact')}` on `{block.get('hostname')}`")
    if block.get("model"):
        parts.append(f"Investigation model: `{block['model']}`")
    if event.summary:
        parts.extend(["", event.summary.strip()])
    if event.link_url:
        parts.extend(["", f"Open the alert in CoPilot: {event.link_url}"])
    if block.get("approvals_url"):
        parts.append(f"Approvals: {block['approvals_url']}")
    return "\n".join(parts)


def _ops_event_for_route(event: NotificationEvent, *, markdown: bool) -> NotificationEvent:
    """The event a Talon ops finding renders with where its text is read as Markdown: a copy with
    every talon-analyst string escaped (`ops_finding_v1.markdown_safe_event`: the block, its JSON,
    the title, subject and summary), so no link, image or emphasis in them renders. Where to: a
    Markdown channel (Teams, any template format, inline or named, and its default body) and a
    `markdown` named template on any channel. An HTML template needs nothing (autoescape); a webhook
    body and a Resend text body get the text as written. Other triggers are untouched."""
    if not markdown:
        return event
    from app.notifications.services.ops_finding_v1 import markdown_safe_event

    return markdown_safe_event(event)


async def _render_body(
    route: CustomerNotificationRoute,
    event: NotificationEvent,
    session: AsyncSession,
    *,
    ctx: Optional[DispatchContext] = None,
) -> Tuple[RenderedMessage, Optional[str]]:
    """Render this route's message.

    Returns `(message, template_error)`. The error is non-None only when a custom
    template failed and the channel default was sent instead — it is appended to
    the dispatch-log row so a broken template is visible without reproducing it.

    **Precedence is inline → named → channel default.** The inline
    `format_template` still wins so a single route can deviate without forking
    the shared template, and so every route that worked before #1038 renders
    byte-for-byte the same message.

    Templates are real Jinja since #1037: conditionals, loops over an alert's
    IOCs, filters. The original token names remain top-level context with
    unchanged meaning, so templates written against the old string-substitution
    renderer keep working.

    One behaviour change worth knowing: an *unknown* token used to survive as a
    literal `{{foo}}` in the output. Under `StrictUndefined` it now raises, and
    the route falls back to the channel default with the reason logged. That is
    louder, and deliberately so — a message with a stray `{{foo}}` in it was
    already broken, just silently.
    """
    inline = route.format_template
    route_scope = getattr(route, "scope", None)
    # Teams renders a message's text as Markdown whatever the template's format (ops findings only).
    from app.notifications.services.ops_finding_v1 import MARKDOWN_CHANNELS

    markdown_channel = getattr(route, "channel", None) in MARKDOWN_CHANNELS
    plain_event = event
    if inline:
        event = _ops_event_for_route(event, markdown=markdown_channel)
        event = await _report_event_for_route(inline, route_scope, event, session, ctx=ctx)
        fallback = _format_default_body(event)
        render_event = await _with_ai_report_v1(inline, route_scope, event, session, ctx=ctx)
        extra = await _report_variable(inline, route_scope, event, session, ctx=ctx)
        body, error = render_body(inline, render_event, fallback, extra_context=extra)
        return (RenderedMessage(body=body, is_custom=error is None), error)

    template = await resolve_template_for_route(route, session)
    if template is None:
        # No template, but a manual send (or another route's template) may have put the
        # report on the event for the default body's report section.
        event = _ops_event_for_route(event, markdown=markdown_channel)
        event = await _report_event_for_route("", route_scope, event, session, ctx=ctx)
        fallback = _format_default_body(event)
        # A default body that carries a report is markdown, not plain text: the
        # report is markdown by nature, and flagging it lets the email channel
        # render its tables instead of shipping pipes. Without a report the
        # format stays `text`, so ordinary notifications are byte-for-byte
        # unchanged.
        fmt = "markdown" if (event.context or {}).get("ai_report") else "text"
        return (RenderedMessage(body=fallback, format=fmt), None)

    source = f"{template.body_template}{template.subject_template or ''}"
    # The subject is plain text on email: escaped only where the channel renders Markdown.
    subject_event = _ops_event_for_route(plain_event, markdown=markdown_channel)
    event = _ops_event_for_route(event, markdown=markdown_channel or template.format == "markdown")
    event = await _report_event_for_route(source, route_scope, event, session, ctx=ctx)
    fallback = _format_default_body(event)

    autoescape = template.format == "html"
    extra = await _branding_context(template, event, session, ctx=ctx)
    extra.update(await _report_variable(source, route_scope, event, session, ctx=ctx))
    render_event = await _with_ai_report_v1(source, route_scope, event, session, ctx=ctx)

    body, error = render_body(template.body_template, render_event, fallback, autoescape=autoescape, extra_context=extra)
    if error:
        # The named template failed, so the channel default went out instead —
        # which is plain text with no subject, whatever the template declared.
        return (RenderedMessage(body=body), error)

    # An ops finding's subject renders with its channel's form (plain on email), not the Markdown body's.
    subject_render_event = subject_event if (plain_event.context or {}).get("ops_finding") else render_event
    subject, subject_error = render_body(
        template.subject_template,
        subject_render_event,
        # A failed subject falls back to the provider composing its own, which
        # is what a route with no named template already does.
        "",
        autoescape=autoescape,
        extra_context=extra,
    )
    return (
        RenderedMessage(
            body=body,
            format=template.format,
            # Subjects are single-line by definition; collapsing whitespace stops
            # a template with a newline in it producing a header-shaped string.
            subject=" ".join(subject.split()) or None,
            is_custom=True,
        ),
        subject_error,
    )


async def _branding_context(
    template: NotificationTemplate,
    event: NotificationEvent,
    session: AsyncSession,
    *,
    ctx: Optional[DispatchContext] = None,
) -> Dict[str, Any]:
    """Resolve `branding` for a template that asks for it, and only then.

    The substring check is sound rather than a heuristic: Jinja resolves a name
    from the context by its literal spelling, so a template cannot reach
    `branding` without the word appearing in its source. Skipping the lookup
    otherwise keeps the common case — a plain-text chat template — at zero extra
    queries on the ingest hot path.

    Memoized on the dispatch context when there is one, so a batch of routes
    sharing a customer resolves branding once.
    """
    source = f"{template.body_template}{template.subject_template or ''}"
    if "branding" not in source:
        return {}

    customer_code = event.customer_code
    if ctx is None:
        return {"branding": await build_branding_context(customer_code, session)}
    branding = await ctx.memoize(
        f"branding:{customer_code}",
        lambda: build_branding_context(customer_code, session),
    )
    return {"branding": branding}


async def _ensure_ai_report_context(
    source: str,
    event: NotificationEvent,
    session: AsyncSession,
    *,
    ctx: Optional[DispatchContext] = None,
) -> None:
    """Put the alert's AI report on the event when a template asks for it.

    Follows `_branding_context`'s guard exactly, for the same reason: Jinja
    resolves names by their literal spelling, so a template that never writes
    `ai_report` cannot reach one, and skipping the lookup keeps a plain chat
    template at zero extra queries on the ingest hot path. Investigations are the
    minority of alerts and the report is the largest thing the engine can load —
    fetching it speculatively would be the wrong default.

    Injects onto `event.context` rather than passing `extra_context`, so the
    report is reachable identically from an inline template, a named template
    and `_format_default_body`. Manual send pre-populates the same key, which is
    why the presence check comes before the load.

    `None` is stored on a miss rather than left absent, so a second route in the
    same batch does not re-query. Templates guard with `{% if context.ai_report %}`
    and both a `None` and an absent key read as falsy.
    """
    # `ai_report_v1` is a different block with its own loader and gate (`_with_ai_report_v1`);
    # a template naming only that must not load this one too.
    if not _MENTIONS_AI_REPORT.search(source):
        return
    if "ai_report" in (event.context or {}):
        return
    # Cases and tasks have no investigation; only alerts do.
    if event.entity_type != EntityType.ALERT:
        return

    report_id = named_report_id(event.context)

    async def _load():
        return await safe_load_ai_report_context(
            event.entity_id,
            session,
            event.customer_code,
            report_id=report_id,
            entity_type=event.entity_type,
        )

    key = f"ai_report:{event.entity_type}:{event.entity_id}:{report_id}"
    report = await ctx.memoize(key, _load) if ctx is not None else await _load()
    event.context["ai_report"] = report


async def _report_event_for_route(
    source: str,
    route_scope: Optional[str],
    event: NotificationEvent,
    session: AsyncSession,
    *,
    ctx: Optional[DispatchContext] = None,
) -> NotificationEvent:
    """The event this route renders with, as far as `context.ai_report` goes.

    The customer's AI report setting governs the report on every customer route, on
    every trigger and on manual and test sends (`payload_v1.report_permitted_for_route`;
    `dispatch_event`'s own gate covers only the AI triggers). A route that may not have
    it renders a **copy** of the event with `context.ai_report` set to None, so neither a
    template nor the default body's report section can show it, while routes that may
    keep sharing the one loaded report. Internal routes are not gated.

    Lazy like the loader: a template that never names `ai_report`, on an event that
    doesn't already carry one, costs no query at all.
    """
    wants = bool(_MENTIONS_AI_REPORT.search(source))
    if not wants and "ai_report" not in (event.context or {}):
        return event
    if not await report_permitted_for_route(route_scope, event, session, ctx):
        return event.model_copy(update={"context": {**(event.context or {}), "ai_report": None}})
    await _ensure_ai_report_context(source, event, session, ctx=ctx)
    return event


async def _with_ai_report_v1(
    source: str,
    route_scope: Optional[str],
    event: NotificationEvent,
    session: AsyncSession,
    *,
    ctx: Optional[DispatchContext] = None,
) -> NotificationEvent:
    """The event to render with: `context.ai_report_v1` added when the template names it.

    The block a webhook receives with `include_full_report` (`services/payload_v1.py`), for
    templates that build their own JSON (`{{ context.ai_report_v1 | tojson }}`). Same lazy guard
    as `_ensure_ai_report_context`, but **a copy of the event, never the shared one**: the block
    depends on the route's scope (a customer route needs the AI report switch and never sees the
    job id), and every route of a dispatch renders the same event. Null when the route may not
    have it or there is none; `{% if context.ai_report_v1 %}` guards both.
    """
    if "ai_report_v1" not in source:
        return event
    block = await ai_report_v1_for_route(route_scope, event, session, ctx)
    return event.model_copy(
        update={"context": {**(event.context or {}), "ai_report_v1": block, "ai_report_v1_json": ai_report_v1_json(block)}},
    )


async def _report_variable(
    source: str,
    route_scope: Optional[str],
    event: NotificationEvent,
    session: AsyncSession,
    *,
    ctx: Optional[DispatchContext] = None,
) -> Dict[str, Any]:
    """`{{ report }}` for a template that names it: the flat report fields as a JSON string.

    The `{{report}}` token predates Jinja templates, where a bare `{{report}}` became an
    undefined variable and failed the template. It is a real variable now, with the value the
    webhook substitutes for the literal token: `json.dumps` of the flat fields, or `null` when
    there is no report or the route may not have it (`full_report_for_route`'s gate). Lazy like
    the other report loaders. The webhook still replaces a literal `{{report}}` left in a body
    (written as `{% raw %}`), through the same gate.
    """
    if not MENTIONS_REPORT_VAR.search(source or ""):
        return {}
    dispatch_ctx = ctx if ctx is not None else DispatchContext(session=session, event=event)
    fields = await full_report_for_route(route_scope, event, dispatch_ctx)
    return {"report": json.dumps(fields) if fields is not None else "null"}


async def _record_log(
    session: AsyncSession,
    *,
    event: NotificationEvent,
    route_id: int,
    status: str,
    error_message: Optional[str],
    latency_ms: Optional[int],
    payload_preview: Optional[str],
    provider_reference: Optional[str] = None,
    triggered_by: Optional[str] = None,
    trigger_source: str = "automatic",
) -> bool:
    """Record a dispatch outcome. Returns False ONLY when the dispatch
    has already been recorded as `sent` — i.e. a true idempotency hit
    against a successful prior dispatch. Returns True in all other
    cases, including overwriting a previous failed/skipped attempt
    with the new result so retries land cleanly.

    Idempotency model:
      - One row per (route_id, dedupe_key) pair (enforced by a unique
        index). The key comes off the event, so each trigger owns its
        own semantics — reassigning A → B → A re-notifies A, while a
        no-op write does not, and manual sends (#1010) stay repeatable
        by generating a per-invocation key.
      - If the existing row's status is `sent`, refuse the new write
        (caller treats as "already done, skip")
      - If the existing row's status is `failed`/`skipped`, overwrite
        with the new outcome — a previous failure must not block a
        retry
      - If no row exists yet, insert a fresh one
    """
    # Pre-flight: check whether a row already exists for this
    # (route, dedupe_key) pair. Doing the check up front lets us
    # update-in-place when needed — avoids the rollback path whose
    # `session.rollback()` expires every loaded object in the session
    # (route, integrations, etc.) and breaks subsequent attribute
    # access in async context.
    result = await session.execute(
        select(NotificationDispatchLog).where(
            NotificationDispatchLog.route_id == route_id,
            NotificationDispatchLog.dedupe_key == event.dedupe_key,
        ),
    )
    existing = result.scalars().first()

    if existing is not None and existing.status == "sent":
        # True idempotency hit — don't overwrite a successful dispatch.
        return False

    if existing is not None:
        # Previous failed/skipped attempt — overwrite it so the log
        # reflects the latest outcome and the retry path is clean.
        existing.status = status
        existing.error_message = error_message
        existing.latency_ms = latency_ms
        existing.payload_preview = payload_preview[:500] if payload_preview else None
        existing.provider_reference = provider_reference
        existing.dispatched_at = datetime.utcnow()
        await session.commit()
        return True

    # No prior record — insert fresh.
    log = NotificationDispatchLog(
        # NOT NULL on the table, and an internal-scope event (an assignment, an SLA
        # notice) may belong to no customer: it is logged under "". A NULL here made
        # the insert fail after the provider had already delivered, and the rollback
        # broke every later route of the batch.
        customer_code=event.customer_code or "",
        # Populated only for alert-shaped events; a case-task assignment
        # leaves it NULL and carries its identity in entity_type/entity_id.
        alert_id=event.entity_id if event.entity_type == EntityType.ALERT else None,
        entity_type=event.entity_type,
        entity_id=event.entity_id,
        dedupe_key=event.dedupe_key,
        route_id=route_id,
        trigger=event.trigger.value,
        status=status,
        error_message=error_message,
        latency_ms=latency_ms,
        payload_preview=payload_preview[:500] if payload_preview else None,
        provider_reference=provider_reference,
        triggered_by=triggered_by or event.actor_username,
        trigger_source=trigger_source,
    )
    session.add(log)
    try:
        await session.commit()
        return True
    except IntegrityError:
        # Race: another concurrent dispatch slipped in between our
        # SELECT and INSERT. Roll back, treat as idempotency hit. The
        # caller's outcome will be `skipped` and the route's attrs
        # will be expired — but the caller has already cached them
        # into locals so this is safe.
        await session.rollback()
        return False


def _sample_event_for(route: CustomerNotificationRoute) -> NotificationEvent:
    """A realistic-looking event for a test send.

    Deliberately built from the route's own trigger so the operator sees the
    body they'll actually get, not a generic "hello". The dedupe key carries a
    uuid so repeated tests always send — a test that silently no-ops the second
    time would be worse than useless.
    """
    trigger = (
        NotificationTrigger(route.trigger)
        if route.trigger in {t.value for t in NotificationTrigger}
        else NotificationTrigger.INVESTIGATION_COMPLETE
    )

    is_ops = trigger == NotificationTrigger.TALON_OPS_FINDING
    is_automation = trigger.value in AUTOMATION_TRIGGERS
    is_card = trigger.value in CARD_TRIGGERS
    is_release = trigger == NotificationTrigger.WAZUH_RULE_PACK_RELEASED
    is_external_scan = trigger.value in ATTACK_SURFACE_TRIGGERS
    is_assignment = trigger.value in INTERNAL_TRIGGERS and not (is_ops or is_automation or is_card or is_release or is_external_scan)
    entity_type = EntityType.ALERT
    # The same context the template editor previews with: a template that previews
    # cleanly must test-send cleanly too.
    sla_context = SLA_SAMPLE_CONTEXT.get(trigger.value, {})
    if is_ops:
        entity_type = EntityType.OPS_FINDING
        sla_context = ops_sample_context()
    elif is_automation:
        entity_type = EntityType.AUTOMATION_POLICY
        sla_context = automation_sample_context(trigger.value)
    elif is_card:
        entity_type = EntityType.TALON_CARD
        sla_context = card_sample_context(trigger.value)
    elif is_release:
        entity_type = EntityType.WAZUH_RULES_RELEASE
        sla_context = dict(wazuh_rules_sample_event().context)
    elif is_external_scan:
        entity_type = EntityType.ATTACK_SURFACE_SCAN
        sla_context = dict(attack_surface_sample_event(trigger).context)
    elif trigger == NotificationTrigger.CASE_ASSIGNED:
        entity_type = EntityType.CASE
    elif trigger == NotificationTrigger.CASE_TASK_ASSIGNED:
        entity_type = EntityType.CASE_TASK

    return NotificationEvent(
        customer_code=route.customer_code,
        trigger=trigger,
        severity=NotificationSeverity.HIGH,
        subject="Test notification from CoPilot",
        summary=(
            "This is a test notification triggered from the CoPilot route form. "
            "If you are reading it, this route is configured correctly."
        ),
        entity_type=entity_type,
        entity_id=0,
        dedupe_key=f"test:{route.id}:{uuid4()}",
        link_url=None,
        assignee_username=route.created_by if is_assignment else None,
        actor_username=route.created_by,
        context={"alert_name": "Test notification from CoPilot", "title": "Test notification from CoPilot", **sla_context},
    )


async def deliver_one(
    route: CustomerNotificationRoute,
    event: NotificationEvent,
    session: AsyncSession,
    *,
    trigger_source: str = "manual",
) -> SendResult:
    """Send one event through one route's provider, and log the outcome.

    The shared core of every "deliver this specific thing now" path — the test
    button and manual send (#1010) — as distinct from `dispatch_event`, which
    matches an event against many routes. Both need identical behaviour on
    rendering, failure containment and logging, so they share it rather than
    drifting.

    Never raises: a provider that blows up becomes a `failed` result, because
    both callers report an outcome rather than an exception.

    The outcome IS logged. These sends consume provider quota exactly like an
    automatic one — omitting them would make the Resend monthly counter
    under-report and hide hand-sent traffic from the audit trail.
    """
    provider = get_channel(route.channel)
    if provider is None:
        return SendResult.failed(f"Unsupported channel: {route.channel}")

    ctx = DispatchContext(session=session, event=event)
    message, template_error = await _render_body(route, event, session, ctx=ctx)

    try:
        result = await provider.send(route=route, event=event, message=message, ctx=ctx)
    except Exception as e:  # noqa: BLE001 — report, never 500 the caller
        logger.exception(f"Dispatch raised for route {route.id}: {e!r}")
        result = SendResult.failed(f"Dispatcher exception: {type(e).__name__}: {e}")

    await _record_log(
        session,
        event=event,
        route_id=route.id,
        status=result.status,
        error_message=(
            f"{result.error_message}; {template_error}"
            if result.error_message and template_error
            else (result.error_message or template_error)
        ),
        latency_ms=result.latency_ms,
        payload_preview=message.body[:500],
        provider_reference=result.provider_reference,
        trigger_source=trigger_source,
    )
    return result


async def send_test_notification(route: CustomerNotificationRoute, session: AsyncSession) -> DispatchOutcome:
    """Deliver one test message through the route's real provider.

    Uses the normal send path rather than a bespoke per-provider probe, because
    a probe tests the wrong thing: the Resend key in use here is send-only
    restricted, so an account-state check 401s while sending works fine. What an
    operator wants to know is "will a real notification arrive", and only a real
    send answers that.
    """
    result = await deliver_one(route, _sample_event_for(route), session, trigger_source="test")
    return DispatchOutcome(
        route_id=route.id,
        route_name=route.name,
        channel=route.channel,
        status=DispatchStatus(result.status),
        error_message=result.error_message,
        latency_ms=result.latency_ms,
        provider_reference=result.provider_reference,
    )


async def routes_for_event(event: NotificationEvent, session: AsyncSession) -> List[CustomerNotificationRoute]:
    """Candidate routes for an event, before trigger/severity filtering.

    Scope decides the pool, and the split is the point of the whole dimension:
    an assignment is about *who is working on something*, so it resolves against
    internal routes and never reaches the customer whose alert it was. Anything
    else is about the customer's security posture and resolves against theirs.

    **Dual-scope triggers resolve against both pools** (#1053). Analyst sign-off
    is the first event that is legitimately internal *and* customer-facing: the
    SOC wants to know a report was reviewed, and the customer's route is exactly
    the one an operator wants held back until a human has checked it.

    The tenant filter applies only to the customer half. Internal routes belong
    to no tenant, so filtering them by `customer_code` would return nothing —
    which is the bug this shape exists to avoid.
    """
    trigger = event.trigger.value
    internal_clause = CustomerNotificationRoute.scope == NotificationScope.INTERNAL.value
    customer_clause = and_(
        CustomerNotificationRoute.scope == NotificationScope.CUSTOMER.value,
        CustomerNotificationRoute.customer_code == event.customer_code,
    )

    if trigger in INTERNAL_TRIGGERS:
        where = internal_clause
    elif trigger in DUAL_SCOPE_TRIGGERS:
        where = or_(internal_clause, customer_clause)
    else:
        where = customer_clause

    result = await session.execute(
        select(CustomerNotificationRoute).where(where).order_by(desc(CustomerNotificationRoute.created_at)),
    )
    return result.scalars().all()


def _self_assignment_suppressed(route: CustomerNotificationRoute, event: NotificationEvent) -> bool:
    """Whether to drop a self-assignment for this route.

    An analyst picking up their own alert doesn't need a notification about it.
    Opt-in per route because some teams do want the audit trail.
    """
    if event.trigger.value not in INTERNAL_TRIGGERS:
        return False
    if not event.actor_username or not event.assignee_username:
        return False
    if event.actor_username != event.assignee_username:
        return False
    return not bool(getattr(route, "notify_on_self_assign", False))


async def dispatch(req: DispatchRequest, session: AsyncSession) -> DispatchResponse:
    """Talon's entry point. Adapts the wire format and delegates.

    Kept as a thin shim because `DispatchRequest` is an external contract; every
    CoPilot-originated trigger builds a `NotificationEvent` directly and calls
    `dispatch_event`.
    """
    return await dispatch_event(event_from_dispatch_request(req), session)


async def dispatch_event(
    event: NotificationEvent,
    session: AsyncSession,
    *,
    skip_route_ids: Optional[Collection[int]] = None,
    on_route_settled: Optional[Callable[[DispatchOutcome], Awaitable[None]]] = None,
    delivery_id: Optional[str] = None,
    route_budget_seconds: Optional[float] = None,
    budget_cap_seconds: Optional[float] = None,
) -> DispatchResponse:
    """Walk the matching routes, fire each, log every outcome.

    The log row is written *after* the provider call: a `sent` row for the same
    (route, dedupe_key) refuses the log write, not the delivery, so dispatching
    the same event twice delivers it twice (A → B → A reassignment relies on
    that). What stops a retry re-sending is `skip_route_ids`: the routes an
    earlier attempt at this same event already settled, which the outbox
    (`services/outbox.py`) passes so a partial fan-out retries only the rest.
    A skipped route is reported as `skipped` and its log row is left alone.

    The outbox also passes `on_route_settled`, awaited with each route's outcome
    as soon as that route is done (so an attempt that dies half-way has already
    recorded what it delivered), `delivery_id`, which identifies this
    delivery to providers that de-duplicate retries (Resend's idempotency key),
    and a time budget sized to the batch: `route_budget_seconds` per route still
    to deliver, at most `budget_cap_seconds`, after which `TimeoutError` is
    raised (the routes done by then have been reported). Callers that pass none
    of these get the behaviour they always had.
    """
    routes = await routes_for_event(event, session)

    matched_routes = [
        r
        for r in routes
        if r.enabled
        and _trigger_applies(event.trigger.value, r.trigger)
        and _severity_meets(event.severity.value, r.min_severity)
        and not _self_assignment_suppressed(r, event)
    ]
    # Detach the matched routes, with every column already loaded, before anything
    # can commit or roll back. A rollback (a failed log write) or a commit on an
    # expire-on-commit session expires every object still in the session, and the
    # next route's first attribute read would then be an implicit refresh, which is
    # MissingGreenlet under AsyncSession: one failure took every later route down.
    # Nothing below reads a relationship off a route, and the route counters are
    # written by explicit UPDATEs, so detached rows serve the loop and providers alike.
    for route in matched_routes:
        session.expunge(route)

    async def settled(outcome: DispatchOutcome) -> None:
        if on_route_settled is None:
            return
        try:
            await on_route_settled(outcome)
        except Exception as e:  # noqa: BLE001 — recording progress must not stop the batch
            logger.warning(f"Recording route {outcome.route_id}'s outcome failed: {type(e).__name__}")

    outcomes: List[DispatchOutcome] = []
    sent = failed = skipped = 0

    # Routes an earlier attempt already settled: reported, never re-sent.
    already_settled = set(skip_route_ids or ())
    to_dispatch = matched_routes
    if already_settled:
        to_dispatch = []
        for route in matched_routes:
            if route.id not in already_settled:
                to_dispatch.append(route)
                continue
            skipped += 1
            outcomes.append(
                DispatchOutcome(
                    route_id=route.id,
                    route_name=route.name,
                    channel=route.channel,
                    status=DispatchStatus.SKIPPED,
                    error_message="Already settled by an earlier attempt",
                ),
            )

    # AI-report opt-out gate. Checked AFTER matching so the dispatch log still
    # records which routes *would* have fired — "suppressed by the AI switch"
    # is far easier to debug than silence — but BEFORE the connector fetch and
    # any provider call, so nothing leaves the process.
    #
    # Only customer-facing routes are gated. Internal routes are deliberately
    # exempt: running investigations while keeping the results internal is a
    # supported configuration, and the switch governs what reaches the CUSTOMER.
    #
    # Suppression removes the gated routes and lets the rest proceed, rather
    # than returning. `ai_report_reviewed` resolves against BOTH scopes (#1053),
    # so a batch can hold internal and customer routes at once — and aborting
    # the dispatch would silently take the SOC's own notification down with the
    # customer's, which is the exact opposite of what the opt-out is for.
    deliverable_routes = to_dispatch
    gated_routes = [r for r in to_dispatch if r.scope == NotificationScope.CUSTOMER.value]
    if gated_routes and not await _ai_reports_permitted(event.trigger.value, event.customer_code, session):
        logger.info(
            f"AI reports are not enabled for customer {event.customer_code}; "
            f"suppressing {len(gated_routes)} matched notification route(s) "
            f"for alert {event.entity_id}.",
        )
        reason = "AI reports are not enabled for this customer; notification suppressed."
        for route in gated_routes:
            # Cache before the await — see the attribute-caching note in the
            # main loop below.
            route_id = route.id
            route_name = route.name
            route_channel = route.channel
            await _record_log(
                session,
                event=event,
                route_id=route_id,
                status=DispatchStatus.SKIPPED.value,
                error_message=reason,
                latency_ms=None,
                payload_preview=None,
            )
            skipped += 1
            outcomes.append(
                DispatchOutcome(
                    route_id=route_id,
                    route_name=route_name,
                    channel=route_channel,
                    status=DispatchStatus.SKIPPED,
                    error_message=reason,
                ),
            )
            await settled(outcomes[-1])
        gated_ids = {r.id for r in gated_routes}
        deliverable_routes = [r for r in to_dispatch if r.id not in gated_ids]

    # Per-call context. Expensive lookups a provider needs (the Shuffle
    # connector row, an alert's AI report) are memoized on it, so a batch of
    # routes shares one read — the property the pre-refactor prefetch gave us,
    # now lazy: nothing is read unless a route actually reaches that provider.
    ctx = DispatchContext(session=session, event=event, delivery_id=delivery_id)

    budget: Optional[float] = None
    if route_budget_seconds is not None:
        budget = route_budget_seconds * max(1, len(deliverable_routes))
        if budget_cap_seconds is not None:
            budget = min(budget, budget_cap_seconds)

    async with asyncio.timeout(budget):
        for route in deliverable_routes:
            # Cache every route attribute the LOOP needs into locals UP FRONT.
            # Once we cross any `await` (let alone any rollback) the route
            # SQLAlchemy state can be expired and a synchronous attribute
            # access then triggers an implicit refresh query — which in
            # AsyncSession throws MissingGreenlet. Providers do the same for
            # the attributes they read; see ChannelProvider.send's docstring.
            route_id = route.id
            route_name = route.name
            route_channel = route.channel

            message, template_error = await _render_body(route, event, session, ctx=ctx)
            body_preview = message.body[:500]

            latency_ms: Optional[int] = None
            result_status = "sent"
            error_message: Optional[str] = None
            provider_reference: Optional[str] = None
            # Stays None when the channel is unknown or send() raised. after_send
            # guards on it rather than inferring from result_status — the two can
            # only diverge via a future edit, and this way that edit is safe.
            result: Optional[SendResult] = None

            provider = get_channel(route_channel)

            try:
                if provider is None:
                    # Unknown channel — recorded as a failure rather than silently
                    # dropped, so a misconfigured row surfaces in the dispatch log.
                    result_status = "failed"
                    error_message = f"Unsupported channel: {route_channel}"
                    latency_ms = None
                else:
                    result = await provider.send(
                        route=route,
                        event=event,
                        message=message,
                        ctx=ctx,
                    )
                    result_status = result.status
                    error_message = result.error_message
                    latency_ms = result.latency_ms
                    provider_reference = result.provider_reference
            except Exception as e:  # noqa: BLE001 — best-effort, never raise
                logger.exception(f"Dispatcher raised for route {route_id}: {e!r}")
                result_status = "failed"
                error_message = f"Dispatcher exception: {type(e).__name__}: {e}"

            # A template failure is worth recording even when delivery succeeded:
            # the operator got the channel default, not what they wrote, and would
            # otherwise have no signal that their template is broken.
            if template_error:
                error_message = f"{error_message}; {template_error}" if error_message else template_error

            # Record (or update) the dispatch outcome. _record_log handles
            # the retry-after-failure case in-place so a previous failed
            # row doesn't block a new attempt — the only way we get back
            # `False` here is a true idempotency hit on a previously-sent
            # dispatch.
            recorded = await _record_log(
                session,
                event=event,
                route_id=route_id,
                status=result_status,
                error_message=error_message,
                latency_ms=latency_ms,
                payload_preview=body_preview,
                provider_reference=provider_reference,
            )

            if not recorded:
                skipped += 1
                outcomes.append(
                    DispatchOutcome(
                        route_id=route_id,
                        route_name=route_name,
                        channel=route_channel,
                        status=DispatchStatus.SKIPPED,
                        error_message="Already dispatched (idempotency)",
                        latency_ms=None,
                    ),
                )
                # The log kept an earlier `sent` row, but the provider was called all the same:
                # progress is told what actually happened (a re-emission sent, or failed and
                # still owed a retry), not the log's refusal.
                await settled(
                    DispatchOutcome(
                        route_id=route_id,
                        route_name=route_name,
                        channel=route_channel,
                        status=DispatchStatus(result_status),
                        error_message=error_message,
                        latency_ms=latency_ms,
                        provider_reference=provider_reference,
                    ),
                )
                continue

            # Maintain denorm columns for the UI list. Cheaper than joining
            # the log table on every render. We do this via an explicit
            # UPDATE statement rather than mutating the loaded route
            # object, so route's expiration state can't bite us.
            if result_status == "sent":
                sent += 1
                await session.execute(
                    update(CustomerNotificationRoute)
                    .where(CustomerNotificationRoute.id == route_id)
                    .values(
                        dispatch_count=CustomerNotificationRoute.dispatch_count + 1,
                        last_dispatched_at=datetime.utcnow(),
                    ),
                )
                # Channel-specific post-send side effects, inside the same commit.
                # Shuffle stamps last_used_at on the integration row so its list can
                # show "fired 2h ago" without joining the dispatch log.
                if provider is not None and result is not None:
                    await provider.after_send(route=route, result=result, ctx=ctx)
                await session.commit()
            elif result_status == "skipped":
                skipped += 1
            else:
                failed += 1

            outcomes.append(
                DispatchOutcome(
                    route_id=route_id,
                    route_name=route_name,
                    channel=route_channel,
                    status=DispatchStatus(result_status),
                    error_message=error_message,
                    latency_ms=latency_ms,
                    provider_reference=provider_reference,
                ),
            )
            await settled(outcomes[-1])

    return DispatchResponse(
        success=True,
        message=(
            f"Dispatched {sent} of {len(matched_routes)} matching route(s) " f"for customer {event.customer_code} alert {event.entity_id}"
        ),
        routes_matched=len(matched_routes),
        dispatched=sent,
        skipped=skipped,
        failed=failed,
        outcomes=outcomes,
    )
