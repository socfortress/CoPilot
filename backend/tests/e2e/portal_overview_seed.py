"""Seed data for the Customer Portal Overview end-to-end tests (#1181).

Shared by ``customer_portal_overview_e2e.py`` (API level) and the portal's Cypress
specs (browser level), so both assert against the same known rows. Run it
directly to (re)seed or clean the disposable e2e database:

    .venv/bin/python tests/e2e/portal_overview_seed.py seed      # prints JSON for Cypress
    .venv/bin/python tests/e2e/portal_overview_seed.py cleanup

Points at MYSQL_URL (default: the throwaway instance on 127.0.0.1:13306), never at
the MySQL in .env unless you export it yourself.
"""

import asyncio
import datetime
import json
import os
import sys

os.environ.setdefault("MYSQL_URL", "127.0.0.1:13306")
os.environ.setdefault("MYSQL_USER", "copilot")
os.environ.setdefault("MYSQL_PASSWORD", "e2epass")
os.environ.setdefault("MYSQL_ROOT_PASSWORD", "e2eroot")
os.environ.setdefault("JWT_SECRET", "e2e-test-secret-not-the-default")

from sqlalchemy import delete  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app.auth.models.users import Role  # noqa: E402
from app.auth.models.users import RoleTagAccess  # noqa: E402
from app.auth.models.users import User  # noqa: E402
from app.auth.models.users import UserCustomerAccess  # noqa: E402
from app.auth.models.users import UserTagAccess  # noqa: E402
from app.auth.utils import AuthHandler  # noqa: E402
from app.db.db_session import async_engine  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402
from app.db.universal_models import AiAnalystJob  # noqa: E402
from app.db.universal_models import AiAnalystReport  # noqa: E402
from app.db.universal_models import CustomerPortalActivitySettings  # noqa: E402
from app.db.universal_models import CustomerPortalAiReportSettings  # noqa: E402
from app.db.universal_models import CustomerPortalAiRequest  # noqa: E402
from app.db.universal_models import CustomerPortalAuditSettings  # noqa: E402
from app.db.universal_models import CustomerPortalBranding  # noqa: E402
from app.db.universal_models import CustomerPortalExposureSettings  # noqa: E402
from app.db.universal_models import CustomerPortalLanguageSettings  # noqa: E402
from app.db.universal_models import CustomerPortalSlaSettings  # noqa: E402
from app.db.universal_models import CustomerPortalSocRequest  # noqa: E402
from app.db.universal_models import CustomerPortalSocRequestSettings  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402
from app.db.universal_models import EventSources  # noqa: E402
from app.db.universal_models import IncidentManagementCustomerReport  # noqa: E402
from app.incidents.models import Alert  # noqa: E402
from app.incidents.models import AlertContext  # noqa: E402
from app.incidents.models import AlertTag  # noqa: E402
from app.incidents.models import AlertToIoC  # noqa: E402
from app.incidents.models import AlertToTag  # noqa: E402
from app.incidents.models import Asset  # noqa: E402
from app.incidents.models import Case  # noqa: E402
from app.incidents.models import CaseAlertLink  # noqa: E402
from app.incidents.models import CaseComment  # noqa: E402
from app.incidents.models import CaseDataStore  # noqa: E402
from app.incidents.models import CaseEvent  # noqa: E402
from app.incidents.models import CaseTask  # noqa: E402
from app.incidents.models import Comment  # noqa: E402
from app.incidents.models import IoC  # noqa: E402
from app.soc_management.models.sla import AlertSlaTracking  # noqa: E402
from app.soc_management.models.sla import CaseSlaTracking  # noqa: E402

CUST_A, CUST_B = "E2E_OV_A", "E2E_OV_B"
# Names unlike the codes, so a test can tell which of the two the portal shows (#1243).
CUSTOMER_NAMES = {CUST_A: "Acme Rome", CUST_B: "Beta Milan"}
PORTAL_USER = "e2e_ov_portal"  # customer_user assigned to E2E_OV_A
ADMIN = "e2e_ov_admin"
CONTEXT_SOURCE = "e2e_overview"
PASSWORD = "E2ePassw0rd!x"

# What the portal user must see (E2E_OV_A only), straight from the seed below. One alert
# and one case of A wait on the customer (#1187), so every status breakdown has all four.
# Each alert is (status, source, days before NOW, tags): sources, days and tags differ so
# the alerts list's combined filters (#1245) have something to tell apart.
TAG_PHISHING, TAG_VIP = "e2e-phishing", "e2e-vip"
ALERT_TAGS = (TAG_PHISHING, TAG_VIP)
# Later rows are newer, as ids and creation times grow together in a real deployment.
ALERT_ROWS_A = [
    ("OPEN", "wazuh", 10, [TAG_PHISHING]),
    ("OPEN", "office365", 8, [TAG_PHISHING, TAG_VIP]),
    ("OPEN", "wazuh", 5, []),
    ("IN_PROGRESS", "office365", 3, [TAG_VIP]),
    ("PENDING_CUSTOMER", "wazuh", 1, []),
    ("CLOSED", "wazuh", 0, [TAG_PHISHING]),
]
ALERT_ROWS_B = [
    ("OPEN", "wazuh", 6, []),
    ("OPEN", "office365", 4, [TAG_PHISHING]),
    ("CLOSED", "wazuh", 2, []),
    ("CLOSED", "wazuh", 0, []),
]
ALERTS_A = [row[0] for row in ALERT_ROWS_A]
ALERTS_B = [row[0] for row in ALERT_ROWS_B]
# Two assets on one alert, one on another: the Overview shows "first +N".
# A's first agent, by hostname: the asset of an alert in A's first case (its Cases tab,
# #1256) — and of an alert in B's case too, since a hostname is no tenant key: B's case
# must never show under A's agent.
AGENT_HOST_A0 = f"ov-{CUST_A}-0"
ALERT_ASSETS = {("A", 0): ["host-a1", "host-a2"], ("A", 1): ["host-a3", AGENT_HOST_A0], ("B", 0): ["host-b1", AGENT_HOST_A0]}
CASES_A = ["OPEN", "PENDING_CUSTOMER", "CLOSED"]
CASES_B = ["OPEN"]
AGENTS_A = [("active", True, "Linux"), ("active", False, "Windows"), ("disconnected", False, "Linux")]  # (wazuh status, critical, os)
REPORTS = {"A": 2, "B": 1}  # completed customer reports per customer (keys: CUST_A / CUST_B below)
AGENTS_B = [("active", False, "Linux")]
OFFLINE_STATUSES = ("disconnected", "never_connected")

# The latest report of the first alert of A: one fenced block in a language the portal's
# highlighter carries (powershell) and one it does not (python), which must fall back
# to plain text instead of breaking the whole report.
REPORT_MARKDOWN = """## Findings

```powershell
Get-Process -Name e2e-highlight
```

```python
print("e2e-fallback")
```
"""

# Noon UTC: an alert's calendar day is the same in every timezone a browser test runs in.
NOW = datetime.datetime(2026, 9, 1, 12, 0, 0)


def alert_name(code: str, i: int) -> str:
    return f"{code} alert {i}"


def alert_time(days_before: int, minute: int) -> datetime.datetime:
    return NOW - datetime.timedelta(days=days_before) + datetime.timedelta(minutes=minute)


def alert_rows(side: str) -> list:
    """The alerts of customer A or B as the list shows them, for tests to filter."""
    code, rows = (CUST_A, ALERT_ROWS_A) if side == "A" else (CUST_B, ALERT_ROWS_B)
    return [
        {
            "name": alert_name(code, i),
            "status": status,
            "source": source,
            "day": (NOW - datetime.timedelta(days=days_before)).date().isoformat(),
            "tags": tags,
            "assets": ALERT_ASSETS.get((side, i), []),
        }
        for i, (status, source, days_before, tags) in enumerate(rows)
    ]


# SLA clocks of A's alerts (#1187), opened day by day over the last week so the SLA
# page's default 30-day window holds them all: (acknowledged after, resolved after).
# Alert 1 is acknowledged late; the closed alert 5 is resolved on time; the rest are
# still open with their resolve target ten days out, so they have no outcome yet.
SLA_ACK_MINUTES = 60
SLA_ALERTS_A = [(10, None), (120, None), (15, None), (5, None), (20, None), (5, 180)]


def status_counts(statuses):
    return {
        "total": len(statuses),
        "open": statuses.count("OPEN"),
        "in_progress": statuses.count("IN_PROGRESS"),
        "closed": statuses.count("CLOSED"),
        "pending_customer": statuses.count("PENDING_CUSTOMER"),
    }


def sla_expectations() -> dict:
    """What the portal's SLA page must show for A, derived from the seed above."""
    acked_late = sum(ack > SLA_ACK_MINUTES for ack, _ in SLA_ALERTS_A)
    open_statuses = [status for status in ALERTS_A if status != "CLOSED"]
    open_cases = [status for status in CASES_A if status != "CLOSED"]
    return {
        "alerts_opened": len(SLA_ALERTS_A),
        "ack_met": len(SLA_ALERTS_A) - acked_late,
        "ack_breached": acked_late,
        "ack_rate": round((len(SLA_ALERTS_A) - acked_late) * 100 / len(SLA_ALERTS_A), 1),
        "resolve_rate": 100.0,
        "open_alerts": len(open_statuses),
        "open_cases": len(open_cases),
        "waiting_on_you": open_statuses.count("PENDING_CUSTOMER") + open_cases.count("PENDING_CUSTOMER"),
    }


async def cleanup(s):
    codes = [CUST_A, CUST_B]
    alert_ids = select(Alert.id).where(Alert.customer_code.in_(codes))
    case_ids = select(Case.id).where(Case.customer_code.in_(codes))
    await s.execute(delete(AiAnalystReport).where(AiAnalystReport.customer_code.in_(codes)))
    await s.execute(delete(AiAnalystJob).where(AiAnalystJob.customer_code.in_(codes)))
    await s.execute(delete(CustomerPortalAiReportSettings).where(CustomerPortalAiReportSettings.customer_code.in_(codes)))
    # Analyses the portal user asked for (#1215): they hold a foreign key to the customer.
    await s.execute(delete(CustomerPortalAiRequest).where(CustomerPortalAiRequest.customer_code.in_(codes)))
    await s.execute(delete(CustomerPortalSlaSettings).where(CustomerPortalSlaSettings.customer_code.in_(codes)))
    await s.execute(delete(CustomerPortalActivitySettings).where(CustomerPortalActivitySettings.customer_code.in_(codes)))
    await s.execute(delete(CustomerPortalExposureSettings).where(CustomerPortalExposureSettings.customer_code.in_(codes)))
    await s.execute(delete(CustomerPortalAuditSettings).where(CustomerPortalAuditSettings.customer_code.in_(codes)))
    # The customers' portal languages (#1310): a foreign key to the customer.
    await s.execute(delete(CustomerPortalLanguageSettings).where(CustomerPortalLanguageSettings.customer_code.in_(codes)))
    # Questions to the SOC (#1305) and their switch: foreign keys to the customer, its alerts and cases.
    await s.execute(delete(CustomerPortalSocRequest).where(CustomerPortalSocRequest.customer_code.in_(codes)))
    await s.execute(delete(CustomerPortalSocRequestSettings).where(CustomerPortalSocRequestSettings.customer_code.in_(codes)))
    await s.execute(delete(AlertSlaTracking).where(AlertSlaTracking.alert_id.in_(alert_ids)))
    await s.execute(delete(CaseSlaTracking).where(CaseSlaTracking.case_id.in_(case_ids)))
    await s.execute(delete(CustomerPortalBranding).where(CustomerPortalBranding.customer_code.in_(codes)))
    await s.execute(delete(IncidentManagementCustomerReport).where(IncidentManagementCustomerReport.customer_code.in_(codes)))
    await s.execute(delete(CaseAlertLink).where(CaseAlertLink.case_id.in_(case_ids)))
    # Cases the browser specs create through the API (alert-cases.cy.ts) also get
    # timeline events, and could get comments, tasks or files.
    for child in (CaseEvent, CaseComment, CaseTask, CaseDataStore):
        await s.execute(delete(child).where(child.case_id.in_(case_ids)))
    await s.execute(delete(Case).where(Case.customer_code.in_(codes)))
    await s.execute(delete(Asset).where(Asset.alert_linked.in_(alert_ids)))
    await s.execute(delete(AlertToTag).where(AlertToTag.alert_id.in_(alert_ids)))
    # Our tags, with any tag-access rule a test pinned to them (alert_filters_e2e.py).
    tag_ids = select(AlertTag.id).where(AlertTag.tag.in_(ALERT_TAGS))
    await s.execute(delete(AlertToTag).where(AlertToTag.tag_id.in_(tag_ids)))
    await s.execute(delete(UserTagAccess).where(UserTagAccess.tag_id.in_(tag_ids)))
    await s.execute(delete(RoleTagAccess).where(RoleTagAccess.tag_id.in_(tag_ids)))
    await s.execute(delete(AlertTag).where(AlertTag.tag.in_(ALERT_TAGS)))
    # sla.cy.ts replies to the waiting alert, which leaves a comment on it.
    await s.execute(delete(Comment).where(Comment.alert_id.in_(alert_ids)))
    # IOCs the Threat Intel tests put on these alerts (#1318: "e2e_…ioc" descriptions), and their links.
    await s.execute(delete(AlertToIoC).where(AlertToIoC.alert_id.in_(alert_ids)))
    await s.execute(delete(IoC).where(IoC.description.like("e2e\\_%ioc")))
    await s.execute(delete(Alert).where(Alert.customer_code.in_(codes)))
    await s.execute(delete(AlertContext).where(AlertContext.source == CONTEXT_SOURCE))
    await s.execute(delete(Agents).where(Agents.customer_code.in_(codes)))
    # Event search's sources (event_search_e2e.py): a foreign key to the customer.
    await s.execute(delete(EventSources).where(EventSources.customer_code.in_(codes)))
    for username in (PORTAL_USER, ADMIN):
        user = (await s.execute(select(User).where(User.username == username))).scalars().first()
        if user:
            await s.execute(delete(UserCustomerAccess).where(UserCustomerAccess.user_id == user.id))
            await s.delete(user)
    # The analyst frontend's Playwright seed borrows existing customers when licensing
    # caps creation, and assigns its own analyst to them: drop every access row on our
    # customers, not only our users', or the delete below fails on the foreign key.
    await s.execute(delete(UserCustomerAccess).where(UserCustomerAccess.customer_code.in_(codes)))
    await s.execute(delete(Customers).where(Customers.customer_code.in_(codes)))
    await s.commit()


async def seed(quiet: bool = False) -> dict:
    # expire_on_commit=False: the seed reads ids of rows it just committed, and an
    # expired attribute would trigger a synchronous refresh (MissingGreenlet).
    async with AsyncSession(async_engine, expire_on_commit=False) as s:
        for role_id, name in [(1, "admin"), (2, "analyst"), (3, "scheduler"), (4, "customer_user")]:
            if not (await s.execute(select(Role).where(Role.id == role_id))).scalars().first():
                s.add(Role(id=role_id, name=name, description=name))
        await s.commit()
        await cleanup(s)

        # Contact names are nullable in the table but required by GET /customers, so a
        # customer without them breaks that list for everyone, including the analyst
        # frontend's Playwright seed when it runs against this same database.
        for code in (CUST_A, CUST_B):
            s.add(
                Customers(
                    customer_code=code,
                    customer_name=CUSTOMER_NAMES[code],
                    contact_first_name="E2E",
                    contact_last_name=code,
                    customer_type="MSSP",
                    logo_file="",
                ),
            )
        context = AlertContext(source=CONTEXT_SOURCE, context={})
        s.add(context)
        await s.commit()

        tags = {name: AlertTag(tag=name) for name in ALERT_TAGS}
        s.add_all(tags.values())
        alerts = {}
        minute = 0
        for code, rows in ((CUST_A, ALERT_ROWS_A), (CUST_B, ALERT_ROWS_B)):
            for i, (status, source, days_before, _) in enumerate(rows):
                minute += 1
                alert = Alert(
                    alert_name=alert_name(code, i),
                    alert_description=f"{alert_name(code, i)} description" if i % 2 else alert_name(code, i),
                    status=status,
                    alert_creation_time=alert_time(days_before, minute),
                    customer_code=code,
                    source=source,
                )
                s.add(alert)
                alerts[(code, i)] = alert
        await s.commit()
        for code, rows in ((CUST_A, ALERT_ROWS_A), (CUST_B, ALERT_ROWS_B)):
            for i, (_, _, _, alert_tags) in enumerate(rows):
                for name in alert_tags:
                    s.add(AlertToTag(alert_id=alerts[(code, i)].id, tag_id=tags[name].id))

        for (side, i), names in ALERT_ASSETS.items():
            code = CUST_A if side == "A" else CUST_B
            for name in names:
                s.add(
                    Asset(
                        alert_linked=alerts[(code, i)].id,
                        asset_name=name,
                        alert_context_id=context.id,
                        customer_code=code,
                        index_name="e2e",
                        index_id=f"{code}-{i}-{name}",
                    ),
                )

        cases = {}
        for code, statuses in ((CUST_A, CASES_A), (CUST_B, CASES_B)):
            for i, status in enumerate(statuses):
                case = Case(
                    case_name=f"{code} case {i}",
                    case_description=f"{code} case {i}",
                    case_status=status,
                    case_creation_time=NOW + datetime.timedelta(hours=i),
                    customer_code=code,
                    assigned_to="analyst1" if i == 0 else None,
                )
                s.add(case)
                cases[(code, i)] = case
        await s.commit()
        # The first case of A links two alerts, so its row reads "2 alerts".
        for i in (0, 1):
            s.add(CaseAlertLink(case_id=cases[(CUST_A, 0)].id, alert_id=alerts[(CUST_A, i)].id))
        # B's case holds the alert that names A's agent host (see AGENT_HOST_A0).
        s.add(CaseAlertLink(case_id=cases[(CUST_B, 0)].id, alert_id=alerts[(CUST_B, 0)].id))

        for code, agents in ((CUST_A, AGENTS_A), (CUST_B, AGENTS_B)):
            for i, (wazuh_status, critical, os_name) in enumerate(agents):
                s.add(
                    Agents(
                        agent_id=f"e2e-ov-{code}-{i}",
                        ip_address=f"10.9.0.{i}",
                        os=os_name,
                        hostname=f"ov-{code}-{i}",
                        label=f"ov-{code}-{i}",
                        critical_asset=critical,
                        criticality="Critical" if critical else None,
                        customer_code=code,
                        quarantined=False,
                        velociraptor_id="",
                        velociraptor_org="root",
                        wazuh_last_seen=NOW,
                        velociraptor_last_seen=NOW,
                        wazuh_agent_version="4.x",
                        velociraptor_agent_version="0.7",
                        wazuh_agent_status=wazuh_status,
                    ),
                )

        # AI: alert A0 has two reports (only the latest, High, counts), A1 one; B0 one.
        for n, (code, i, severity) in enumerate(
            [(CUST_A, 0, "Low"), (CUST_A, 0, "High"), (CUST_A, 1, "Medium"), (CUST_B, 0, "Critical")],
        ):
            job_id = f"e2e-ov-job-{n}"
            # Distinct job times: the portal shows an alert's latest job, and a tie would pick either.
            s.add(
                AiAnalystJob(
                    id=job_id,
                    alert_id=alerts[(code, i)].id,
                    customer_code=code,
                    status="completed",
                    triggered_by="manual",
                    created_at=NOW + datetime.timedelta(days=1, minutes=n),
                ),
            )
            await s.flush()
            s.add(
                AiAnalystReport(
                    job_id=job_id,
                    alert_id=alerts[(code, i)].id,
                    customer_code=code,
                    severity_assessment=severity,
                    summary=f"{severity} finding",
                    report_markdown=REPORT_MARKDOWN if severity == "High" else None,
                    created_at=NOW + datetime.timedelta(days=1, minutes=n),
                ),
            )
        for code in (CUST_A, CUST_B):
            s.add(CustomerPortalAiReportSettings(customer_code=code, enabled=True))

        # SLA (#1187): the page is on for A only, and A's items carry live clocks.
        s.add(CustomerPortalSlaSettings(customer_code=CUST_A, enabled=True))
        # Activity (#1284): the page is on for A only, counted from the same clocks.
        s.add(CustomerPortalActivitySettings(customer_code=CUST_A, enabled=True))
        # Exposure (#1289): the page is on for A only; its data comes from Wazuh, which tests replace.
        s.add(CustomerPortalExposureSettings(customer_code=CUST_A, enabled=True))
        today = datetime.datetime.utcnow().replace(microsecond=0)
        for i, (ack_after, resolved_after) in enumerate(SLA_ALERTS_A):
            opened = today - datetime.timedelta(days=len(SLA_ALERTS_A) - i)
            waiting = ALERTS_A[i] == "PENDING_CUSTOMER"
            s.add(
                AlertSlaTracking(
                    alert_id=alerts[(CUST_A, i)].id,
                    severity="High",
                    opened_at=opened,
                    tracked=True,
                    ack_due_at=opened + datetime.timedelta(minutes=SLA_ACK_MINUTES),
                    resolve_due_at=opened + datetime.timedelta(minutes=180 if resolved_after else 10 * 24 * 60),
                    first_ack_at=opened + datetime.timedelta(minutes=ack_after),
                    first_ack_by="analyst1",
                    first_ack_action="assigned",
                    resolved_at=opened + datetime.timedelta(minutes=resolved_after) if resolved_after else None,
                    resolved_by="analyst1" if resolved_after else None,
                    paused_at=opened + datetime.timedelta(hours=2) if waiting else None,
                    updated_at=today,
                ),
            )
        for i, status in enumerate(CASES_A):
            opened = today - datetime.timedelta(days=2, hours=i)
            s.add(
                CaseSlaTracking(
                    case_id=cases[(CUST_A, i)].id,
                    severity="High",
                    opened_at=opened,
                    tracked=True,
                    ack_due_at=opened + datetime.timedelta(hours=1),
                    resolve_due_at=opened + datetime.timedelta(days=10),
                    first_ack_at=opened + datetime.timedelta(minutes=10),
                    first_ack_by="analyst1",
                    resolved_at=opened + datetime.timedelta(days=1) if status == "CLOSED" else None,
                    paused_at=opened + datetime.timedelta(hours=1) if status == "PENDING_CUSTOMER" else None,
                    updated_at=today,
                ),
            )

        password = AuthHandler().get_password_hash(PASSWORD)
        s.add(User(username=PORTAL_USER, password=password, email=f"{PORTAL_USER}@e2e.example", role_id=4))
        s.add(User(username=ADMIN, password=password, email=f"{ADMIN}@e2e.example", role_id=1))
        await s.commit()
        portal = (await s.execute(select(User).where(User.username == PORTAL_USER))).scalars().first()
        s.add(UserCustomerAccess(user_id=portal.id, customer_code=CUST_A))
        for code, count in ((CUST_A, REPORTS["A"]), (CUST_B, REPORTS["B"])):
            for i in range(count):
                s.add(
                    IncidentManagementCustomerReport(
                        report_name=f"{code} report {i}",
                        customer_code=code,
                        object_key=f"{code}/e2e-{i}.pdf",
                        file_name=f"e2e-{i}.pdf",
                        generated_at=NOW + datetime.timedelta(hours=i),
                        generated_by=portal.id,
                        generated_by_role="customer_user",
                        date_from=NOW - datetime.timedelta(days=30),
                        date_to=NOW,
                        status="completed",
                    ),
                )
        await s.commit()
        if not quiet:
            print(
                f"seed: {CUST_A} and {CUST_B} with alerts, tags, assets, cases, agents, AI reports, SLA clocks, Activity, Exposure; '{PORTAL_USER}' assigned to {CUST_A}",
            )
        return {
            "portal_user_id": portal.id,
            "ai_alert_id": alerts[(CUST_A, 0)].id,
            # An open alert of A no AI analysis ever ran on, for the portal request (#1215).
            "fresh_alert_id": alerts[(CUST_A, 2)].id,
            # Another open alert of A with no AI analysis, for an investigation a test runs itself (#1273).
            "ai_idle_alert_id": alerts[(CUST_A, 3)].id,
            # An alert of A in A's first case, which is open: "Ask the SOC" offers that case (#1305).
            "cased_alert_id": alerts[(CUST_A, 1)].id,
            # A's first agent (#1256): its case is A's first, never B's on the same host name.
            "agent_a0": {"agent_id": f"e2e-ov-{CUST_A}-0", "hostname": AGENT_HOST_A0, "case_id": cases[(CUST_A, 0)].id},
            "agent_b0_id": f"e2e-ov-{CUST_B}-0",
            "foreign_case_id": cases[(CUST_B, 0)].id,
            # The alert and case of A the SOC is waiting on the customer for (#1187).
            "waiting_alert_id": alerts[(CUST_A, ALERTS_A.index("PENDING_CUSTOMER"))].id,
            "waiting_case_id": cases[(CUST_A, CASES_A.index("PENDING_CUSTOMER"))].id,
        }


def fixture() -> dict:
    """What the tests need to know about the seed, as JSON-friendly data."""
    return {
        "customers": {"a": CUST_A, "b": CUST_B},
        "customer_names": {"a": CUSTOMER_NAMES[CUST_A], "b": CUSTOMER_NAMES[CUST_B]},
        "portal_user": PORTAL_USER,
        "admin": ADMIN,
        "password": PASSWORD,
        "alerts": {"a": status_counts(ALERTS_A), "b": status_counts(ALERTS_B)},
        "alert_rows": {"a": alert_rows("A"), "b": alert_rows("B")},
        "alert_tags": {"phishing": TAG_PHISHING, "vip": TAG_VIP},
        "cases": {"a": status_counts(CASES_A), "b": status_counts(CASES_B)},
        "agents_a": {
            "total": len(AGENTS_A),
            "online": sum(status == "active" for status, _, _ in AGENTS_A),
            "critical": sum(critical for _, critical, _ in AGENTS_A),
            "offline": sum(status in OFFLINE_STATUSES for status, _, _ in AGENTS_A),
            "statuses": sorted({status for status, _, _ in AGENTS_A}),
            "os_list": sorted({os_name for _, _, os_name in AGENTS_A}),
        },
        "ai_a": {"total_reports": 2, "severity_counts": {"High": 1, "Medium": 1}},
        "reports": {"a": REPORTS["A"], "b": REPORTS["B"]},
        "sla_a": sla_expectations(),
        # The Overview's trend (#1273) counts the clocks above: every one inside the last 7 days.
        "trend_a": {
            "alerts_opened": len(SLA_ALERTS_A),
            "alerts_closed": sum(1 for _, resolved_after in SLA_ALERTS_A if resolved_after),
            "cases_opened": len(CASES_A),
            "cases_closed": CASES_A.count("CLOSED"),
            # All of them opened inside the window: what is still open is opened − closed.
            "alerts_open": len(SLA_ALERTS_A) - sum(1 for _, resolved_after in SLA_ALERTS_A if resolved_after),
            "cases_open": len(CASES_A) - CASES_A.count("CLOSED"),
        },
    }


async def _main(command: str) -> None:
    # This deletes and recreates rows: refuse anything but the throwaway instance unless asked.
    if not os.environ["MYSQL_URL"].endswith(":13306") and os.environ.get("E2E_ALLOW_ANY_DB") != "1":
        raise SystemExit(f"Refusing to seed {os.environ['MYSQL_URL']}: not the e2e MySQL on :13306 (set E2E_ALLOW_ANY_DB=1 to override).")
    if command == "seed":
        ids = await seed(quiet=True)
        print(json.dumps({**fixture(), **ids}))
    elif command == "cleanup":
        async with AsyncSession(async_engine) as s:
            await cleanup(s)
    else:
        raise SystemExit(f"unknown command {command!r}: use 'seed' or 'cleanup'")
    await async_engine.dispose()


if __name__ == "__main__":
    asyncio.run(_main(sys.argv[1] if len(sys.argv) > 1 else "seed"))
