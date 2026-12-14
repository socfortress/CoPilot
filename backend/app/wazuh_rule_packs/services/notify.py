"""The notification a stored release with changed packs sends (#1447): once per release, internal routes only."""

from loguru import logger

from app.wazuh_rule_packs.domain.bundle import VerifiedRelease
from app.wazuh_rule_packs.schema.packs import StoredRelease


def notify_release(record: StoredRelease, release: VerifiedRelease) -> None:
    """Queue ``wazuh_rule_pack_released`` when the stored release changed packs since the one before it. The first
    release a CoPilot stores is its baseline and sends nothing. Never raises."""
    if not record.changed_packs or record.previous_sequence is None:
        return
    try:
        from app.notifications.services.emit import emit
        from app.notifications.services.event_builders import (
            wazuh_rule_pack_released_event,
        )

        titles = {pack.id: pack.title for pack in release.manifest.packs}
        emit(
            wazuh_rule_pack_released_event(
                sequence=record.sequence,
                previous_sequence=record.previous_sequence,
                commit=record.commit,
                created_at=record.created_at,
                packs=[(pack_id, titles.get(pack_id, pack_id)) for pack_id in record.changed_packs],
            ),
        )
    except Exception as e:  # noqa: BLE001 - the release is stored either way
        logger.error(f"Wazuh rule packs: the release notification wasn't queued: {type(e).__name__}")
