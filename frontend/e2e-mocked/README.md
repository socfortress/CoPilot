# Mocked browser specs

Real app, real browser, stubbed backend.

The sibling suite in [`../e2e/`](../e2e/README.md) is about **tenancy** — what the server
refuses to send — so it insists on a live CoPilot and a live MySQL and seeds them before
it starts. Mocking there would happily "prove" a fix that does not exist.

These specs are the other kind: defects that live entirely in the browser. A link built
without a query parameter. A form that opens unfilled. The backend is scenery, and
pinning it at the network layer is what makes the scenario reproducible — the customer,
the alert, the asset and the event sources never move, so a failure means the app behaved
differently, not that the data did.

Everything above that line is real: the real Vue app, the real router, the real stores,
the real components, in a real Chromium.

```bash
pnpm test:e2e:mocked            # needs nothing running
pnpm test:e2e:mocked --headed   # watch it
pnpm exec playwright show-report
```

Vite is started by `playwright.mocked.config.ts` on port **5273** — a port of its own, so
an ordinary `pnpm dev` on 5173 is never reused (it proxies `/api` to whatever
`VITE_API_URL` said when *it* started, which is a confusing way to fail).

## What's here

| Spec | Issue |
|---|---|
| `event-search-source-prefill.spec.ts` | [#1124](https://github.com/socfortress/CoPilot/issues/1124) — "View in Event Search" does not carry the alert's source |
| `event-search-multi-source.spec.ts` | [#1356](https://github.com/socfortress/CoPilot/issues/1356) — Event Search across several sources: a link naming two sources searches them together (one request, each event tagged with its source and linked under it, the indexer's warnings shown), Load More continues the same search, sources picked by hand are searched together, a field typed differently across them is called out once the query names it, and sources with different time fields are refused before anything is sent. `E2E_SHOTS=<dir>` saves a screenshot of each state |
| `agent-velociraptor-id.spec.ts` | [#1217](https://github.com/socfortress/CoPilot/issues/1217) — saving an agent's Velociraptor ID ends on the edit icon with a success message, even when the spinner icon downloads slower than the save; a refused save says why |
| `agent-asset-context.spec.ts` | [#1410](https://github.com/socfortress/CoPilot/issues/1410) — an agent's asset context: the agent page sets the criticality (Not set apart from Low, the agent's customer named) and records the role from Customer Knowledge's suggestions, the hosted services, owner, business unit, notes and a tag, reading back what it saved; the agent list filters on the server by criticality (Not set included), role and tag, shows each card's role and tags, and sorts the most critical first; an alert shows its asset's criticality, role and tags and links the agent |
| `agent-delete-shared-id.spec.ts` | [#1414](https://github.com/socfortress/CoPilot/issues/1414) — two customers' agents with one Wazuh id (#001) on the agent list: selecting one selects only that one, the bulk delete sends it by its id, customer and host name (the body asserted) and the results name its host and customer; a card's Delete sends its customer and host name in the query, and the list reads back without that agent only |
| `alert-priority.spec.ts` | [#1412](https://github.com/socfortress/CoPilot/issues/1412) — an alert's priority from its severity and its agents' criticality: the alert list shows each priority before the severity (raised or lowered marked, the reason on hover), sorts by it on request (P1 first, newest first within each; the request asserted) and filters by it from the URL (`?priority=P3`, kept there); the alert page gives the reason beside the priority, and the asset card marks the asset that decided it |
| `ai-report-settings.spec.ts` | [#1215](https://github.com/socfortress/CoPilot/issues/1215) — an admin lets a customer's portal users request AI analyses and sets their daily limit; an analyst cannot |
| `customer-admins.spec.ts` | [#1296](https://github.com/socfortress/CoPilot/issues/1296) — on a customer's Security tab an admin makes a portal user a customer admin and disables and enables an account, each only once confirmed; a SOC user gets neither action. [#1312](https://github.com/socfortress/CoPilot/issues/1312) — makes a portal user read-only once confirmed (tagged Read-only, and then never offered the customer admin role) and allows them changes again |
| `responder-role.spec.ts` | [#1219](https://github.com/socfortress/CoPilot/issues/1219) — a responder is offered CoPilot Actions and the Command / Quarantine tabs and still no administration, an analyst is offered neither; an admin making someone a responder must pick their customers in the same step, sees a legacy analyst without customers flagged, and is offered no customer assignment for an admin |
| `uba-pages.spec.ts` | An incident alert raised by UBA links the UBA alert and entity pages, which link each other; back retraces them |
| `talon-v2-chat.spec.ts` | Talon v2 chat (talon-analyst M5-5): with the setting on, the AI Analyst chat tab lists threads with their customer, reads a thread's history back (a tool row, the approval card), streams a turn (the golden `v2_tool` stream), starts a general thread from the picker, says "waiting for a decision" on a 409 and locks a thread whose customer was removed; with it off, the v1 chat |
| `talon-v2-approvals.spec.ts` | Talon v2 chat action proposals (talon-analyst M5-11): a streamed turn proposes an alert status change, its card reads CoPilot's record (not the stream's arguments), the composer waits for the decision, the Approvals tab lists it with a count badge, the analyst approves, the card says executed, the badge goes, and the thread resumes once with an empty message |
| `talon-v2-cost.spec.ts` | Talon v2 cost and run views (talon-analyst M5-9): an admin sees the AI Analyst page's Usage and Budgets tabs, the usage total exactly as the API's decimal string; an analyst sees Usage with the non-admin note and, on a job's page, its cost and run timeline (an ERROR span marked), and no Budgets tab (nor any budgets request) |
| `talon-health.spec.ts` | The Talon health dashboard (the AI Analyst Overview tab): a degraded Talon shows every section (12 components by group, uptime rows, charts with "no data" for a series Talon doesn't record, the configuration), a fix expands, the 7 d window asks for `hours=168` and the cost chart opens the Usage tab; an unreachable Talon keeps CoPilot's checks with the reason; an older Talon gets the upgrade notice. `E2E_SHOTS=<dir>` saves a screenshot of each state |
| `talon-automation-gate.spec.ts` | The agreement gate for Talon automation levels 2–4 (talon-analyst AP-2b, D104), behind Talon v2: on a customer's AI Automation section an admin reads each level's gate, turns auto on for an earned level after a confirm and for an unearned one only once the acknowledgement is ticked (each promotion's body asserted), and decides on a dry run ("Would run") and an automated start ("Should not have run", with a reason) in the Decisions list; a responder decides on the alert's automated start from its AI Analyst panel (asked for by `alert_id`, no filters); an analyst reads them with no controls; the verdict context above the levels shows CoPilot's agreement and what wasn't counted. `E2E_SHOTS=<dir>` saves a screenshot of each state |
| `talon-automation-level-2.spec.ts` | Level 2's artifacts on a customer's AI Automation section (talon-analyst AP-6a, D105), behind Talon v2: every level-2 artifact in words with its code name, what it is always sent with and its approval's state (a changed definition, not approved for the CoPilot); an admin ticks an approved one, puts level 2 on shadow and saves (the PUT's sorted list asserted); with nothing approved, the notice and no tickable row. `E2E_SHOTS=<dir>` saves a screenshot of each state |
| `talon-job-cards.spec.ts` | An automatic investigation's cards (talon-analyst AP-5, D106), behind Talon v2: a responder opens the alert's AI Analyst panel, Automated actions, and finds the investigation's proposals above its automated starts (read by `scope=alert` and the alert's id), each "proposed by this alert's investigation" with its level, job and model; the one proposed instead of run on Auto names its rule beside the injection defender's banner; Deny takes a reason from the agreement gate's list (the body asserted) and the card shows it; Approve's confirm says the results don't go into the finished investigation's report, and the card shows the flow; an admin's Approvals tab tags a card with its level and links its alert, the row opens the card and the link the alert. `E2E_SHOTS=<dir>` saves a screenshot of each state |
| `talon-memory.spec.ts` | The Talon Memory tab (behind Talon v2): an analyst's one customer is picked, the tiles, growth chart and breakdowns show; a search is sent once the typing stops; a memory opens with its markdown rendered safely (raw HTML as text, an image as a link), links to its job and alert, why it is hidden, and Forget only for a one-off lesson and only after the confirm; an asset's timeline; "My chat memory" forgets one; an older Talon gets the upgrade notice; with v2 off there is no tab. `E2E_SHOTS=<dir>` saves a screenshot of each state |
| `healthcheck-delete.spec.ts` | [#1291](https://github.com/socfortress/CoPilot/issues/1291) — on a customer's healthcheck list an analyst selects unhealthy agents, picks how long they must have gone unseen, sees what the backend would delete (an agent the other tool still sees is kept unless included), confirms with the typed count (asked for every deletion), and the list reads back without them; under 24 hours is refused before asking; a failed request stops the run and counts what was not sent; at 360 px nothing scrolls sideways. `healthcheck-fixtures.ts` judges the agents as CoPilot does |
| `waf-page.spec.ts` | WAF page: Events pages newest first with first / previous / next and a page-size picker, saying whether there is more (one extra row tells, since the WAF returns no total) and never showing a page count that grows, a row opens its detail; Threat intel is ranked by score, paged client-side and built without list elements; the requests chart uses the shared chart tooltip; the Overview's rank lists number their rows without list elements and keep "Events from this IP"; the header shows the selected WAF's state and facts; Blocks searches both lists by address or reason, and the WAF-managed list opens on a match there |
| `portal-languages.spec.ts` | [#1310](https://github.com/socfortress/CoPilot/issues/1310) — on a customer's Portal Languages tab an admin enables Italian (English stays on and locked), saves the whole set, reads it back after a reload and turns it off again; an analyst sees the setting and cannot change it |
| `ioc-enrichment-settings.spec.ts` | [#1318](https://github.com/socfortress/CoPilot/issues/1318) — on a customer's IOC Enrichment tab an admin lets the portal's users check their alerts' IOCs against Threat Intel, sets a daily limit with its own Save and turns it off (the limit kept); each source's connector is said verified or not; an analyst sees the setting and cannot change it |
| `file-analysis-long-lines.spec.ts` | [#1360](https://github.com/socfortress/CoPilot/issues/1360) — File Analysis: the Content tab of a one-line script of 70,000 characters (an obfuscated dropper's shape) runs the real highlighter and leaves the page responsive (no main-thread task of a second, another tab opens at once); markup in a sample is shown as text and never runs; a sample over 200,000 characters shows its start, says how much is left out, and Show all shows the rest. `E2E_SHOTS=<dir>` saves a screenshot of each state |
| `file-analysis-cape-report.spec.ts` | [#1361](https://github.com/socfortress/CoPilot/issues/1361) — File Analysis: a detonation whose CAPE report the backend couldn't summarise (over `CAPE_REPORT_MAX_MB`) says why on the Detonation tab instead of guessing a platform mismatch, and still downloads the raw report; the raw report, from there or from "Raw CAPE JSON (advanced)", is saved exactly as CAPE wrote it, never parsed and re-indented in the page. `E2E_SHOTS=<dir>` saves a screenshot |
| `connectors-page.spec.ts` | [#1392](https://github.com/socfortress/CoPilot/issues/1392) — the Connectors page in sections: Core SIEM, SOCFortress and Third-party in order, a connector the catalog doesn't know under Other, each connector's state in words (Velociraptor set up by its file, not a URL), every logo loading, filters by state and search, `?connector=` scrolling to a card and highlighting it and `?section=` to a section, the dialog's setup notes (an example address as code, a real one as a link) and a save saying what the check after it found; at 360 px one column and nothing scrolls sideways. `E2E_SHOTS=<dir>` saves the page in both themes |

`mock-backend.ts` holds the fixture and the route table. Only the endpoints a flow
actually reads are described; everything else the app calls on the way falls through to a
permissive `{ success: true }` so the page still boots.

Two things to know before adding a spec:

- **Match `/api` on the pathname, not with a `**/api/**` glob.** In dev the app is served
  off the filesystem, so that glob also swallows the app's own `/src/api/*.ts` modules
  and the page never mounts at all.
- **Sign in through the form.** The session is AES-encrypted by `secure-ls` in storage
  and cannot be written from the test; `signIn()` lets the app build its own session out
  of a mocked `/auth/token` response, and the role comes from that token's `scopes`.
