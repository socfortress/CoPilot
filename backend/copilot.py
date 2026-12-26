import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

# Load .env into os.environ before any `from app...` import. AuthHandler's class body
# (app/auth/utils.py) calls _load_jwt_secret() at import time and reads JWT_SECRET
# directly from os.environ — environs >= 14 no longer populates os.environ from
# read_env(), so without this line the backend refuses to boot unless JWT_SECRET is
# already exported in the shell (or uvicorn was invoked with --env-file).
load_dotenv(Path(__file__).parent.parent / ".env")

import uvicorn  # noqa: E402
from fastapi import APIRouter  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.middleware.gzip import GZipMiddleware  # noqa: E402
from loguru import logger  # noqa: E402

from app.auth.utils import AuthHandler  # noqa: E402
from app.blocking import configure_thread_limit
from app.connectors.talon.services.talon_service_account import (  # noqa: E402
    warn_if_service_user_missing,
)
from app.customer_portal.services.settings import ensure_default_portal_settings
from app.data_store.data_store_setup import create_buckets
from app.db.db_session import SQLALCHEMY_DATABASE_URI_NO_DB
from app.db.db_session import async_engine
from app.db.db_setup import add_connectors
from app.db.db_setup import apply_migrations
from app.db.db_setup import create_available_integrations
from app.db.db_setup import create_available_network_connectors
from app.db.db_setup import create_copilot_user_if_not_exists
from app.db.db_setup import create_database_if_not_exists
from app.db.db_setup import create_roles
from app.db.db_setup import delete_connectors
from app.db.db_setup import ensure_admin_user
from app.db.db_setup import ensure_scheduler_user
from app.db.db_setup import ensure_scheduler_user_removed
from app.db.query_metrics import install as install_query_metrics
from app.integrations.office365.services.provision import (
    ensure_office365_pipeline_rules,
)
from app.middleware.client_disconnect import CANCEL_ON_DISCONNECT_ENABLED
from app.middleware.client_disconnect import ClientDisconnectMiddleware
from app.middleware.exception_handlers import custom_http_exception_handler
from app.middleware.exception_handlers import validation_exception_handler
from app.middleware.exception_handlers import value_error_handler
from app.middleware.integrity import run_integrity_check
from app.middleware.performance import PERF_MONITOR_ENABLED
from app.middleware.performance import RequestTimingMiddleware
from app.middleware.performance import lag_monitor
from app.middleware.performance import performance_registry
from app.notifications.services.template_seeds import seed_builtin_templates
from app.performance.services.session_log import session_log

# from app.routers import ask_socfortress
from app.routers import acronis
from app.routers import active_response
from app.routers import agents
from app.routers import ai_analyst
from app.routers import alert_creation_settings
from app.routers import announcements
from app.routers import attack_surface
from app.routers import audit
from app.routers import auth
from app.routers import aws
from app.routers import bitdefender
from app.routers import carbonblack
from app.routers import cato
from app.routers import cloud_assessment
from app.routers import connectors
from app.routers import copilot_action
from app.routers import copilot_mcp
from app.routers import copilot_searches
from app.routers import correlation
from app.routers import cortex
from app.routers import crowdstrike
from app.routers import customer_knowledge
from app.routers import customer_portal
from app.routers import customer_provisioning
from app.routers import customer_waf
from app.routers import customers
from app.routers import darktrace
from app.routers import data_store
from app.routers import defenderforendpoint
from app.routers import duo
from app.routers import file_analysis
from app.routers import github_audit
from app.routers import grafana
from app.routers import graylog
from app.routers import healthcheck
from app.routers import huntress
from app.routers import incidents
from app.routers import influxdb
from app.routers import integrations
from app.routers import license
from app.routers import logs
from app.routers import microsoft_patch_tuesday
from app.routers import mimecast
from app.routers import modules
from app.routers import monitoring_alert
from app.routers import network_connectors
from app.routers import notifications
from app.routers import nuclei
from app.routers import office365
from app.routers import opencti
from app.routers import performance
from app.routers import playbooks
from app.routers import portainer
from app.routers import sap_siem
from app.routers import scheduler
from app.routers import shuffle
from app.routers import siem
from app.routers import soc_management
from app.routers import socfortress_mdr
from app.routers import stack_provisioning
from app.routers import status
from app.routers import sublime
from app.routers import talon
from app.routers import threat_intel
from app.routers import uba
from app.routers import velociraptor
from app.routers import version
from app.routers import wazuh_indexer
from app.routers import wazuh_manager
from app.routers import wazuh_rule_packs
from app.schedulers.scheduler import get_scheduler_instance
from app.schedulers.scheduler import init_scheduler
from app.schedulers.services.refresh_automatic_tags import refresh_automatic_tags
from app.schedulers.services.refresh_catalog_caches import warm_catalog_caches
from app.schedulers.services.refresh_epss_scores import refresh_epss_scores
from app.schedulers.services.refresh_kev_list import refresh_kev_list
from app.schedulers.services.sync_wazuh_rule_packs import (
    sync_wazuh_rule_packs_at_startup,
)

# from app.middleware.logger import log_requests


auth_handler = AuthHandler()
server_ip = os.getenv("SERVER_IP", "localhost")
environment = os.getenv("ENVIRONMENT", "PRODUCTION")

# ! Not needed for now maybe revist later ! #
# ssl_keyfile = os.path.join(os.path.dirname(__file__), "../nginx/server.key")
# ssl_certfile = os.path.join(os.path.dirname(__file__), "../nginx/server.crt")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # ── startup ──
    # Installed first so migrations and seeding are measured too (#1072 level 2):
    # every earlier conclusion about the database was inferred from endpoint
    # durations rather than measured.
    install_query_metrics(async_engine)

    run_integrity_check()
    logger.info("Initializing database")
    if environment == "PRODUCTION":
        await create_database_if_not_exists(db_url=SQLALCHEMY_DATABASE_URI_NO_DB, db_name="copilot")
        await create_copilot_user_if_not_exists(db_url=SQLALCHEMY_DATABASE_URI_NO_DB, db_user_name="copilot")
    apply_migrations()
    await create_buckets()
    await add_connectors(async_engine)
    await delete_connectors(async_engine)
    await create_roles(async_engine)
    await create_available_integrations(async_engine)
    await create_available_network_connectors(async_engine)
    await ensure_admin_user(async_engine)
    await ensure_scheduler_user(async_engine)
    # Talon's collection setting names a service account no user has: warn (never fatal; EA-4b).
    await warn_if_service_user_missing(async_engine)
    # Built-in message templates (#1038). Idempotent by name, and never fatal —
    # notifications work without them, they just start from a blank editor.
    await seed_builtin_templates(async_engine)
    # The public portal settings endpoint is read-only, so its default row is seeded here.
    await ensure_default_portal_settings(async_engine)

    # Initialize the scheduler
    scheduler = await init_scheduler()
    if not scheduler.running:
        logger.info("Scheduler is not running, starting now...")
        scheduler.start()

    # Blocking connector calls now run in anyio's worker pool (#1072); the default
    # of 40 threads is raised here, inside the loop, where the limiter exists.
    configure_thread_limit()

    # Warm the Detections Catalog caches in the background (#1072). Cold loads
    # measured 130s for the MITRE STIX bundle and 80-110s for the Wazuh ruleset;
    # whoever triggers one pays for it inside their request, so it must never be a
    # user. Detached on purpose: startup does not wait, and failures are logged.
    asyncio.create_task(warm_catalog_caches())

    # The EPSS scores (#1424): read from MinIO, and from FIRST on the first start (about 2 minutes)
    # or when a new day is out. The job runs hourly, but first an hour after startup. Never fatal.
    asyncio.create_task(refresh_epss_scores())

    # CISA's list of known exploited vulnerabilities (#1468): read from MinIO, then once more in full from CISA. Never fatal.
    asyncio.create_task(refresh_kev_list())

    # Automatic tags (#1434): the job runs every 30 minutes, but first 30 minutes after startup. Never fatal.
    asyncio.create_task(refresh_automatic_tags())

    # Office 365 pipeline rules created by earlier CoPilot versions are created only when missing,
    # so their fixes never reached existing Graylogs: check them once per start, in the background.
    # Never fatal; does nothing where Office 365 is not in use.
    asyncio.create_task(ensure_office365_pipeline_rules())

    # The SOCFortress Wazuh rules release (#1447): checked once now, then hourly, so a new CoPilot lists the packs
    # at once. Never fatal; WAZUH_RULE_PACKS_SYNC=off fetches nothing; the Wazuh manager is never changed.
    asyncio.create_task(sync_wazuh_rule_packs_at_startup())

    # Event loop lag watchdog (#1072). Started last so the startup work above —
    # migrations, MinIO, seeding — is not reported as a stall.
    session_log.start()
    session_log.start_snapshots()
    lag_monitor.start()

    yield

    # ── shutdown ──
    # Watchdog first, so no stall can be recorded after the session file is closed.
    await lag_monitor.stop()
    await session_log.stop()

    logger.info("Shutting down scheduler")
    scheduler = await get_scheduler_instance()
    if scheduler.running:
        logger.info("Scheduler is running, shutting down now...")
        scheduler.shutdown()
    await ensure_scheduler_user_removed(async_engine)


# `redirect_slashes=False`: Starlette's default answers an unmatched `/x/` with a 307 to
# an *absolute* URL rebuilt from the ASGI scope — `http://<host>/api/x` behind nginx,
# because uvicorn only trusts X-Forwarded-Proto from 127.0.0.1. The browser follows
# that cross-origin hop without the Authorization header, the backend answers 401, and
# the frontend reads that as an expired session (#1133). Every CoPilot client uses
# exact paths, so an unmatched path is simply a 404.
app = FastAPI(description="CoPilot API", version="0.1.0", title="CoPilot API", lifespan=lifespan, redirect_slashes=False)

# Create an APIRouter with a prefix of `/api`
api_router = APIRouter(prefix="/api")


# Allow all origins, methods and headers
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # Readable by a portal served from another origin: it holds a user on the password change (#1277);
    # an Exposure CSV cut at its row limit says so (#1289), and a download names its file.
    expose_headers=["X-Password-Change-Required", "X-Export-Truncated", "Content-Disposition"],
)

################## ! RESPONSE COMPRESSION (#1072, level 3) ! ##################
# There was none. The catalog ships 3-5k Wazuh rules per request and the incident
# lists ship full alert rows; on a remote deployment that is the transfer cost of
# every page load. Added between the timer and the cancel middleware so the
# recorded duration includes compressing — otherwise the measurement would hide
# the cost of the thing being added.
#
# `minimum_size` keeps small JSON uncompressed, where the CPU and the extra header
# outweigh a few saved bytes.
app.add_middleware(GZipMiddleware, minimum_size=1000)


################## ! CANCEL ABANDONED REQUESTS (#1072) ! ##################
# Added before the timing middleware so it ends up INSIDE it: a cancelled request
# must still be measured. Starlette does not cancel a handler when the client goes
# away, so without this an abandoned 30s query keeps running for nobody.
if CANCEL_ON_DISCONNECT_ENABLED:
    app.add_middleware(ClientDisconnectMiddleware)


################## ! PERFORMANCE INSTRUMENTATION (#1072) ! ##################
# Added after CORS so it ends up OUTERMOST (Starlette prepends each new
# middleware), which means the measured duration is the full time the client
# waited — CORS handling included. Read the numbers at /api/performance/summary.
if PERF_MONITOR_ENABLED:
    app.add_middleware(RequestTimingMiddleware, registry=performance_registry)


################## ! Middleware LOGGING TO `log_entry` table ! ##################
# Comment out logging for now, not sure I want to use it
# app.middleware("http")(log_requests)  # using the imported middleware


################## ! Exception Handlers ! ##################
app.add_exception_handler(HTTPException, custom_http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(ValueError, value_error_handler)


################## ! INCLUDE ROUTES ! ##################
api_router.include_router(connectors.router)
api_router.include_router(wazuh_indexer.router)
api_router.include_router(auth.router)
api_router.include_router(cato.router)
api_router.include_router(wazuh_manager.router)
api_router.include_router(agents.router)
api_router.include_router(graylog.router)
api_router.include_router(cortex.router)
api_router.include_router(velociraptor.router)
api_router.include_router(shuffle.router)
api_router.include_router(github_audit.router)
api_router.include_router(sublime.router)
api_router.include_router(microsoft_patch_tuesday.router)
api_router.include_router(customers.router)
api_router.include_router(healthcheck.router)
api_router.include_router(logs.router)
api_router.include_router(audit.router)
api_router.include_router(influxdb.router)
api_router.include_router(version.router)
api_router.include_router(announcements.router)
api_router.include_router(status.router)
api_router.include_router(grafana.router)
api_router.include_router(customer_provisioning.router)
api_router.include_router(threat_intel.router)
# ! Commenting out for now, will revist later if needed ! #
# api_router.include_router(ask_socfortress.router)
api_router.include_router(alert_creation_settings.router)
api_router.include_router(integrations.router)
api_router.include_router(office365.router)
api_router.include_router(aws.router)
api_router.include_router(copilot_action.router)
api_router.include_router(copilot_mcp.router)
api_router.include_router(mimecast.router)
api_router.include_router(copilot_searches.router)
api_router.include_router(scheduler.router)
api_router.include_router(monitoring_alert.router)
api_router.include_router(sap_siem.router)
api_router.include_router(stack_provisioning.router)
api_router.include_router(data_store.router)
api_router.include_router(customer_portal.router)
api_router.include_router(active_response.router)
api_router.include_router(huntress.router)
api_router.include_router(acronis.router)
api_router.include_router(license.router)
api_router.include_router(modules.router)
api_router.include_router(carbonblack.router)
api_router.include_router(network_connectors.router)
api_router.include_router(crowdstrike.router)
api_router.include_router(bitdefender.router)
api_router.include_router(socfortress_mdr.router)
api_router.include_router(nuclei.router)
api_router.include_router(duo.router)
api_router.include_router(portainer.router)
api_router.include_router(performance.router)
api_router.include_router(incidents.router)
api_router.include_router(ai_analyst.router)
api_router.include_router(notifications.router)
api_router.include_router(darktrace.router)
api_router.include_router(defenderforendpoint.router)
api_router.include_router(file_analysis.router)
api_router.include_router(siem.router)
api_router.include_router(talon.router)
api_router.include_router(opencti.router)
api_router.include_router(uba.router)
api_router.include_router(correlation.router)
api_router.include_router(wazuh_rule_packs.router)
api_router.include_router(playbooks.router)
api_router.include_router(customer_waf.router)
api_router.include_router(customer_knowledge.router)
api_router.include_router(cloud_assessment.router)
api_router.include_router(attack_surface.router)
api_router.include_router(soc_management.router)

# Include the APIRouter in the FastAPI app
app.include_router(api_router)


@app.get("/")
def hello():
    return {"message": "CoPilot - We Made It!"}


if __name__ == "__main__":
    uvicorn.run(app, host=server_ip, port=5000)
