# Customer Portal browser tests (Cypress)

They drive the real portal in a real browser against a **real backend and a real
MySQL**, seeded with known rows. Nothing below the UI is mocked; one spec edits a single
field of a real response to show a failed section.

## What they cover

| Spec | What it pins |
|---|---|
| `overview.cy.ts` | The Overview loads with **one** request (`/customer_portal/overview`) instead of the four it replaced, shows the seeded posture, recent alerts/cases and AI findings of the user's customer only, and a failing section does not blank the others. |
| `overview-trend.cy.ts` | #1273 — the Overview's trend, a request of its own: what is still open now, the period's Net, and the seeded alerts and cases opened and closed (counted by the real backend from the SLA clocks), a sparkline on the alerts and cases cells, the 7/30-day period in the URL (kept on reload, default dropped), a failure contained to the panel with a retry, no horizontal scroll on a phone. |
| `status-cards.cy.ts` | The Total / Open / In progress / Waiting on you / Closed cards on the Alerts and Cases pages show the seeded counts (now from one grouped query per page). |
| `agents.cy.ts` | #1185 — the agents list loads one page from `/customer_portal/agents` (never the whole fleet), with server-side cards, status filter, a search sent once the user stops typing, and a CSV export of every filtered agent. |
| `agent-tabs.cy.ts` | #1256 — an agent's Vulnerabilities, SCA and Cases tabs: each loads when first opened. Vulnerabilities are counted per severity, worst first, filtered, searched, paged and exported (the CSV saved under the severity on screen). SCA lists the worst policy first and opens its checks failed first, with what to do about them and the policy's export. Cases are the agent's own customer's only, never another tenant's on the same host name. A tab that fails says so. Wazuh's answers come from `support/agent-findings.ts`, since the e2e backend has no Wazuh. |
| `event-search.cy.ts` | #1258 — event search's saved queries (saved under a name, found from another device — a fresh browser and login — and run again from the list; the same name updates, a deleted one is gone; a source removed since says so), recent searches (newest first, once each, clearable), the CSV export (the loaded events in the columns on screen, ISO UTC times, "load more" when some are left) the column picker (per source, kept across a reload, used by the export, back to the SOC's layout) and column templates (saved from the Columns dialog, previewed (every column, header and field) and switched from the Layout menu, found from another device, deleted from the Layout menu and from the dialog, each time only once confirmed). The memory is the real backend's, emptied before each test through the API (`support/event-search.ts:resetEventSearchMemory`); the indexer's answers come from the same file, since the e2e backend has none. The tenancy of these routes is `backend/tests/e2e/event_search_e2e.py`. |
| `alerts-list.cy.ts` | #1185 — the alerts list loads with one request, reacts to a filter within 250 ms (the old 400 ms debounce fails this), and the asset filter searches the server instead of downloading every asset name. Only the latest load counts: a slower, superseded filter never lands and the spinner stops (#1192). |
| `alert-filters.cy.ts` | #1245 — the alerts list's combined filters (title, status, source, asset, tags, creation dates) all in the URL: a shared link opens the same list with the controls filled in, a reload and the back button from an alert's page keep it, the status cards set the status and keep the rest, an empty result offers to clear, and an unreadable link shows the unfiltered list. Expectations come from the seed's `alert_rows`. Match the list's request with `support/alerts.ts:alertsListRequest`: a glob such as `alerts/filter?*` also matches `alerts/filter-options`. |
| `reports.cy.ts` | #1263 — a report generated for real (wkhtmltopdf, stored in the e2e MinIO): the user leaves the page, the "Report ready" notification arrives there, learnt from the light status poll (the list is never read again once off the page), and its **Download** closes the toast, lands on the Reports page and saves the PDF, then tidies the URL; the bell keeps the way to the file. Following a report survives a reload, a failure reads plainly, and a running report says for how long (those three states edited at the network layer). |
| `ai-report.cy.ts` | #1185 — the Markdown renderer loads only when the full AI report opens; bundled languages are highlighted, others fall back to plain text instead of breaking the report. |
| `ai-request.cy.ts` | #1215 — "Run AI analysis" on an alert's AI Report tab: offered only once the SOC allows it, confirmed before it is sent, the backend's refusal shown when the AI analyst cannot start, an accepted request followed in the tab, and a finished analysis offered again. A running investigation reads "Analysing · <1 min", and "Failed" once it fails (#1273). |
| `ask-soc.cy.ts` | #1305 — "Ask the SOC" on an alert or case is offered only while the SOC allows it for the customer; a question is checked before it is sent, becomes a comment signed by the user on the alert itself, on the alert's open case (also listed on the case, as asked from the alert) or on a case made from the alert, a second one within 10 minutes shows the backend's refusal, a SOC comment marks it answered, and asking about a case the SOC waits on hands it back. |
| `cases-list.cy.ts` | #1185 — the cases list loads with one request and reacts to a filter within 250 ms. |
| `customer-filter.cy.ts` | #1185 — picking a customer in the global filter reloads the alerts, cases and agents lists and cards once, for that customer; changing a selection already set is covered too (the case a shallow watcher would miss if the store ever mutated its array in place). The alerts list's own filters and the global filter narrow together (#1245). |
| `customer-names.cy.ts` | #1243 — customers by name with the code beside it (global filter, found by name or code; Overview scope; alert; profile), the case/report/event-search forms seeded by one rule, and the list read live from `/customer_portal/me` rather than the token. |
| `navigation-abort.cy.ts` | Leaving a page aborts its in-flight reads (Overview → Alerts → Cases leaves only the Cases calls alive), while the page landed on, branding and a query-string change on the same page are left alone. |
| `alert-cases.cy.ts` | #1192 — an alert's Linked Cases tab: create a case from the alert, unlink it (the confirm closes at once, before the answer) and link it back. |
| `live-changes.cy.ts` | What an operator changes in CoPilot reaches the portal on the next page load: customer assignments, the AI report switch, branding (save, second save, removal). |
| `exposure.cy.ts` | #1289, #1424 — the Exposure page is offered only while the SOC publishes it for the customer (menu entry and the page's own "not available" answer, from the real backend). Vulnerabilities: distinct CVEs counted per severity, filtered, searched once the typing stops and paged, all in the URL and kept on reload; sorted by CVSS, EPSS or agents and filtered by the agents' criticality, which a CVE's drawer follows, saying how many agents have none and offering to include them; a CVE opens with its agents, each a link to that agent's vulnerabilities searched for it; the CSV export asks for the filter on screen and warns when cut. Compliance: the weakest policy first, agents Wazuh could not answer for said, a policy's agents each a link to that agent's SCA on it. Without a Wazuh (real backend) it says so with a retry and shows no count. No horizontal scroll on a phone. Wazuh's answers come from `support/exposure.ts`. |
| `sla.cy.ts` | #1187 — the Service Levels page is offered only while the SOC publishes it for the customer, shows the seeded compliance, response times, open items and targets of the user's customer (never an analyst's name), links "waiting on you" to the filtered list, and a reply to a waiting alert hands it back. |
| `activity.cy.ts` | #1284 — the Activity page is offered only while the SOC publishes it for the customer, counts the seeded alerts (by source, tag and asset, derived from `alert_rows`) and cases of the user's customer only, and a click on a slice lists exactly the alerts it counted (the source, or one detection by its exact name, plus the "Reached the SOC" window as a removable chip); the range lives in the URL; no horizontal scroll on a phone. |
| `brand-theme.cy.ts` | #1278 — the brand color as the interface's primary, chosen in CoPilot: off, the login page keeps the default theme; on, its Sign in button and the `--primary-color` take the global color; signed in, the customer's own choice wins (on with its color, or off while the global choice is on) and a logout drops it; in dark mode a dark brand color is lightened until it stands out, with readable text on it; "Waiting on you" keeps its own colour under a brand color. |
| `portal-notifications.cy.ts` | #1282 — with the customer's notifications on, a user's choices in Profile → Notifications are saved and kept; the SOC asking them for a reply reaches the bell (opening it marks it read and lands on the alert) and their inbox, through the SMTP sink `cypress.config.ts` runs (`scripts/e2e.sh` points the backend's SMTP at it, `E2E_SMTP_PORT`); turned off, the profile tab goes and the bell is the session's own list again. |
| `theme-switch.cy.ts` | #1192 — the toolbar theme switch flips between light and dark. |
| `profile.cy.ts` | #1192 — the profile page shows the user and both tabs; the never-shown image editor is gone. |
| `password-change.cy.ts` | #1277 — an account the SOC creates signs in to the password change and nothing else (any page leads there, keeping where it was going; the API answers 403 with `X-Password-Change-Required`), refusals keep the user there, the change continues to the destination for good, signing out is the only other way, and an admin reset holds a signed-in user again at their next request. |
| `users.cy.ts` | #1296 — a portal user the SOC made a customer admin finds Users in the avatar menu, sees their customer's portal users (their own account and other admins not theirs to manage, and says why), invites a colleague whose temporary password is emailed (to the SMTP sink), and disables a colleague: the colleague's open session ends on a sign-in page that says the account was disabled, their sign-in is refused, and enabling them restores it; a plain portal user has no Users and the page says it isn't theirs; no horizontal scroll on a phone. |
| `audit-log.cy.ts` | #1298 — the SOC makes the seeded portal user a customer admin and turns the Audit Log on: they find it in the avatar menu and read what happened in their tenant, their own sign-in and comment by name, the SOC's status change as "SOC" (never the admin's name, no address) and never the comment's text; the target opens the alert in its modal, whose header leads to its page; the category filter lives in the URL and the CSV export is the filtered log; turned off, the menu entry goes and the page says it isn't theirs. |
| `languages.cy.ts` | #1310 — with only English enabled the portal is English and offers no choice, whatever the browser's language; once the SOC enables another language for the customer, the browser's language is used until the user picks; a pick from the avatar menu turns the portal to it (`<html lang>`, the confirmation in that language) and is kept across a reload and on another device, Profile → Settings switches back; a picked language the SOC turns off falls back to English, and turned on again the pick is back. Expected texts are read from the locale files. |
| `read-only.cy.ts` | #1312 — the SOC makes the seeded portal user read-only on customer A: the Profile and the avatar say so; an alert the SOC waits on has no Reply, no Ask the SOC, a disabled status and no comment box; a case has no unlink or upload; there is no Create case nor Generate report; a status change sent anyway is refused by the server with the fixed text; turned off, every control is back. A customer admin invites a colleague read-only from the Users page and allows them changes later. |
| `ioc-enrichment.cy.ts` | #1318 — Threat Intel on an alert's IOCs, with VirusTotal and OpenCTI replaced by a fake on localhost (`cypress.config.ts`, port `E2E_TI_PORT`, 2527; `backend/tests/e2e/portal_threat_intel_seed.py` points the connectors at it and puts three IOCs on an alert of A): opening the IOCs asks no source; Check asks VirusTotal by GET and OpenCTI once, with the connectors' key, and shows the verdict, each source's line and the details, never the TLP:RED report; a private address is never sent and offers no Check; an unknown domain reads Not found; the next visit shows the kept answer and asks nothing; with the customer's switch off there is no Threat Intel. |

The same seed drives the API-level test `backend/tests/e2e/customer_portal_overview_e2e.py`,
which additionally checks field-by-field parity and the SQL statement budget.

## Running them

```bash
# once: the disposable e2e MySQL (never the one in .env)
docker run -d --name copilot-e2e-mysql -p 13306:3306 \
  -e MYSQL_ROOT_PASSWORD=e2eroot -e MYSQL_DATABASE=copilot \
  -e MYSQL_USER=copilot -e MYSQL_PASSWORD=e2epass mysql:8.4.13 --restrict-fk-on-non-standard-key=OFF

# once: the disposable e2e MinIO (never the one in .env), where generated reports go
docker run -d --name copilot-e2e-minio -p 127.0.0.1:19000:9000 \
  -e MINIO_ROOT_USER=e2eminio -e MINIO_ROOT_PASSWORD=e2eminio-secret \
  minio/minio:RELEASE.2024-09-13T20-26-02Z server /data

# from customer-portal/
pnpm test:e2e        # headless
pnpm test:e2e:open   # Cypress UI
```

`scripts/e2e.sh` applies the migrations, starts the backend on `:5101` (without its
lifespan: no scheduler, MinIO or connector sync) and a portal dev server on `:3101`, runs
Cypress, then stops both. The backend log goes to a temp file whose path is printed when
a run fails. Ports, database, storage and Python are overridable with `E2E_API_PORT`,
`E2E_WEB_PORT`, `E2E_MYSQL_URL`, `E2E_MINIO_URL`, `E2E_PYTHON`, … — deliberately not
`MYSQL_*` / `MINIO_*`, so a shell pointed at a real CoPilot cannot be seeded by accident and
a generated report never lands in a real bucket. Without the e2e MinIO the script warns and
only `reports.cy.ts` fails. The seed itself also refuses any
database that is not on port 13306 unless `E2E_ALLOW_ANY_DB=1`.

Selectors are `data-testid` attributes on the components, never CSS classes or copy.
