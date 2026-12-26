import asyncio

from apscheduler.events import EVENT_JOB_ERROR
from apscheduler.events import EVENT_JOB_EXECUTED
from apscheduler.events import EVENT_JOB_MISSED
from apscheduler.executors.asyncio import AsyncIOExecutor
from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.audit.services.retention import prune_audit_log
from app.db.db_session import async_engine
from app.db.db_session import sync_engine
from app.notifications.services.outbox import drain_notification_outbox
from app.schedulers.models.scheduler import CreateSchedulerRequest
from app.schedulers.models.scheduler import JobMetadata
from app.schedulers.services.agent_sync import agent_sync
from app.schedulers.services.invoke_acronis import invoke_acronis_integration_collect
from app.schedulers.services.invoke_alert_asset_matching import (
    invoke_alert_asset_matching,
)
from app.schedulers.services.invoke_alert_creation import invoke_alert_creation_collect
from app.schedulers.services.invoke_attack_surface import invoke_attack_surface
from app.schedulers.services.invoke_carbonblack import (
    invoke_carbonblack_integration_collect,
)
from app.schedulers.services.invoke_cato import invoke_cato_integration_collect
from app.schedulers.services.invoke_cloud_assessment import invoke_cloud_assessment
from app.schedulers.services.invoke_correlation_engine import invoke_correlation_engine
from app.schedulers.services.invoke_darktrace import (
    invoke_darktrace_integration_collect,
)
from app.schedulers.services.invoke_duo import invoke_duo_integration_collect
from app.schedulers.services.invoke_huntress import invoke_huntress_integration_collect
from app.schedulers.services.invoke_mimecast import invoke_mimecast_integration
from app.schedulers.services.invoke_mimecast import invoke_mimecast_integration_ttp
from app.schedulers.services.invoke_palace_lesson_drainer import (
    invoke_palace_lesson_drainer,
)
from app.schedulers.services.invoke_palace_lesson_sweeper import (
    invoke_palace_lesson_sweeper,
)
from app.schedulers.services.invoke_portal_notification_digest import (
    invoke_portal_notification_digest,
)
from app.schedulers.services.invoke_sap_siem import (
    invoke_sap_siem_integration_brute_force_failed_logins,
)
from app.schedulers.services.invoke_sap_siem import (
    invoke_sap_siem_integration_brute_force_failed_logins_same_ip,
)
from app.schedulers.services.invoke_sap_siem import (
    invoke_sap_siem_integration_collection,
)
from app.schedulers.services.invoke_sap_siem import (
    invoke_sap_siem_integration_multiple_logins_same_ip_analysis,
)
from app.schedulers.services.invoke_sap_siem import (
    invoke_sap_siem_integration_same_user_failed_login_from_different_geo_location,
)
from app.schedulers.services.invoke_sap_siem import (
    invoke_sap_siem_integration_same_user_failed_login_from_different_ip,
)
from app.schedulers.services.invoke_sap_siem import (
    invoke_sap_siem_integration_same_user_successful_login_from_different_geo_location,
)
from app.schedulers.services.invoke_sap_siem import (
    invoke_sap_siem_integration_successful_login_after_multiple_failed_logins,
)
from app.schedulers.services.invoke_sap_siem import (
    invoke_sap_siem_integration_successful_user_login_with_different_ip,
)
from app.schedulers.services.invoke_sap_siem import (
    invoke_sap_siem_integration_suspicious_logins_analysis,
)
from app.schedulers.services.invoke_snapshot_and_restore import (
    invoke_snapshot_schedules,
)
from app.schedulers.services.invoke_talon_action_outcomes import (
    invoke_talon_action_outcomes,
)
from app.schedulers.services.invoke_talon_automation_gate_sweep import (
    invoke_talon_automation_gate_sweep,
)
from app.schedulers.services.invoke_talon_file_collections import (
    invoke_talon_file_collections,
)
from app.schedulers.services.invoke_talon_job_card_reads import (
    invoke_talon_job_card_reads,
)
from app.schedulers.services.invoke_talon_ops_notifications import (
    invoke_talon_ops_notifications,
)
from app.schedulers.services.reenable_expired_wazuh_rules import (
    reenable_expired_wazuh_rules,
)
from app.schedulers.services.refresh_automatic_tags import refresh_automatic_tags
from app.schedulers.services.refresh_catalog_caches import refresh_catalog_caches
from app.schedulers.services.refresh_epss_scores import refresh_epss_scores
from app.schedulers.services.refresh_kev_list import refresh_kev_list
from app.schedulers.services.refresh_sidebar_health import refresh_sidebar_health
from app.schedulers.services.refresh_sidebar_indicators import (
    refresh_sidebar_indicators,
)
from app.schedulers.services.refresh_wazuh_rules_cache import refresh_wazuh_rules_cache
from app.schedulers.services.send_sysmon_stats import send_sysmon_stats
from app.schedulers.services.sync_sysmon_default import sync_sysmon_default
from app.schedulers.services.sync_wazuh_rule_packs import sync_wazuh_rule_packs
from app.schedulers.services.wazuh_index_resize import resize_wazuh_index_fields
from app.schedulers.utils.universal import record_job_success
from app.soc_management.services.notifier import notify_sla_transitions

# Fire-and-forget `record_job_success` tasks are kept here for the lifetime of the write.
# asyncio only holds a weak reference to a task, so a task nobody references may be garbage
# collected mid-await and the update silently lost.
_pending_metadata_writes = set()


def _schedule_success_record(job_id: str) -> None:
    """Persist a job's success without blocking APScheduler's event dispatch.

    The listener is synchronous and runs inside the scheduler's event loop, so the database
    write is handed to the loop as a task rather than awaited here.
    """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        # Dispatched from outside the event loop (no executor configured here does this today,
        # but a listener must not raise whatever it is called from).
        logger.warning(f"No running event loop; cannot record last_success for {job_id!r}.")
        return

    task = loop.create_task(record_job_success(job_id))
    _pending_metadata_writes.add(task)
    task.add_done_callback(_pending_metadata_writes.discard)


def scheduler_listener(event):
    """React to job execution events.

    `last_success` is stamped here, centrally, rather than inside each job. It used to be each
    job's own responsibility, which meant it was copy-pasted — and five jobs shipped without it,
    so healthy jobs reported `last_success: null` forever (#1135). APScheduler already knows
    precisely which jobs finished and which raised, so this is the one place that cannot be
    forgotten by the next job somebody adds.

    The success/failure distinction is APScheduler's: EVENT_JOB_EXECUTED fires only when the
    callable returned, EVENT_JOB_ERROR when it raised. A job that deliberately does nothing on a
    given tick — "cache still fresh, skipping" — returns normally and therefore counts as a
    success, which is what an operator means by "it is running fine".
    """
    if event.code == EVENT_JOB_EXECUTED:
        _schedule_success_record(event.job_id)
    elif event.code == EVENT_JOB_ERROR:
        logger.error(f"Job {event.job_id} crashed: {event.exception}")
    elif event.code == EVENT_JOB_MISSED:
        logger.warning(
            f"Job {event.job_id} missed its scheduled run time of {event.scheduled_run_time}.",
        )


# Global variable to hold the scheduler instance
scheduler_instance = None


async def init_scheduler():
    global scheduler_instance
    if scheduler_instance is not None:
        logger.info("Returning existing scheduler instance.")
        return scheduler_instance

    logger.info("Initializing new scheduler...")
    try:
        jobstores = {"default": SQLAlchemyJobStore(engine=sync_engine)}
        executors = {"default": AsyncIOExecutor()}  # This executor can run asyncio coroutines
        event_loop = asyncio.get_event_loop()
        scheduler_instance = AsyncIOScheduler(event_loop=event_loop)
        scheduler_instance.add_listener(
            scheduler_listener,
            EVENT_JOB_EXECUTED | EVENT_JOB_MISSED | EVENT_JOB_ERROR,
        )
        scheduler_instance.configure(jobstores=jobstores, executors=executors)
        await initialize_job_metadata()
        logger.info("Scheduling enabled jobs...")
        await schedule_enabled_jobs(scheduler_instance)

        if not scheduler_instance.running:
            logger.info("Starting scheduler...")
            scheduler_instance.start()
            logger.info("Scheduler started.")

    except Exception as e:
        logger.error(f"Error initializing scheduler: {e}")
        raise

    return scheduler_instance


async def get_scheduler_instance():
    """
    Retrieves the current scheduler instance. Initializes one if it does not exist.
    """
    global scheduler_instance
    if scheduler_instance is None:
        return await init_scheduler()
    return scheduler_instance


async def initialize_job_metadata():
    """
    Initializes job metadata from the database.
    """
    async with AsyncSession(async_engine) as session:
        # Implement logic to initialize or update job metadata.
        # Example: Check and add metadata for each known job
        known_jobs = [
            {
                "job_id": "agent_sync",
                "time_interval": 15,
                "function": agent_sync,
                "description": "Synchronizes agents with the Wazuh Manager and Velociraptor server.",
            },
            # {
            #     "job_id": "wazuh_index_fields_resize",
            #     "time_interval": 1,
            #     "function": resize_wazuh_index_fields,
            #     "description": "Resizes the Wazuh index fields.",
            # },
            {
                "job_id": "resize_wazuh_index_fields",
                "time_interval": 1,
                "function": resize_wazuh_index_fields,
                "description": "Resizes the Wazuh index fields.",
            },
            {
                "job_id": "invoke_alert_creation_collect",
                "time_interval": 5,
                "function": invoke_alert_creation_collect,
                "description": "Invokes alert creation collection.",
            },
            {
                "job_id": "invoke_snapshot_schedules",
                # Poll every 15 min so per-schedule scheduled_hour/minute gating
                # in execute_snapshot_schedule has tight enough resolution.
                # See SCHEDULE_MATCH_TOLERANCE_MINUTES in
                # app/connectors/wazuh_indexer/services/snapshot_and_restore.py.
                "time_interval": 15,
                "function": invoke_snapshot_schedules,
                "description": "Invokes Index snapshot schedules execution.",
            },
            {
                "job_id": "invoke_palace_lesson_drainer",
                "time_interval": 2,
                "function": invoke_palace_lesson_drainer,
                "description": "Drains pending AI analyst palace lessons into MemPalace via NanoClaw /palace/lesson.",
            },
            {
                "job_id": "invoke_palace_lesson_sweeper",
                "time_interval": 60,
                "function": invoke_palace_lesson_sweeper,
                "description": "Forgets expired one-off AI analyst palace lessons via NanoClaw /palace/forget.",
            },
            {
                "job_id": "invoke_talon_action_outcomes",
                # Every minute: an approved Talon action's result must reach talon-analyst within
                # 24 h of the approval. Each row backs off on its own (1 min up to hourly), and the
                # tick does nothing while the "Talon v2" setting is off (talon-analyst M5-11).
                "time_interval": 1,
                "function": invoke_talon_action_outcomes,
                "description": "Reports approved Talon v2 actions' results to talon-analyst, retrying until accepted or 24 h after approval.",
            },
            {
                "job_id": "invoke_talon_ops_notifications",
                # Every 3 minutes: talon-analyst's ops jobs run hourly at the most often, so a
                # finding reaches the SOC's internal routes within a few minutes of the run. Does
                # nothing while the "Talon v2" setting is off; one replica a tick (a named lock).
                "time_interval": 3,
                "function": invoke_talon_ops_notifications,
                "description": "Sends Talon's new ops findings (quiet endpoints, silent log sources) to internal notification routes, once each time a finding becomes news.",
            },
            {
                "job_id": "invoke_talon_automation_gate_sweep",
                # Every 15 minutes (talon-analyst AP-2b, D104): judgments demote and notify at once; this
                # catches what time changes (evidence ageing out, an "earned" found without a judgment).
                # Does nothing while the "Talon v2" setting is off; each customer under its row's lock.
                "time_interval": 15,
                "function": invoke_talon_automation_gate_sweep,
                "description": "Reviews Talon automation levels 2-4 against people's judgments: demotes what no longer holds and announces levels that earned auto.",
            },
            {
                "job_id": "invoke_talon_job_card_reads",
                # Every 2 minutes (talon-analyst AP-5, D106): a job's cards are read when the job ends;
                # this retries reads with no usable answer and reads ended jobs nobody read. Does
                # nothing while "Talon v2" or the automation switch is off; each job's read row makes
                # it one read, so replicas are safe.
                "time_interval": 2,
                "function": invoke_talon_job_card_reads,
                "description": "Reads automatic investigations' proposed actions (cards) from Talon when a read at the job's end failed or was missed.",
            },
            {
                "job_id": "invoke_talon_file_collections",
                # Every 2 minutes (talon-analyst AP-6f, D107): finishes the single-file collections a
                # start's background task didn't (a restart, a client that was offline), then deletes
                # files 30 days old (MinIO, the data store row, the Velociraptor flow). Runs whatever
                # the switches say: it only finishes and deletes what started. Guarded claims, so
                # replicas are safe.
                "time_interval": 2,
                "function": invoke_talon_file_collections,
                "description": "Finishes Talon's automated single-file collections (stores the file only if it is the one asked for) and deletes them after 30 days.",
            },
            {
                "job_id": "invoke_cloud_assessment",
                # Every minute (#1328): queues due scheduled scans, hands queued scans to
                # copilot-prowler, follows running ones and stores completed ones' results. Nothing
                # to do costs two small queries; each step is a guarded UPDATE, so replicas are safe.
                "time_interval": 1,
                "function": invoke_cloud_assessment,
                "description": "Runs cloud security assessments (Prowler): scheduled scans, starting and following scans, storing their results, retention.",
            },
            {
                "job_id": "invoke_attack_surface",
                # Every minute (#1468): stops the external scans that may not go on, follows the running
                # ones, stores their results, and starts the runs that are due in their customers' windows.
                # Nothing to do costs a few small queries; each step is a guarded UPDATE, so replicas are safe.
                "time_interval": 1,
                "function": invoke_attack_surface,
                "description": "Runs external attack surface scans: starts them in each customer's window, follows and stops them, stores what they found, retention.",
            },
            {
                "job_id": "invoke_correlation_engine",
                # Hourly (#1316): correlates each customer's last 7 days of CoPilot Searches alerts and hunts
                # around the incidents worth it, at most 25 new hunts per customer a run; a hunt whose searches
                # haven't changed is reused. CORRELATION_ENGINE_ENABLED unset: the tick does nothing. One
                # replica at a time (a named lock).
                "time_interval": 60,
                "function": invoke_correlation_engine,
                "description": "Correlates each customer's recent CoPilot Searches alerts into incidents and hunts around them (off unless CORRELATION_ENGINE_ENABLED).",
            },
            {
                "job_id": "reenable_expired_wazuh_rules",
                # Every 5 minutes (#1462): a Wazuh rule disabled through CoPilot for a length of time goes
                # back to its level once that time is up, with one manager restart for every rule due.
                # Nothing due costs one small query. One replica at a time (a named lock).
                "time_interval": 5,
                "function": reenable_expired_wazuh_rules,
                "description": "Puts Wazuh rules disabled through CoPilot back at their level once their length of time is up, restarting the Wazuh manager once for them.",
            },
            {
                "job_id": "refresh_wazuh_rules_cache",
                # Shorter than CACHE_TTL_MINUTES (60) so the cache is renewed
                # before it can expire under a request. A cold load measured
                # 80-110s against a real Wazuh Manager (#1072); this job is the
                # only thing that should ever pay it.
                "time_interval": 30,
                "function": refresh_wazuh_rules_cache,
                "description": "Refreshes the in-memory Wazuh ruleset cache so catalog and sidebar requests never load it.",
            },
            {
                "job_id": "refresh_catalog_caches",
                # Below rules_cache's 30 min TTL so it is renewed before expiry.
                # TTL-aware, so the 24h MITRE bundle is not re-downloaded each run.
                "time_interval": 15,
                "function": refresh_catalog_caches,
                "description": "Refreshes the Detections Catalog GitHub-backed caches (CoPilot Searches rules, MITRE matrix) off the request path.",
            },
            {
                "job_id": "refresh_epss_scores",
                # Hourly (#1424): asks FIRST for nothing while CoPilot has today's scores, and reads
                # the new day once it is out (one set a day, around 13:30 UTC). EPSS_ENABLED=false:
                # the tick does nothing.
                "time_interval": 60,
                "function": refresh_epss_scores,
                "description": "Keeps FIRST's daily EPSS scores in CoPilot, so vulnerabilities can be ranked by them.",
            },
            {
                "job_id": "refresh_kev_list",
                # Hourly (#1468): asks CISA whether its list has changed, and reads it only then (about
                # once a day, at any hour). KEV_ENABLED=false: the tick does nothing.
                "time_interval": 60,
                "function": refresh_kev_list,
                "description": "Keeps CISA's list of known exploited vulnerabilities in CoPilot, so Attack Surface can put what is on it first.",
            },
            {
                "job_id": "refresh_sidebar_health",
                # Below the indicator's TTL (600s) so the sidebar never finds the
                # value expired and has to render "checking".
                "time_interval": 6,
                "function": refresh_sidebar_health,
                "description": "Refreshes the sidebar InfluxDB health indicator so the sidebar never runs the Flux query itself.",
            },
            {
                "job_id": "refresh_sidebar_indicators",
                # Below SHARED_INDICATORS_TTL_SECONDS (600) so a missed run cannot
                # leave the sidebar serving an expired set. Halved in frequency
                # after measuring this job colliding with a sidebar request and
                # tripling its latency.
                "time_interval": 4,
                "function": refresh_sidebar_indicators,
                "description": "Assembles the deployment-wide sidebar indicators so /status/sidebar reads them from memory.",
            },
            {
                "job_id": "notify_sla_transitions",
                # The SLA at-risk / breached notices (#1187). Two minutes keeps a notice
                # within a couple of minutes of the transition; a pass reads only open
                # tracked items and sends each notice once (guarded stamps).
                "time_interval": 2,
                "function": notify_sla_transitions,
                "description": "Notifies internal routes when an alert's or case's SLA turns at risk or breaches, once per clock.",
            },
            {
                "job_id": "drain_notification_outbox",
                # The notification outbox's sweep. Every notification is delivered the moment it
                # is queued; this picks up what that missed (a restart, a crash mid-dispatch, a
                # retry whose backoff has passed) and recovers claims left by a dead worker. It
                # also prunes (delivered rows after NOTIFICATION_OUTBOX_DONE_RETENTION_DAYS, 7,
                # dead ones after NOTIFICATION_OUTBOX_DEAD_RETENTION_DAYS, 30) on each process's
                # first sweep and daily after, so frequent restarts never postpone it.
                "time_interval": 1,
                "function": drain_notification_outbox,
                "description": "Delivers queued notifications the immediate attempt missed, retries transient failures with backoff, prunes old rows.",
            },
            {
                "job_id": "invoke_alert_asset_matching",
                # Every 10 minutes (#1412): matches alert assets to their agents for the alerts'
                # priority. The assets never matched first, newest first (the backfill after an
                # upgrade), then those of open alerts again (agents moved, renamed, deleted or
                # enrolled since). Same answer however often it runs, so replicas are safe.
                "time_interval": 10,
                "function": invoke_alert_asset_matching,
                "description": "Matches alert assets to their customer's agents, so an alert's priority follows the criticality of the agents it concerns.",
            },
            {
                "job_id": "refresh_automatic_tags",
                # Every 30 minutes (#1434): Wazuh agents send their inventory hourly by default. Reads only
                # the listed names, for every agent at once. Same answer however often it runs, so replicas
                # are safe.
                "time_interval": 30,
                "function": refresh_automatic_tags,
                "description": "Tags agents with the software Wazuh's inventory says they run: databases, web servers, domain controllers and more.",
            },
            {
                "job_id": "invoke_portal_notification_digest",
                # The portal users' daily email digest (#1282). Every 15 minutes, but it sends
                # only from PORTAL_NOTIFICATION_DIGEST_HOUR (UTC) on, once per user per day.
                "time_interval": 15,
                "function": invoke_portal_notification_digest,
                "description": "Sends portal users the daily digest of the notifications they chose to receive by email that way.",
            },
            {
                "job_id": "prune_audit_log",
                # Daily. Deletes audit_log rows older than AUDIT_LOG_RETENTION_DAYS (default 90)
                # so the append-only audit trail can't grow without bound. See issue #943.
                "time_interval": 1440,
                "function": prune_audit_log,
                "description": "Prunes audit_log entries older than the configured retention window (AUDIT_LOG_RETENTION_DAYS).",
            },
            {
                "job_id": "sync_sysmon_default",
                # Every 6 hours: this CoPilot pulls SOCFortress's signed default Sysmon config and stores it as its
                # default, unless an admin changed the default here. SYSMON_DEFAULT_SYNC=off: the tick does nothing.
                "time_interval": 360,
                "function": sync_sysmon_default,
                "description": "Pulls SOCFortress's signed default Sysmon config into this CoPilot's default, unless it was changed here.",
            },
            {
                "job_id": "sync_wazuh_rule_packs",
                # Hourly: checks for a newer signed SOCFortress Wazuh rules release and stores it (#1447). Changes nothing
                # on the Wazuh manager. WAZUH_RULE_PACKS_SYNC=off: the tick fetches nothing.
                "time_interval": 60,
                "function": sync_wazuh_rule_packs,
                "description": "Checks for a newer signed SOCFortress Wazuh rules release and stores it. The Wazuh manager is not changed.",
            },
            {
                "job_id": "send_sysmon_stats",
                # Every 6 hours: sends each customer's report of the previous ISO week once, after its jittered send time
                # (Monday 01:00 to Tuesday 24:00 UTC). Ticking often matters: the scheduler first runs a job one interval
                # after startup. SYSMON_STATS_SHARING=off: the tick does nothing.
                "time_interval": 360,
                "function": send_sysmon_stats,
                "description": "Sends this CoPilot's weekly, redacted Sysmon noise statistics per customer to SOCFortress (per-customer opt-out; SYSMON_STATS_SHARING=off sends nothing).",
            },
            # ! Mirgrated SIGMA to VELO ! #
            # {
            #     "job_id": "invoke_sigma_queries_collect",
            #     "time_interval": 5,
            #     "function": invoke_sigma_queries_collect,
            #     "description": "Invokes Sigma queries collection.",
            # },
            # {"job_id": "invoke_mimecast_integration", "time_interval": 5, "function": invoke_mimecast_integration}
        ]
        for job in known_jobs:
            # Create a select statement for the JobMetadata table
            stmt = select(JobMetadata).where(JobMetadata.job_id == job["job_id"])
            result = await session.execute(stmt)
            job_metadata = result.scalars().one_or_none()
            if not job_metadata:
                job_metadata = JobMetadata(
                    job_id=job["job_id"],
                    last_success=None,
                    time_interval=job["time_interval"],
                    enabled=True,
                    job_description=job["description"],
                )
                session.add(job_metadata)
            else:
                job_metadata.time_interval = job["time_interval"]
                job_metadata.enabled = True
        await session.commit()


async def disable_job(session, job_id):
    """
    Disables a job in the database based on the job ID.

    Args:
        session (AsyncSession): The database session.
        job_id (str): The ID of the job to disable.
    """
    stmt = select(JobMetadata).where(JobMetadata.job_id == job_id)
    result = await session.execute(stmt)
    job_metadata = result.scalars().one_or_none()
    logger.info(f"Job Metadata: {job_metadata}")
    if job_metadata:
        logger.info(f"Disabling job: {job_id}")
        job_metadata.enabled = False
        await session.commit()


async def schedule_enabled_jobs(scheduler):
    """
    Schedules jobs that are enabled in the database.
    """
    async with AsyncSession(async_engine) as session:
        # ! First prexisiting jobs for alert monitoring prior to Graylog Alert Integration ! #
        job_ids_to_disable = [
            "invoke_wazuh_monitoring_alert",
            "invoke_suricata_monitoring_alert",
            "invoke_office365_exchange_online_alert",
            "invoke_office365_threat_intel_alert",
            "wazuh_index_fields_resize",
            "invoke_huntress_integration_collection",
            "invoke_cato_integration_collect",
        ]

        # Disable each job in the list
        for job_id in job_ids_to_disable:
            await disable_job(session, job_id)

        stmt = select(JobMetadata).where(JobMetadata.enabled == True)
        result = await session.execute(stmt)
        job_metadatas = result.scalars().all()

        for job_metadata in job_metadatas:
            try:
                job_function = get_function_by_name(job_metadata.job_id)
                if asyncio.iscoroutinefunction(job_function):
                    # Adding coroutine functions directly
                    scheduler.add_job(
                        job_function,
                        "interval",
                        minutes=job_metadata.time_interval,
                        id=job_metadata.job_id,
                        replace_existing=True,
                        coalesce=True,
                        max_instances=1,
                    )
                else:
                    # Regular functions go here
                    scheduler.add_job(
                        job_function,
                        "interval",
                        minutes=job_metadata.time_interval,
                        id=job_metadata.job_id,
                        replace_existing=True,
                        coalesce=True,
                        max_instances=1,
                    )
                logger.info(f"Scheduled job: {job_metadata.job_id}")
            except ValueError as e:
                logger.error(f"Error scheduling job: {e}")


def get_function_by_name(function_name: str):
    """
    Returns a function object based on its name.
    """
    function_map = {
        "agent_sync": agent_sync,
        "prune_audit_log": prune_audit_log,
        # "wazuh_index_fields_resize": resize_wazuh_index_fields,
        "resize_wazuh_index_fields": resize_wazuh_index_fields,
        "invoke_alert_creation_collect": invoke_alert_creation_collect,
        "invoke_snapshot_schedules": invoke_snapshot_schedules,
        "invoke_mimecast_integration": invoke_mimecast_integration,
        "invoke_mimecast_integration_ttp": invoke_mimecast_integration_ttp,
        "invoke_sap_siem_integration_collection": invoke_sap_siem_integration_collection,
        "invoke_sap_siem_integration_suspicious_logins_analysis": invoke_sap_siem_integration_suspicious_logins_analysis,
        "invoke_sap_siem_integration_multiple_logins_same_ip_analysis": invoke_sap_siem_integration_multiple_logins_same_ip_analysis,
        "invoke_sap_siem_integration_successful_user_login_with_different_ip": invoke_sap_siem_integration_successful_user_login_with_different_ip,
        "invoke_sap_siem_integration_same_user_failed_login_from_different_ip": invoke_sap_siem_integration_same_user_failed_login_from_different_ip,
        "invoke_sap_siem_integration_same_user_failed_login_from_different_geo_location": invoke_sap_siem_integration_same_user_failed_login_from_different_geo_location,
        "invoke_sap_siem_integration_same_user_successful_login_from_different_geo_location": invoke_sap_siem_integration_same_user_successful_login_from_different_geo_location,
        "invoke_sap_siem_integration_brute_force_failed_logins": invoke_sap_siem_integration_brute_force_failed_logins,
        "invoke_sap_siem_integration_brute_force_failed_logins_same_ip": invoke_sap_siem_integration_brute_force_failed_logins_same_ip,
        "invoke_sap_siem_integration_successful_login_after_multiple_failed_logins": invoke_sap_siem_integration_successful_login_after_multiple_failed_logins,
        "invoke_huntress_integration_collect": invoke_huntress_integration_collect,
        "invoke_acronis_integration_collect": invoke_acronis_integration_collect,
        "invoke_cato_integration_collect": invoke_cato_integration_collect,
        "invoke_duo_integration_collect": invoke_duo_integration_collect,
        "invoke_darktrace_integration_collect": invoke_darktrace_integration_collect,
        "invoke_carbonblack_integration_collection": invoke_carbonblack_integration_collect,
        "invoke_palace_lesson_drainer": invoke_palace_lesson_drainer,
        "invoke_palace_lesson_sweeper": invoke_palace_lesson_sweeper,
        "invoke_talon_action_outcomes": invoke_talon_action_outcomes,
        "invoke_talon_ops_notifications": invoke_talon_ops_notifications,
        "invoke_talon_automation_gate_sweep": invoke_talon_automation_gate_sweep,
        "invoke_talon_job_card_reads": invoke_talon_job_card_reads,
        "invoke_talon_file_collections": invoke_talon_file_collections,
        "invoke_cloud_assessment": invoke_cloud_assessment,
        "invoke_attack_surface": invoke_attack_surface,
        "invoke_correlation_engine": invoke_correlation_engine,
        "refresh_wazuh_rules_cache": refresh_wazuh_rules_cache,
        "reenable_expired_wazuh_rules": reenable_expired_wazuh_rules,
        "refresh_catalog_caches": refresh_catalog_caches,
        "refresh_epss_scores": refresh_epss_scores,
        "refresh_kev_list": refresh_kev_list,
        "refresh_sidebar_health": refresh_sidebar_health,
        "refresh_sidebar_indicators": refresh_sidebar_indicators,
        "notify_sla_transitions": notify_sla_transitions,
        "drain_notification_outbox": drain_notification_outbox,
        "invoke_portal_notification_digest": invoke_portal_notification_digest,
        "invoke_alert_asset_matching": invoke_alert_asset_matching,
        "refresh_automatic_tags": refresh_automatic_tags,
        "sync_sysmon_default": sync_sysmon_default,
        "sync_wazuh_rule_packs": sync_wazuh_rule_packs,
        "send_sysmon_stats": send_sysmon_stats,
        # Add other function mappings here
    }
    # Raise rather than returning a placeholder lambda: APScheduler's SQLAlchemy jobstore
    # pickles every job's callable at `start()`, and a lambda has no importable reference,
    # so a stale/unknown job_id in scheduled_job_metadata would kill app startup with
    # "This Job cannot be serialized...". Raising lets schedule_enabled_jobs skip the job.
    #
    # The other way to land here is a *new* job registered in only one of the two places
    # it needs to be: `known_jobs` in initialize_job_metadata seeds the DB row, this map
    # resolves the id to a callable. Miss this one and the job seeds fine, then fails to
    # schedule — so the message names both places, because it is what the operator sees
    # in the log.
    function = function_map.get(function_name)
    if function is None:
        raise ValueError(
            f"Scheduled job '{function_name}' has no entry in get_function_by_name's function_map. "
            "Add it there as well as in initialize_job_metadata's known_jobs.",
        )
    return function


async def add_scheduler_jobs(create_scheduler_request: CreateSchedulerRequest):
    """
    Adds a job to the scheduler.

    Args:
        create_scheduler_request (CreateSchedulerRequest): The request object containing the job details.
    """
    scheduler = await get_scheduler_instance()
    logger.info(f"create_scheduler_request: {create_scheduler_request}")

    job_function = get_function_by_name(create_scheduler_request.function_name)

    # Here, we use the async add_job if the job function is a coroutine
    if asyncio.iscoroutinefunction(job_function):
        # Adding coroutine functions directly
        scheduler.add_job(
            job_function,
            "interval",
            minutes=create_scheduler_request.time_interval,
            id=create_scheduler_request.job_id,
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )
    else:
        # Regular functions go here
        scheduler.add_job(
            job_function,
            "interval",
            minutes=create_scheduler_request.time_interval,
            id=create_scheduler_request.job_id,
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )

    await add_job_metadata(create_scheduler_request)

    if not scheduler.running:
        scheduler.start()


async def add_job_metadata(create_scheduler_request: CreateSchedulerRequest):
    """
    Adds a job to the scheduler.

    Args:
        create_scheduler_request (CreateSchedulerRequest): The request object containing the job details.
    """
    async with AsyncSession(async_engine) as session:
        # Using SQLAlchemy 1.4+ style with select() and scalars() for fetching results
        stmt = select(JobMetadata).where(JobMetadata.job_id == create_scheduler_request.job_id)
        result = await session.execute(stmt)
        job_metadata = result.scalars().one_or_none()

        if not job_metadata:
            job_metadata = JobMetadata(
                job_id=create_scheduler_request.job_id,
                last_success=None,
                time_interval=create_scheduler_request.time_interval,
                enabled=True,
            )
            session.add(job_metadata)
        else:
            job_metadata.time_interval = create_scheduler_request.time_interval
            job_metadata.enabled = True

        await session.commit()
