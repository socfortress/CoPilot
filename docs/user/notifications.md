# Notifications (Admin/Operator)

CoPilot can send a message when something happens — a new alert lands, an AI investigation finishes, an analyst is assigned a case. You choose **what** triggers it, **who** receives it, **which channel** carries it, and **how the message is worded**.

This guide covers the notification routing engine as a whole, plus setup for each channel: **Email (Resend)**, **Microsoft Teams**, **Shuffle**, and **direct webhooks**.

> **Not to be confused with Notification Workflows.** CoPilot has an older, separate per-customer feature that fires a single Shuffle *workflow* on alert creation, configured under *Customers → (customer) → Notification Workflows*. Both still work. See [Overlap with Notification Workflows](#overlap-with-notification-workflows) before enabling both.

---

## The idea

A **route** is one rule. It answers four questions:

| Question | Field |
|---|---|
| When should this fire? | **Trigger** |
| How severe must it be? | **Minimum severity** |
| Where does it go? | **Channel** + its configuration |
| What does it say? | **Message template** (optional — there's a sensible default) |

You can have as many routes as you like. Every route matching an event fires independently, so one alert can notify a customer's Teams channel *and* a webhook into your automation platform *and* nothing else, depending on what you've configured.

### Two kinds of route

This distinction matters more than any other setting.

**Customer routes** deliver to the end customer. They live under *Customers → (customer) → Notifications* and carry that customer's code. Use them for things the customer should know about: an alert was raised, an investigation concluded.

**Internal routes** deliver to your SOC. They live under *Notifications → Internal Routes* in the main navigation, belong to no customer, and are **admin-only**. Use them for things your team should know about: who picked up which alert.

Assignment notifications are internal by design. If you assign an ACME alert to an analyst, that notification reaches your team — never ACME's channel. This isn't configurable, and it isn't meant to be: telling a customer which of your analysts is handling their incident is rarely intended.

---

## Which trigger do I want?

**This is the single most common source of confusion, so it's worth a section of its own.**

When an alert arrives and AI analysis is enabled for that customer, **two separate events happen minutes apart**:

```
21:35:03   Alert #14 created                    →  fires "An alert is created" routes
21:35:03   Talon investigation starts
21:37:15   Investigation finishes, report saved →  fires "An AI investigation completes" routes
```

They are **different triggers**. A route configured for *an alert is created* will **never** fire when the investigation finishes, no matter how the rest of it is set up.

That matters because **AI content only rides the second event**. If you want the investigation's findings — the summary, or the full report — you need a route with the *An AI investigation completes* trigger. A customer with only an alert-creation route gets the alert notification and nothing else, forever, and **nothing anywhere reports an error**, because a trigger with no subscriber isn't a failure — it's just an event nobody asked about.

Since v0.1.85 the backend log records it explicitly:

```
Notification emit [investigation_complete] alert#14: no route is configured for this trigger; nothing sent.
```

If you expected an AI notification and didn't get one, that line is the first thing to look for.

| You want… | Trigger to use |
|---|---|
| To know an alert happened, immediately | An alert is created |
| The AI's conclusions about an alert | An AI investigation completes |
| The AI's conclusions, but only once an analyst has checked them | An AI report is reviewed |
| Both (two messages) | Two routes, one of each |

---

## Triggers

### Customer-facing

| Trigger | Fires when |
|---|---|
| **An alert is created** | A new alert is ingested. Recurrences of an existing open alert do **not** re-fire. |
| **An AI investigation completes** | Talon finishes investigating an alert and writes its report back. |

### Internal

| Trigger | Fires when |
|---|---|
| **An alert is assigned** | An alert's assignee changes |
| **A case is assigned** | A case's assignee changes |
| **A case task is assigned** | A task within a case is assigned |
| **An alert or case SLA is at risk** | A running response or resolution clock entered the last quarter of its window (in working time for business-hours targets) |
| **An alert or case SLA is breached** | A running clock ran out |
| **Talon flags something in the stack** | One of Talon's ops jobs found a problem with running the stack: an endpoint gone quiet, a log source gone silent ([below](#talon-ops-findings)) |
| **Talon automation earns auto for a level** | A customer's automation level 2, 3 or 4 is set to *Auto* and people's decisions on its actions now meet its floor, so an admin can turn it on ([below](#talon-automation)) |
| **Talon automation is demoted to propose** | CoPilot moved a customer's automation level from *Auto* back to *Propose* ([below](#talon-automation)) |
| **Talon card waiting for a decision** | An automatic investigation proposed a collection for a person to approve or deny ([below](#talon-investigation-cards)) |
| **Talon card expiring soon** | Nobody has decided a proposed collection and it is in the last quarter of its lifetime ([below](#talon-investigation-cards)) |
| **SOCFortress Wazuh rules changed** | CoPilot stored a newer SOCFortress Wazuh rules release that changed packs: once per release, Low severity, never for the first release a CoPilot stores. The webhook carries a `wazuh_rules` block (the release's number, the one before, the commit and the changed packs' ids and titles) and `ai_report: null`. Nothing changes on the Wazuh manager until an admin installs an update |
| **An external scan finds new services** | A scan of a customer's external attack surface is over, and ports answer that didn't when a scan last looked ([below](#external-attack-surface-scans)) |
| **An external scan finds new exposures** | The scan opened exposures: Remote Desktop open to the internet, an expired certificate and so on ([below](#external-attack-surface-scans)) |

### Both

| Trigger | Fires when |
|---|---|
| **An AI report is reviewed** | An analyst submits a review of an AI investigation. Once per alert — a second reviewer or a revision does not re-notify. |

This is the only trigger offered on **both** customer and internal routes, because analyst sign-off is legitimately both audiences' business. It's what lets you hold customer delivery until a human has checked the AI's work — see [Two audiences, two moments](#two-audiences-two-moments).

It counts as AI-written content, so a customer-facing review route is governed by the same *Customers → (customer) → AI Report* opt-in as the rest. An internal route is not: if the switch is off, the customer's route is suppressed and **your internal one still fires**.

SLA triggers fire **once per clock and state**: an item can be at risk on its response and, later, on its resolution — each is told once, and a breach never follows with a stale "at risk". The check runs every two minutes. Items waiting on the customer are skipped (their clocks are stopped), and a breach that was already more than 24 hours old when first seen is recorded silently instead of sent, so the first run after an upgrade does not flood the channel.

### Talon ops findings

*Talon flags something in the stack* (`talon_ops_finding`) comes from Talon's **ops jobs**, scheduled read-only checks of the stack (see [Talon Ops](/power-features/talon-ops)). It is **internal only**: offered on internal routes, never on a customer's, and a customer route can't be saved with it. Customers never hear about ops findings, on a route or in the portal.

CoPilot asks Talon for new findings every 3 minutes (only while the *Talon v2* setting is on) and sends each one **once each time it becomes news**: when it is new, when it comes back after resolving, when its severity rises (medium to high, say), and when a mute on it expires. Otherwise a finding that stays the same is not sent again; a severity that falls is not sent at all. (With a talon-analyst from before its `notify_epoch` field, only a new finding, one that comes back and a rise are sent; an expired mute, and a rise back to a severity already sent, are not.) The route's *minimum severity* applies to the finding's severity, mapped as `info` → Informational, `low` → Low, `medium` → Medium and `high` → High; an ops finding is never Critical.

**A finding is recorded as notified once CoPilot has queued it, whatever the routes do with it**: no route for the trigger, every route disabled, or every route's minimum severity above the finding's. Such a finding is **never sent later**, not even once you create, enable or lower a route: from then on the route hears about findings that are new, come back, rise or whose mute expires. That way your first route doesn't deliver every old finding at once; the Ops tab still lists them all.

The default message names the finding, its job, the customer (or *the platform*), its status and when it was first and last seen, with a link to the AI Analyst page's Ops tab. It leaves out Talon's explanation and recommendation, which a model wrote; a template can use them (`context.ops_finding`, [below](#the-ops_finding-block)). On Teams, which renders Markdown, every string from Talon in the message and the card's header is escaped, so a link or image in a title or a host name shows as text.

### Talon automation

A customer's automation levels 2 to 4 (see [AI Analyst](/power-features/ai-analyst)) run on *Auto* only once the customer's own people have agreed with that level's actions often enough, or an admin turns it on anyway and records that there is no evidence yet. CoPilot counts the decisions people made on the level's actions in the last 90 days, on Talon's current investigation model, and moves a level back from *Auto* to *Propose* by itself. Turning *Auto* back on is always an admin's act. Two internal-only triggers tell the SOC (offered on internal routes, never on a customer's, and a customer route can't be saved with them):

- **Talon automation earns auto for a level** (`talon_automation_earned`, severity Low): a level an admin set to *Auto*, still running as *Propose*, now meets its floor (the agreement's lower bound at least 0.80 at level 2, 0.85 at level 3, 0.90 at level 4). Sent once; again only if the level stops meeting its floor and meets it again, and not after a demotion that leaves the numbers above the floor.
- **Talon automation is demoted to propose** (`talon_automation_demoted`, severity Medium): CoPilot lowered a level from *Auto* to *Propose*, because people marked its actions "should not have run" (once at level 4, twice in 30 days at levels 2 and 3), because agreement fell under the floor (from 5 decisions), or because Talon's investigation model changed. Sent once per demotion.

Both fire as soon as a decision or a new model causes them. A scheduled job (*Talon automation sweep*, every 15 minutes, only while the *Talon v2* setting is on) catches what time changes: decisions older than 90 days stop counting, which can demote a level, or a level can be found meeting its floor without a new decision. The default message names the customer, the level, why, the agreement (agreed of decided, the lower bound and the floor) and the investigation model, with a link to the customer's AI Automation section. Every value is CoPilot's own; a template gets them as `context.automation` ([below](#the-automation-block)).

### Talon investigation cards

When a customer's automation level is on *Propose*, an automatic investigation that wants an endpoint collection records a **card** instead of running it: the collection waits for a person to approve or deny it, on the alert's page and in the AI Analyst page's Approvals tab (see [Talon investigation cards](/power-features/talon-investigation-cards)). Nothing runs until someone approves it, and Talon expires it 24 hours after proposing it (by default); an expired card never runs, and its decision is lost as evidence for the level. Two internal-only triggers tell the SOC (offered on internal routes, never on a customer's, and a customer route can't be saved with them):

- **Talon card waiting for a decision** (`talon_card_waiting`): sent once per card, when CoPilot first records it (it reads an investigation's cards when the investigation ends).
- **Talon card expiring soon** (`talon_card_expiring`): sent once per card nobody has decided by the last quarter of its lifetime (6 hours before a 24-hour card expires). Checked every 2 minutes by the *Talon job card reads* job, only while the *Talon v2* setting and the automation switch are on. A card CoPilot records already in its last quarter gets no reminder: its "waiting" message says when it expires.

Both are **Medium**, or **High** when Talon proposed the card instead of running it on *Auto* because the investigation read text the injection defender flagged or couldn't fully scan (or for a reason this CoPilot doesn't know). A card proposed because the level was lowered while the investigation ran stays Medium. Nothing is sent for a card already decided or expired when CoPilot records it, for a card that is decided or expires before its reminder, or for a chat proposal.

The default message names the customer, the alert, the automation level, the collection (artifact and host), the investigation model and when the card expires, with a link to the alert's page and one to the Approvals tab. It never includes the reason the model gave for the collection: every value is CoPilot's own record of the card, checked against its own job, alert, agent and artifact catalogue. A card for one file is called a single-file collection, with the artifact `Generic.Collectors.File`: the file's path is never in a message, only on the card. A host name's invisible characters (zero-width, direction overrides) are written out as `⟨U+XXXX⟩`. A template gets the card as `context.talon_card` ([below](#the-talon_card-block)).

### External attack surface scans

CoPilot scans each customer's [external attack surface](/power-features/attack-surface) in its windows, and two internal-only triggers tell the SOC what a scan found new (offered on internal routes, never on a customer's, and a customer route can't be saved with them):

- **An external scan finds new services** (`attack_surface_new_services`, severity Medium): ports that answer now and didn't when a scan last looked, ones that were gone and came back included.
- **An external scan finds new exposures** (`attack_surface_new_exposures`, as severe as the worst of them): [exposures](/power-features/attack-surface#the-exposures) that opened or came back, such as a database that lets anyone in without a password, Remote Desktop open to the internet or an expired certificate.

Each is sent at most once per run, when all of the run's jobs are over, so a night with forty new ports is one message: it names 20 of them (for exposures, the most severe) and says how many more there are. A new service that is also an exposure is in both. **What a first look finds is never sent**: a customer's first scans, and the first scan of a range added later, are what CoPilot compares with from then on. A scan someone starts by hand counts like a scheduled one, and the message says who started it. The feature's page says [what else isn't sent](/power-features/attack-surface#notifications).

The default message names the customer, the scan, and each address or name with its port, and for an exposure what is wrong and what to do, with a link to the customer's Attack Surface page. Nothing a scanned host wrote about itself goes out (its products, versions, page titles or certificate names): an asset is an address or a name, a service has one of Nmap's own names, and an exposure's title and advice are CoPilot's. A template gets them as `context.attack_surface` ([below](#the-attack_surface-block)).

Assignment triggers only fire on an **actual change**. Re-saving the same assignee sends nothing. By default, assigning something to *yourself* also sends nothing — there's a per-route **Notify on self-assign** option if your team wants the audit trail anyway.

### Severity filtering

**Minimum severity** is inclusive: a route set to *High* fires on High and Critical, not Medium.

For alert creation, severity comes from the Wazuh rule level:

| Rule level | Severity |
|---|---|
| 12–15 | Critical |
| 8–11 | High |
| 4–7 | Medium |
| 1–3 | Low |

**Alerts from sources with no rule level default to `High`.** Office 365, CrowdStrike, Carbon Black, Huntress and similar integrations carry no Wazuh rule level, and they are deliberately loud by default rather than silently filtered out. Change it deployment-wide with `DEFAULT_ALERT_SEVERITY` in your `.env`:

```bash
DEFAULT_ALERT_SEVERITY=Medium   # Critical | High | Medium | Low | Informational
```

> **The AI's severity is a different number.** An investigation assesses the *finding*, which often disagrees with the alert. Alert #14 in our own testing was `Critical` by rule level while its investigation concluded `Medium`. **An *AI investigation completes* route filters on the AI's assessment**, not the alert's — so a route gated at *High* will drop investigations the AI graded Medium, even for a Critical alert. If that surprises you, set AI routes lower than you'd set alert-creation routes.

Assignment notifications are **Informational** — being assigned something isn't a security severity. Set assignment routes to *Informational and above*, or they'll never fire.

SLA notifications carry **the item's own severity** — a route at *High and above* hears only about High and Critical alerts and cases running late, which is usually what you want.

---

## Channels

| Channel | Delivers to | Can email the assignee? | Template formats |
|---|---|---|---|
| **Email (Resend)** | Fixed addresses, or whoever an item is assigned to | **Yes** | text, markdown, **html** |
| **Microsoft Teams** | A Teams channel, via an incoming webhook | No | text, markdown |
| **Shuffle** | A Shuffle app in the customer's org | No | text, markdown |
| **Webhook** | Any HTTPS endpoint | No | text, markdown |

Only email can address a *person*. A webhook targets a fixed URL and Teams targets a fixed channel, so "notify whoever this was assigned to" requires the Resend channel.

Only email renders HTML. Markdown and HTML templates are both converted to a formatted email body, with a plain-text part alongside for clients that refuse HTML. On chat channels markdown is already the native format.

**Shuffle is unavailable on internal routes.** A Shuffle integration belongs to a specific customer, and an internal route has no customer — so the option isn't offered there.

---

## Worked examples

Complete recipes. The confusion usually comes from the *combination* of settings rather than any single field, so each of these shows every choice together.

### Email the customer a full AI report after every investigation

The setup most people are actually after when they ask "why isn't the report being emailed?"

| Field | Value |
|---|---|
| Where | *Customers → (customer) → Notifications* |
| Trigger | **An AI investigation completes** |
| Minimum severity | *Informational and above* (the AI's assessment is often Medium — see above) |
| Channel | Email (Resend) |
| Deliver to | A fixed list of addresses |
| To | The customer's security contact |
| Message template | **AI investigation — full report (HTML email)** |

**Also required:** *Customers → (customer) → AI Report* must be **enabled**. It's opt-in, and while it's off every AI notification to that customer is suppressed and logged as `skipped`. It also governs the report itself on every other customer route (see [The AI Report setting and report content](#the-ai-report-setting-and-report-content)).

The customer receives the complete write-up — timeline, IOC verdicts, recommended actions — with its tables rendered, in their brand colours.

To send just a short summary instead, use the **AI investigation — customer summary** template. Same route, different template.

### Teams card for Critical alerts only

| Field | Value |
|---|---|
| Where | *Customers → (customer) → Notifications* |
| Trigger | **An alert is created** |
| Minimum severity | *Critical* |
| Channel | Microsoft Teams |
| Webhook URL | From the Teams Workflows app |
| Message template | *(none — the default card is designed for this)* |

Leave the template empty. Teams renders its own card with a severity-coloured header, a facts table and an **Open in CoPilot** link; a custom template replaces the body but not the card structure.

### Email an analyst when they're handed an alert

| Field | Value |
|---|---|
| Where | *Notifications → Internal Routes* (admin only) |
| Trigger | **An alert is assigned** |
| Minimum severity | *Informational and above* ← **required** |
| Channel | Email (Resend) |
| Deliver to | **Whoever it's assigned to** |
| Message template | **Assignment — who and what** |

Two things bite here. Assignment events are always **Informational**, so any higher floor means the route never fires. And this must be an **internal** route — assignment triggers aren't offered on customer routes because they could never match.

Analysts need an email address on their CoPilot account. A missing one is recorded as `failed` with the reason rather than silently falling back to anyone else.

### Tell an analyst their item is running late

| Field | Value |
|---|---|
| Where | *Notifications → Internal Routes* (admin only) |
| Trigger | **An alert or case SLA is breached** (or *is at risk*, for an earlier nudge) |
| Minimum severity | *High and above* — or lower if every promise matters |
| Channel | Email (Resend) |
| Deliver to | **Whoever it's assigned to** |
| Message template | **SLA — running late** |

An unassigned item has nobody to email: pair this with a route to the team's Teams channel or webhook if unassigned items should be chased too.

### Push everything into your own automation

| Field | Value |
|---|---|
| Where | *Customers → (customer) → Notifications* |
| Trigger | **An AI investigation completes** |
| Minimum severity | *Informational and above* |
| Channel | Webhook |
| Webhook URL | Your HTTPS endpoint |
| Custom headers | `Authorization: Bearer …` |
| Include full AI report | **On** |
| Message template | *(none — you want the structured JSON, not prose)* |

Leave the template empty so CoPilot sends its structured JSON object; the findings are in its `ai_report` object ([Payload v1](#payload-v1)). A template replaces the entire body with its rendered output, which is what you want for a provider-specific shape like Discord's `{"content": …}` — and not what you want when you're parsing the payload.

### Two audiences, two moments

Internal first, customer only after a human has checked it. This is the configuration the *An AI report is reviewed* trigger exists for:

- **Route A** — **internal**, *An AI investigation completes*, Teams. Your team sees every investigation the moment it lands, unreviewed.
- **Route B** — **customer**, *An AI report is reviewed*, email, full-report template. The customer hears nothing until an analyst has signed off in *AI Analyst → (report) → Review*.

Nothing reaches the customer automatically; the analyst's review is the release gate.

*An AI report is reviewed* is the **only trigger available on both scopes**, so you can also run a third route — internal, same trigger — if your team wants a record of who signed off on what.

A review fires the notification **once per alert**. A second reviewer, or someone revising their own review, does not re-notify.

---

## Setting up Email (Resend)

Resend is a transactional email service. Its free tier covers 1,000 emails per month.

### 1. Create a Resend account and API key

1. Sign up at [resend.com](https://resend.com)
2. Create an API key. A **send-only** ("Sending access") key is sufficient and recommended — CoPilot never needs to manage your account.
3. **Verify a sending domain** under *Domains*. Until you do, Resend only delivers to the email address that owns the account, which is fine for testing and useless in production.

### 2. Configure the connector

Add these to your `.env` and restart CoPilot:

```bash
RESEND_URL=https://api.resend.com
RESEND_API_KEY=re_your_key_here
# Must be on a domain you verified in Resend.
RESEND_FROM_ADDRESS=alerts@yourdomain.com
```

Then go to **Connectors**, find **Resend**, and click **Verify**.

> A send-only key is *expected* to report success here even though CoPilot probes a management endpoint it can't reach. Verification recognises restricted keys and treats them as valid. If you used a full-access key, verification additionally reports which sending domains are verified.

### 3. Create a route

Under *Customers → (customer) → Notifications* (or *Notifications → Internal Routes* for assignments):

| Field | Notes |
|---|---|
| **Channel** | Email (Resend) |
| **Deliver to** | *A fixed list of addresses*, or *Whoever it's assigned to* |
| **To** | Recipients. Hidden when delivering to the assignee. |
| **From** | Optional. Overrides `RESEND_FROM_ADDRESS`; must be on a verified domain. |
| **Subject prefix** | Defaults to `[CoPilot]` |
| **Max emails per hour** | Defaults to 20. Clear it to disable throttling. |

Click **Send test** to confirm delivery before relying on it.

### Watch the quota

The 1,000/month free tier is **shared across your entire deployment** — every customer's routes draw from the same allowance. That's roughly 33 emails per day for everyone combined.

The route form shows current usage and warns as the month fills. Two things keep it under control:

- **Minimum severity.** An alert-creation route set to *Informational* on a busy customer will exhaust the tier quickly. Start at *High*.
- **Max emails per hour.** A per-route ceiling, so one noisy route can't drain the allowance for everybody. Throttled sends are recorded in the dispatch log with the reason.

If you need more, Resend's paid plans raise the limit and nothing in CoPilot needs to change.

### Notifying the assignee

Set **Deliver to** → *Whoever it's assigned to*. At delivery time CoPilot looks up the assignee's CoPilot account and uses the email address on it.

This means analysts must have a valid email on their user account. If one is missing, the notification is recorded as failed with the reason — it won't silently vanish, and it won't fall back to the static list.

---

## Setting up Microsoft Teams

### 1. Create a webhook in Teams

Microsoft retired the old Office 365 connectors in 2026. The current mechanism is the **Workflows** app:

1. In Teams, go to the channel you want notifications in
2. **More options (…)** next to the channel → **Workflows**
3. Choose the **Send webhook alerts to a channel** template
4. Configure and save, then **copy the webhook URL**

### 2. Create a route

Choose **Microsoft Teams** as the channel and paste the URL. That's the only field.

Then click **Send test** — and actually look at Teams.

> **Why that matters here specifically.** If the payload shape is wrong, Teams responds `200 OK` and displays nothing. A successful-looking test with no visible card means something is wrong. A correct test produces a card with a coloured header and a working **Open in CoPilot** link.

### What the card looks like

The header is coloured by severity — red for Critical and High, amber for Medium, green for Low — which makes a busy channel scannable. Below it, a facts table (customer, entity, assignee) and the message body.

### Limits worth knowing

- **28 KB per message.** Teams rejects anything larger. A long AI report is truncated with a note saying so, and the deep link is preserved so the full detail is one click away.
- **~4 requests per second.** Above that Teams throttles and CoPilot records the notification as failed with a rate-limit message. This is transient — it means retry later, not that anything is misconfigured — and CoPilot retries a 429 on its own (see [Delivery survives a restart](#delivery-survives-a-restart-and-transient-failures-are-retried)).

---

## Setting up Shuffle

Shuffle routes deliver through a customer's own authenticated Shuffle org, giving access to its app catalogue (Slack, Outlook, Jira, and several thousand more).

1. Add a **Shuffle integration** for the customer — *Customers → (customer) → Notifications → Shuffle integrations*
2. Create a route with **Shuffle** as the channel
3. Pick the integration, then the app within it
4. Set a **destination hint** — a channel name, email address or handle. This is prepended to the outgoing message so Shuffle's app agent knows where to deliver.
5. Optionally tick **Include full AI report as JSON**, for a workflow that acts on the findings. The message then ends with one line of JSON carrying the [v1 payload](#payload-v1), including the `ai_report` block; see [Reading it in Shuffle](#reading-it-in-shuffle). Leave it off for an app that posts the message as it is, or the JSON is posted too.

For the wider Shuffle setup, see [CoPilot ↔ Shuffle Integration](./shuffle-integration.md).

---

## Setting up a webhook

The generic option: an HTTPS POST to any endpoint.

| Field | Notes |
|---|---|
| **Webhook URL** | Required, must be `https://` |
| **Method** | POST or PUT |
| **Custom headers** | Optional. For `Authorization`, `X-API-Key` and similar. |
| **Include full AI report** | Adds the AI report to the payload: the nested `ai_report` block ([Payload v1](#payload-v1)), and the older flat fields beside it |

By default CoPilot sends a structured JSON object:

```json
{
  "customer_code": "00001",
  "alert_id": 42,
  "alert_name": "Mimikatz signature detected",
  "severity": "Critical",
  "summary": "Credential dumping observed on WKSTN-04.",
  "report_url": "https://copilot.example.com/incident-management/alerts/42",
  "text": "…the rendered message body…",
  "schema": "copilot.notification.v1"
}
```

**Include full AI report** is a checkbox on the route, not something you reference in a template. When it's on, the payload gains the `ai_report` object described in [Payload v1](#payload-v1). For receivers written before v1, the report's older fields are still merged flat into the same object, unchanged: `report_id`, `recommended_actions`, `report_markdown`, `report_created_at` and `iocs` (each IOC as `ioc_value`, `ioc_type`, `vt_verdict`, `vt_score`, `details`). New receivers should read `ai_report`. On a customer route, all of these follow the customer's *AI Report* setting ([below](#the-ai-report-setting-and-report-content)).

If you set a **message template**, its rendered output is sent as the raw body *instead* of the structured object — which is how you match a provider-specific shape like Discord's `{"content": …}` or Slack's `{"text": …}`. If you're parsing the payload programmatically, leave the template empty, or build your JSON with `{{ context.ai_report_v1_json }}` ([Payload v1](#payload-v1)).

`schema` is on every structured payload, with or without the report. Receivers should ignore keys they don't recognise: new fields are added over time.

---

## Payload v1

Notifications that automation can act on: a Shuffle workflow or any webhook receiver gets the AI investigation's findings as structured data, versioned, without parsing the message text.

`"schema": "copilot.notification.v1"` names the shape. It is on **every** structured webhook payload, with or without the report, and on the JSON a Shuffle route carries. **Ignore keys you don't know**: v1 only ever adds fields, so a receiver that rejects unknown keys will break on a future addition (see [Stability](#stability)).

### Where it appears

| Channel | How |
|---|---|
| **Webhook**, no template | The structured payload above. With **Include full AI report** on, it has an `ai_report` key. |
| **Shuffle** | With **Include full AI report as JSON** on, the message ends with one line: `COPILOT_NOTIFICATION_V1_JSON: ` followed by the JSON. See [Reading it in Shuffle](#reading-it-in-shuffle). |
| **Any template** | `{{ context.ai_report_v1 }}` is the block, for conditions and loops (`{% if context.ai_report_v1 %}`, `{% for i in context.ai_report_v1.iocs %}`). `{{ context.ai_report_v1_json }}` is the same block as compact JSON text, ready to embed in a JSON body. |

A webhook template that sends its own JSON, with the block inside it:

```jinja
{"alert": {{ alert_id }}, "customer": {{ customer_code | tojson }}, "findings": {{ context.ai_report_v1_json }}}
```

Use `context.ai_report_v1_json` rather than `{{ context.ai_report_v1 | tojson }}`. Jinja's `tojson` escapes `<`, `>`, `&` and `'` into six-byte sequences, which can take a long report past the 64 KB limit on a rendered message; the template then fails and the route sends its default message instead. `context.ai_report_v1_json` is never larger than the block's 32 KB bound. It is `null` when there is no block. In an `html` template it is HTML-escaped like any other value, so use it in `text` or `markdown` templates.

The older `{{ report }}` token (the flat report fields as JSON, `null` when there are none) works in any template too; see [Including the AI investigation report](#including-the-ai-investigation-report).

### Who gets the block

The block is customer data, so it follows the same rules as the report itself:

- A **customer** route gets it only while AI reports are enabled for that customer (*Customers → (customer) → AI Report*), whatever the trigger, test sends included. While they're off the value is `null`, and the AI triggers don't reach the customer at all, as before. The same rule covers every other report field: see [The AI Report setting and report content](#the-ai-report-setting-and-report-content).
- An **internal** route is the SOC's own and always gets it.
- A **manual send** carries it only with *Include the AI investigation report* ticked, on any route.
- `job_id`, `review_verdict` and `review_rejected` are filled in on internal routes only; a customer route gets `null`. They are the SOC's own bookkeeping and its rating of the AI, which the customer portal doesn't show either.
- The notification must be about an alert, and the report must belong to that alert and its customer, or the block is `null`.

When **Include full AI report** is on, `ai_report` is always present: an object, or `null` when there is no report for the alert yet, when the notification isn't about an alert, or when the route may not receive it. When the option is off the key is absent.

### Loaded when it's delivered

The block is read from the database when the notification is delivered, not when it was raised. A notification retried later (see [Delivery survives a restart](#delivery-survives-a-restart-and-transient-failures-are-retried)) carries the report as it is at that moment, as the older flat fields always have. Which report:

- *An AI report is reviewed*: the report that was reviewed, even when the alert has a newer one. If that report no longer exists, there is no report.
- Any other trigger: the alert's newest report (the latest `created_at`, then the highest id).

The older flat fields (`report_id` and the rest), the `{{ report }}` token and `context.ai_report` choose the same report, so they never name a different one. The flat `iocs` list keeps its old meaning, every indicator recorded for the alert across its reports; `ai_report.iocs` is the chosen report's.

### Review fields

A workflow may act on these, so precisely:

- `reviewed` is `true` when an analyst has reviewed the report **and didn't reject it**: at least one review whose verdict is thumbs-up, or that gave no verdict. A report whose only reviews are thumbs-down is `reviewed: false`, the same as an unreviewed one, so `reviewed` can be read as "a human has signed off".
- `review_rejected` (internal routes only) is `true` when at least one review gave thumbs-down. With reviewers who disagree, a report can be both `reviewed` and `review_rejected`.
- `review_verdict` (internal routes only) is the verdict of the review that raised this notification, `up` or `down` (`null` if the reviewer gave none), on *An AI report is reviewed* only; `null` on every other trigger.

These are read when the notification is delivered, like the rest of the block.

### Size limits

Long values are cut, and the block as a whole is kept under **32 KB** of JSON, whatever characters it holds, so a payload with it stays well under 64 KB. The older flat fields are not limited (`report_markdown` is the whole report).

| Field | At most |
|---|---|
| `summary` | 2,000 characters |
| `recommended_actions` | 4,000 characters |
| an IOC's `details` | 500 characters |
| an IOC's `value` | 512 characters |
| `report_url` | 512 characters |
| `iocs` | 50 indicators |

A cut string ends with `…`, and its name is listed in `truncated_fields`; an IOC with a cut field has `"truncated": true`. If the block would still be over 32 KB (non-ASCII text escapes to several bytes a character), CoPilot first shortens `summary` and `recommended_actions` (longest first, to no less than 500 characters each), then keeps as many indicators as fit, in order (`iocs_truncated: true`), and only then shortens the texts further. `ioc_count` is always the true total.

### Fields

| Field | Type | Meaning |
|---|---|---|
| `schema` | string | `copilot.notification.v1`, on every structured payload |
| `ai_report.report_id` | integer | The report's id in CoPilot |
| `ai_report.job_id` | string or null | The investigation job's id. `null` on customer routes. |
| `ai_report.severity` | string or null | The AI's assessment of the finding: `Critical`, `High`, `Medium`, `Low` or `Informational`. Not the alert's own severity, which is the payload's `severity`. |
| `ai_report.summary` | string or null | The report's summary |
| `ai_report.recommended_actions` | string or null | The AI's suggested next steps, as written (often markdown) |
| `ai_report.created_at` | string or null | When the report was written, ISO 8601 UTC: `2026-10-01T12:00:00Z` |
| `ai_report.report_url` | string or null | Deep link into CoPilot. `null` when `COPILOT_URL` isn't set. |
| `ai_report.alert.id` | integer | The alert's id |
| `ai_report.alert.name` | string or null | The alert's title |
| `ai_report.alert.source` | string or null | Where the alert came from: `wazuh`, `office365`, `crowdstrike`, … |
| `ai_report.alert.asset_name` | string or null | The alert's first asset (host name), when it has one |
| `ai_report.iocs` | array | The report's indicators, in the order they were recorded, at most 50 |
| `ai_report.iocs[].value` | string | The indicator itself |
| `ai_report.iocs[].type` | string | `ip`, `domain`, `hash`, `url`, `process`, `user`, `command`, … |
| `ai_report.iocs[].verdict` | string | `malicious`, `suspicious`, `clean` or `unknown` |
| `ai_report.iocs[].score` | string or null | The enrichment score as recorded, for example `12/90` |
| `ai_report.iocs[].details` | string or null | The AI's note on the indicator |
| `ai_report.iocs[].truncated` | boolean | One of this indicator's fields was cut |
| `ai_report.ioc_count` | integer | How many indicators the report has in total |
| `ai_report.iocs_truncated` | boolean | `iocs` holds fewer than `ioc_count` |
| `ai_report.reviewed` | boolean | An analyst reviewed the report and didn't reject it ([Review fields](#review-fields)) |
| `ai_report.review_rejected` | boolean or null | A review rejected it (thumbs-down). `null` on customer routes. |
| `ai_report.review_verdict` | string or null | The verdict of the review that raised the notification, on *An AI report is reviewed* only. `null` on customer routes and on other triggers. |
| `ai_report.truncated_fields` | array of strings | The block's fields that were cut, for example `["summary"]`. Empty when nothing was. |

`null` means CoPilot has no value; an empty list means there are none.

### Example

A customer webhook route on *An AI investigation completes*, with **Include full AI report** on. The flat fields are left out here for brevity; they are still sent. All values are made up.

```json
{
  "customer_code": "ACME",
  "alert_id": 4821,
  "alert_name": "Suspicious PowerShell execution on WKSTN-014",
  "severity": "High",
  "summary": "An encoded PowerShell command was launched by winword.exe.",
  "report_url": "https://copilot.example.com/incident-management/alerts/4821",
  "text": "*AI investigation complete* — severity: *High* …",
  "schema": "copilot.notification.v1",
  "ai_report": {
    "report_id": 912,
    "job_id": null,
    "severity": "High",
    "summary": "An encoded PowerShell command was launched by winword.exe.",
    "recommended_actions": "1. Isolate WKSTN-014.\n2. Reset the user's password.\n3. Block 203.0.113.7 at the firewall.",
    "created_at": "2026-10-01T12:00:00Z",
    "report_url": "https://copilot.example.com/incident-management/alerts/4821",
    "alert": {
      "id": 4821,
      "name": "Suspicious PowerShell execution on WKSTN-014",
      "source": "wazuh",
      "asset_name": "WKSTN-014"
    },
    "iocs": [
      {
        "value": "203.0.113.7",
        "type": "ip",
        "verdict": "malicious",
        "score": "12/90",
        "details": "Contacted by the decoded command over HTTPS.",
        "truncated": false
      },
      {
        "value": "update-check.example.com",
        "type": "domain",
        "verdict": "unknown",
        "score": null,
        "details": null,
        "truncated": false
      }
    ],
    "ioc_count": 2,
    "iocs_truncated": false,
    "reviewed": false,
    "review_rejected": null,
    "review_verdict": null,
    "truncated_fields": []
  }
}
```

### Reading it in Shuffle

Shuffle's app call takes one text input, so a Shuffle route sends the message first and the JSON last:

```text
Send to #soc-alerts: *AI investigation complete* — severity: *High*
…the rest of the message…

COPILOT_NOTIFICATION_V1_JSON: {"schema":"copilot.notification.v1","customer_code":"ACME","alert_id":4821,…,"ai_report":{…}}
```

The JSON is always the **last line**, after `COPILOT_NOTIFICATION_V1_JSON: ` (with the space), and always one line: newlines and non-ASCII characters inside it are escaped. It holds the webhook's fields except `text` (the message is the rest of the input), plus `ai_report`.

To act on the indicators in a workflow:

1. Take the **last line** of the input text. Don't search the text for the marker: the message above it is free text and could contain the same string.
2. Check that line starts with `COPILOT_NOTIFICATION_V1_JSON: `, strip that prefix, and parse the rest as JSON. In a Python step:
   ```python
   line = text.rstrip("\n").split("\n")[-1]
   prefix = "COPILOT_NOTIFICATION_V1_JSON: "
   payload = json.loads(line[len(prefix):]) if line.startswith(prefix) else None
   ```
3. Check `schema` is `copilot.notification.v1` and `ai_report` isn't `null`.
4. Loop over `ai_report.iocs`, branching on `verdict` and `type`; for example, block each `ip` whose `verdict` is `malicious`. Check `iocs_truncated`: when it is true there were more indicators than the list holds (`ioc_count`), and the rest are in the report in CoPilot.

If the app's agent posts its input somewhere people read, tell it in the destination hint or the template to leave the JSON line out, or keep the option off for that route.

**Rolling back.** The Shuffle option is new in this version. A CoPilot backend from before it refuses a route whose settings carry `include_full_report`, so after a rollback, Shuffle routes that turned the option on fail to save or validate until it is turned off again (or the change is reapplied). Routes that never turned it on are unaffected.

### The `ops_finding` block

A *Talon flags something in the stack* notification carries the finding as data. On a webhook route with no template, the structured payload has an `ops_finding` object and `"ai_report": null`, always (there is no alert or report, so **Include full AI report** adds nothing, and a template's `{{report}}` is `null`). The payload's own keys keep their v1 names: `alert_id` holds the **finding's id** for this trigger, `alert_name` is `null`, `customer_code` is the finding's customer (`null` for a platform finding), `report_url` is the link to the Ops tab, and `severity` is the mapped CoPilot severity. Templates get the same block as `{{ context.ops_finding }}`, and as compact JSON text in `{{ context.ops_finding_json }}`.

The block is a **snapshot**: the finding as it was when CoPilot sent it. The Ops tab shows it as it is now.

**Every string from Talon is untrusted text.** `why` and `recommendation` are a model's (when `explained` is `false`, `recommendation` is the job's own fixed hint). `title` and `evidence_summary` carry what endpoints report about themselves, such as host names and OS strings, and `job`, `kind` and `artifact` come from Talon too. Treat them as plain text: never render them as Markdown or HTML, and never act on them automatically. CoPilot escapes them for you wherever it renders Markdown or HTML: in an `html` template (like every value); in a `markdown` template on any channel, and in any template (inline or named) and the default message on **Teams**, where every punctuation character is backslash-escaped so a link, image or emphasis shows as text (`context.ops_finding_json` is escaped the same way there); and in the Teams card's header. In a `text` template on email, a webhook body and the payload they are as written. Only `severity`, `status`, the times and `ops_url` are CoPilot's or fixed values.

| Field | Type | Meaning |
|---|---|---|
| `ops_finding.id` | integer | The finding's id in Talon |
| `ops_finding.job` | string | The ops job that found it: `quiet_endpoints`, `silent_log_sources`, … |
| `ops_finding.kind` | string | What it found: `wazuh_quiet`, `velociraptor_quiet`, `never_connected`, `wazuh_only`, `velociraptor_only`, `silent`, `dropped`, `no_data`, … |
| `ops_finding.severity` | string | Talon's severity: `info`, `low`, `medium` or `high` |
| `ops_finding.title` | string | One line, written by the job; may hold an endpoint's own host name: **untrusted** (at most 500 characters) |
| `ops_finding.customer_code` | string or null | The customer, or `null` for a platform finding |
| `ops_finding.evidence_summary` | string or null | The evidence's simple fields as `key: value; …`, made by CoPilot from values endpoints report: **untrusted** (at most 12 fields, 1,000 characters) |
| `ops_finding.why` | string or null | Why it matters, by Talon's model: **untrusted plain text** (at most 1,000 characters) |
| `ops_finding.recommendation` | string or null | What to do, by Talon's model or the job's fixed hint: **untrusted plain text** (at most 1,500 characters) |
| `ops_finding.explained` | boolean | Talon's model explained this finding (`false`: `why` is `null` and `recommendation` is the job's hint) |
| `ops_finding.artifact` | object or null | A recommendation artifact Talon built from a template, `{type, body}` (a command, an XML snippet). None of today's jobs make one. Never run it unreviewed. |
| `ops_finding.status` | string | `open`, `acknowledged`, `muted` or `resolved`; always `open` when it is sent |
| `ops_finding.first_seen` | string or null | When the job first found it, ISO 8601 UTC |
| `ops_finding.last_seen` | string or null | The latest run that found it, ISO 8601 UTC |
| `ops_finding.ops_url` | string or null | Link to the finding on the AI Analyst page's Ops tab. `null` when `COPILOT_URL` isn't set. |
| `ops_finding.truncated_fields` | array of strings | Fields that were cut, for example `["why"]`. The block is kept under 16 KB of JSON. |

An internal webhook route on *Talon flags something in the stack*, no template. All values are made up.

```json
{
  "customer_code": "ACME",
  "alert_id": 1207,
  "alert_name": null,
  "severity": "Medium",
  "summary": "Endpoints gone quiet found an endpoint Wazuh stopped seeing for customer ACME (severity medium, last seen 2026-10-24 06:00 UTC).",
  "report_url": "https://copilot.example.com/ai-analyst?tab=ops&finding=1207",
  "text": "*Talon ops finding* — severity: *Medium* …",
  "schema": "copilot.notification.v1",
  "ai_report": null,
  "ops_finding": {
    "id": 1207,
    "job": "quiet_endpoints",
    "kind": "wazuh_quiet",
    "severity": "medium",
    "title": "WKSTN-014: not seen by Wazuh for 5 days",
    "customer_code": "ACME",
    "evidence_summary": "agent_id: 017; agent_name: WKSTN-014; os: Windows 11; critical_asset: no; wazuh_last_seen: 2026-10-19T08:12:00+00:00; wazuh_days_quiet: 5.1; conditions: wazuh_quiet",
    "why": "One workstation stopped reporting to Wazuh while Velociraptor still saw it until the same day.",
    "recommendation": "Check the Wazuh agent service on WKSTN-014, then its network path to the manager.",
    "explained": true,
    "artifact": null,
    "status": "open",
    "first_seen": "2026-10-22T06:00:00Z",
    "last_seen": "2026-10-24T06:00:00Z",
    "ops_url": "https://copilot.example.com/ai-analyst?tab=ops&finding=1207",
    "truncated_fields": []
  }
}
```

Shuffle routes are customer routes only, so this trigger never reaches Shuffle; if it ever did, the JSON line would carry `ops_finding` the same way.

### The `automation` block

A Talon automation notification carries the change as data. On a webhook route with no template, the structured payload has an `automation` object and `"ai_report": null`, always (there is no alert or report, so **Include full AI report** adds nothing, and a template's `{{report}}` is `null`). The payload's own keys keep their v1 names: `alert_id` holds the **policy's version** after a demotion and the **newest decision's id** behind an "earned", `alert_name` is `null`, and `report_url` is the link to the customer's AI Automation section. Templates get the same block as `{{ context.automation }}`.

| Field | Type | Meaning |
|---|---|---|
| `automation.customer_code` | string | The customer |
| `automation.level` | integer | The automation level: 2, 3 or 4 |
| `automation.state` | string | `earned` or `demoted` |
| `automation.code` | string or null | Why it was demoted: `SHOULD_NOT_HAVE_RUN`, `AGREEMENT_FELL` or `MODEL_CHANGED`; `null` when earned |
| `automation.reason` | string | The reason in words |
| `automation.target_mode` | string | The mode an admin chose for the level (`auto`) |
| `automation.effective_mode` | string | The mode CoPilot enforces now (`propose`) |
| `automation.agreed` | integer | Decisions that agreed with Talon, in the last 90 days, on the current model |
| `automation.decided` | integer | Decisions counted (some reasons, such as a duplicate or an unreachable host, count neither way) |
| `automation.lower_bound` | number | The agreement's one-sided 95% Wilson lower bound; a level is earned at or above its floor |
| `automation.upper_bound` | number | The upper bound; under the floor, from 5 decisions, a level on *Auto* is demoted |
| `automation.floor` | number | The level's floor: 0.8, 0.85 or 0.9 |
| `automation.model` | string or null | The investigation model the decisions count for; `null` before Talon named one |
| `automation.policy_version` | integer | The customer's policy version after the change |
| `automation.settings_url` | string or null | Link to the customer's AI Automation section. `null` when `COPILOT_URL` isn't set. |

### The `talon_card` block

A Talon card notification carries the card as data. On a webhook route with no template, the structured payload has a `talon_card` object and `"ai_report": null`, always (the event is about the card, so **Include full AI report** adds nothing, and a template's `{{report}}` is `null`). The payload's own keys keep their v1 names: `alert_id` is the card's alert, `alert_name` is `null`, and `report_url` is the link to the alert's page. Templates get the same block as `{{ context.talon_card }}`.

| Field | Type | Meaning |
|---|---|---|
| `talon_card.state` | string | `waiting` or `expiring` |
| `talon_card.card_id` | string | The card's id |
| `talon_card.customer_code` | string | The alert's customer |
| `talon_card.alert_id` | integer | The alert the investigation ran for |
| `talon_card.job_id` | string | The investigation's job |
| `talon_card.level` | integer or null | The collection's automation level, 1 to 4 |
| `talon_card.artifact` | string | The Velociraptor artifact it would collect; `Generic.Collectors.File` for a single file, whose path is never in the block |
| `talon_card.hostname` | string | The host it would collect from (invisible characters written as `⟨U+XXXX⟩`) |
| `talon_card.model` | string or null | The investigation model that proposed it |
| `talon_card.downgrade` | string or null | Why Talon proposed it instead of running it on *Auto*: `flagged`, `policy` or `other`; `null` when it didn't |
| `talon_card.proposed_at` | string or null | When Talon proposed it, ISO 8601 UTC |
| `talon_card.expires_at` | string | When it expires, ISO 8601 UTC; after that it never runs |
| `talon_card.alert_url` | string or null | Link to the alert's page. `null` when `COPILOT_URL` isn't set. |
| `talon_card.approvals_url` | string or null | Link to the AI Analyst page's Approvals tab. `null` when `COPILOT_URL` isn't set. |

### The `attack_surface` block

A notification about an external scan carries what the scan found new as data. On a webhook route with no template, the structured payload has an `attack_surface` object and `"ai_report": null`, always (there is no alert or report, so **Include full AI report** adds nothing, and a template's `{{report}}` is `null`). The payload's own keys keep their v1 names: `alert_id` holds the **scan's id**, `alert_name` is `null`, and `report_url` is the link to the customer's Attack Surface page. Templates get the same block as `{{ context.attack_surface }}`.

| Field | Type | Meaning |
|---|---|---|
| `attack_surface.customer_code` | string | The customer |
| `attack_surface.run_id` | string | The run: the jobs of one scan share it |
| `attack_surface.scan_id` | integer | The run's last job, as listed under **Scans** |
| `attack_surface.profile` | string | `sample`, `daily`, `weekly` or `udp` |
| `attack_surface.started` | string | `schedule`, `manual` (**Scan now**) or `recheck` (**Check again now**) |
| `attack_surface.started_by` | string or null | Who started it; `null` for a scheduled scan |
| `attack_surface.found_by` | string | The scan in words, such as `the daily scan` or `the weekly scan ana started` |
| `attack_surface.count` | integer | How many new services or exposures the run found in all |
| `attack_surface.asset_count` | integer | On how many addresses and names |
| `attack_surface.severities` | object | How many of the new exposures have each severity, the most severe first. Empty for services |
| `attack_surface.services` | array of objects | The new services, at most 20. Empty for exposures |
| `attack_surface.exposures` | array of objects | The new exposures, at most 20, the most severe first. Empty for services |
| `attack_surface.page_url` | string or null | Link to the customer's Attack Surface page, with the asset open when everything is on one. `null` when `COPILOT_URL` isn't set. |

Every entry of either list names a port:

| Field | Type | Meaning |
|---|---|---|
| `asset` | string | The IP address, or the name of a website |
| `asset_kind` | string | `ip` or `dns_domain` |
| `asset_id`, `service_id` | integer | The asset's and the port's ids in CoPilot |
| `port` | integer | The port's number |
| `transport` | string | `tcp` or `udp` |
| `returned` | boolean | It was there before, was gone, and came back |
| `seen_at` | string | When the scan began to look at it, ISO 8601 UTC |

A service has one field more, and an exposure five:

| Field | Type | Meaning |
|---|---|---|
| `name` | string or null | What answers, by Nmap's name for it: `ssh`, `ms-wbt-server` (Remote Desktop). `null` when Nmap didn't recognise it |
| `rule` | string | The rule that opened the exposure: `exposed_rdp`, `certificate_expired`, … |
| `title` | string | What is wrong, in CoPilot's words |
| `severity` | string | `Critical`, `High`, `Medium` or `Low` |
| `remediation` | string | What to do about it, in CoPilot's words |
| `identified` | boolean | `false` when only the port's number says what answers there |

A template can loop over a list:

```jinja
{{ context.attack_surface.count }} new exposures for {{ context.attack_surface.customer_code }}:
{% for found in context.attack_surface.exposures %}
- {{ found.severity }}: {{ found.title }} ({{ found.asset }}, port {{ found.port }}/{{ found.transport }})
{% endfor %}
```

An internal webhook route on *An external scan finds new exposures*, no template. All values are made up.

```json
{
  "customer_code": "ACME",
  "alert_id": 318,
  "alert_name": null,
  "severity": "High",
  "summary": "The daily scan found 2 new exposures on 2 assets: 1 High, 1 Medium.",
  "report_url": "https://copilot.example.com/attack-surface?customer=ACME&tab=exposures",
  "text": "*2 new exposures* — highest severity: *High* …",
  "schema": "copilot.notification.v1",
  "ai_report": null,
  "attack_surface": {
    "customer_code": "ACME",
    "run_id": "5f0c2ab91d3e4c7f8a6b1e2d3c4f5a60",
    "scan_id": 318,
    "profile": "daily",
    "started": "schedule",
    "started_by": null,
    "found_by": "the daily scan",
    "count": 2,
    "asset_count": 2,
    "severities": {
      "High": 1,
      "Medium": 1
    },
    "services": [],
    "exposures": [
      {
        "asset": "203.0.113.10",
        "asset_kind": "ip",
        "asset_id": 41,
        "service_id": 97,
        "port": 3389,
        "transport": "tcp",
        "rule": "exposed_rdp",
        "title": "Remote Desktop is open to the internet",
        "severity": "High",
        "remediation": "Put it behind a VPN or a remote access gateway with multi-factor authentication, and let only those reach the port.",
        "identified": true,
        "returned": false,
        "seen_at": "2026-12-24T01:32:10Z"
      },
      {
        "asset": "shop.example.com",
        "asset_kind": "dns_domain",
        "asset_id": 52,
        "service_id": 104,
        "port": 443,
        "transport": "tcp",
        "rule": "certificate_expired",
        "title": "The certificate has expired",
        "severity": "Medium",
        "remediation": "Replace it, and have it renewed automatically.",
        "identified": true,
        "returned": false,
        "seen_at": "2026-12-24T02:05:41Z"
      }
    ],
    "page_url": "https://copilot.example.com/attack-surface?customer=ACME&tab=exposures"
  }
}
```

### Stability

`copilot.notification.v1` only ever grows. Fields may be **added** to the payload, to `ai_report`, to `ops_finding`, to `automation`, to `talon_card` or to `attack_surface`; none is removed, renamed or given a different type, and a field's `null` meaning doesn't change. Ignore keys you don't know. A change that would break a v1 receiver gets a new name, `copilot.notification.v2`, and v1 keeps being sent until it is retired with notice.

---

## Message templates

Every route sends a sensible default message. Templates let you change the wording, the structure, and — on email — the formatting.

There are **two ways** to set one, and they don't behave the same.

### Named templates (recommended)

*Notifications → Message Templates* in the main navigation. Write a template once, attach it to as many routes as you like, edit it in one place.

A named template carries:

| Property | Meaning |
|---|---|
| **Name** | How you'll recognise it in the route form |
| **Format** | `text`, `markdown` or `html` — decides how channels render it |
| **Subject** | Optional. Email only; other channels ignore it. |
| **Body** | The message itself |
| **Trigger** | Optional. Restricts the template to one trigger so it can't be attached where its variables don't exist. |
| **Customer** | Optional. Leave empty to share it with every customer. |

### Inline templates (per-route override)

The **Custom message body** field on an individual route. Use it when one route needs to deviate without forking a shared template.

### Precedence

**Inline → named → channel default.** An inline body always wins; if there's none, the route's named template is used; if there's neither, you get the channel's built-in wording.

### Writing a template

Templates are [Jinja](https://jinja.palletsprojects.com/en/stable/templates/) — conditionals, loops and filters all work:

```jinja
*{{ severity }}* — {{ alert_name }}
Customer: `{{ customer_code }}`
{% if context.asset_name %}Asset: {{ context.asset_name }}{% endif %}
{% if link_url %}Open in CoPilot: {{ link_url }}{% endif %}
```

Available variables:

| Variable | Contains |
|---|---|
| `{{ severity }}` | Critical / High / Medium / Low / Informational |
| `{{ customer_code }}` | Customer code. Empty on internal routes. |
| `{{ summary }}` | The event's body text |
| `{{ subject }}` | One-line title |
| `{{ link_url }}` | Deep link into CoPilot. May be empty. |
| `{{ entity_type }}` / `{{ entity_id }}` | `alert`, `case` or `case_task`, and its id |
| `{{ trigger }}` | Which trigger fired this |
| `{{ assignee }}` / `{{ actor }}` | Assignment triggers (and `assignee` on SLA triggers) |
| `{{ context.… }}` | Per-event extras — `context.asset_name`, `context.rule_level`, `context.iocs` |
| `{{ context.reviewer }}` / `{{ context.verdict }}` | Review trigger only — who signed off, and their verdict |
| `{{ context.clock }}`, `{{ context.due_at }}`, `{{ context.opened_at }}`, `{{ context.remaining_minutes }}` / `{{ context.overdue_minutes }}`, `{{ context.status }}`, `{{ context.title }}` | SLA triggers only — which clock (`acknowledge` / `resolve`), when it was due (UTC), how long left or how late |
| `{{ branding.… }}` | Customer logo and brand colours — `logo`, `title`, `accent`, `accent_strong`, `accent_text` |
| `{{ context.ai_report.… }}` | The AI investigation report — see below |
| `{{ context.ai_report_v1 }}` / `{{ context.ai_report_v1_json }}` | The same report as the structured [v1 block](#payload-v1), and as compact JSON text to embed in a JSON body |
| `{{ report }}` | The report's flat fields as JSON text (`null` when there are none), to embed in a JSON body: `"report": {{ report }}` |

`{{ alert_id }}`, `{{ alert_name }}` and `{{ report_url }}` are kept as aliases so anything written before templates became Jinja still works.

> **A misspelled variable is an error, not an empty string.** `{{ summry }}` doesn't render blank — the whole template fails and the route falls back to the channel default, with the reason recorded on the dispatch-log row. The editor validates when you save, and the live preview shows exactly what will be sent.
>
> The one exception is `context.…`, where a missing key *does* render empty. The same trigger legitimately carries different keys on different events — one alert has an asset name, the next doesn't — so guard with `{% if context.asset_name %}` rather than assuming it's there.

### Including the AI investigation report

`{{ context.ai_report }}` gives a template the full investigation:

| Field | Contains |
|---|---|
| `.html` | The report rendered as HTML, tables and all. **Use this in an `html` template.** |
| `.markdown` | The raw markdown source |
| `.summary` | The short summary |
| `.recommended_actions` | The AI's suggested next steps |
| `.severity` | The AI's assessment — **not** the alert's severity |
| `.iocs` | Indicators, each with `.value`, `.type`, `.vt_verdict`, `.vt_score` |
| `.ioc_count` | How many there were in total |

Always guard it — most alerts have no investigation:

```jinja
{% if context.ai_report %}
  {{ context.ai_report.html }}
{% else %}
  {{ summary }}
{% endif %}
```

The report is only fetched when a template mentions `ai_report`, so templates that don't reference it cost nothing.

For a template that builds JSON, two more forms of the same report are ready to embed unquoted as a JSON value: `{{ context.ai_report_v1_json }}`, the structured [v1 block](#payload-v1), and `{{ report }}`, the older flat fields (`report_id`, `recommended_actions`, `report_markdown`, `report_created_at`, `iocs`). Both are `null` when there is no report or the route may not have it. `{{ report }}` is not size-limited: a long report can take the message past the 64 KB limit, and the route then sends its default message.

### The AI Report setting and report content

*Customers → (customer) → AI Report* decides whether AI-written findings may reach a customer. Besides suppressing the AI triggers' notifications to that customer, the AI-report setting now also governs the report fields on every trigger and on manual sends. While it is off, a **customer** route carries none of the report, whatever the trigger (an alert being created, an assignment, a test send):

- a webhook with **Include full AI report** sends no flat report fields and `"ai_report": null`: the same payload as an alert with no investigation yet;
- the `{{ report }}` token becomes `null`;
- `context.ai_report` and `context.ai_report_v1` are empty in templates (`context.ai_report_v1_json` is `null`), so `{% if context.ai_report %}` takes its `else` branch, and the default message has no report section;
- a Shuffle route's JSON line has `"ai_report": null`.

**Internal routes** are the SOC's own and are not affected: they get the report whatever the setting. With the setting on, nothing changes.

A **manual send** carries the report only when *Include the AI investigation report* is ticked (which the setting also governs: while it's off, ticking it is refused). Unticked, no route gets any of the report, internal ones included, even a route whose own settings include the full report.

### Built-in templates

Eight ship with every deployment, as working starting points and as worked examples of the syntax:

| Template | For |
|---|---|
| **Alert — concise** | One-liner for high-volume chat channels |
| **Alert — detailed with IOCs** | Full context including indicators |
| **Assignment — who and what** | Internal routes |
| **SLA — running late** | Internal routes on the SLA triggers: which item, which target, how late, whose it is |
| **AI investigation — customer summary** | Plain-language wrap-up for the end customer |
| **AI report reviewed — sign-off** | Who reviewed an investigation and what they concluded |
| **AI investigation — full report (HTML email)** | The complete write-up with rendered tables, in the customer's brand colours |
| **Branded email — HTML** | A branded shell for any trigger |

Built-ins are **read-only** — the next startup would recreate them anyway. Use **Duplicate** to get an editable copy.

---

## Sending something manually

Sometimes you want to push one specific alert or case to a channel — outside the triggers and severity filters entirely.

Open an alert or case and choose **Send to channel…**.

| | |
|---|---|
| **Where it can go** | Only a **configured route** — the item's own customer's routes, plus internal ones. There's no free-text address field, by design. |
| **Who can do it** | Internal routes: analysts and admins. Customer-facing routes: **admins only**. |
| **Include the AI investigation report** | Attaches the full write-up. Alerts only; refused if the alert has no investigation. Unticked, the notification carries none of the report, whatever the route's own settings. |
| **Preview** | Renders exactly what will be sent, without sending it |

This sends a **real** notification: it consumes provider quota and is recorded in the dispatch log with `trigger_source = manual`. Sending twice sends twice — deliberately, since clicking send twice on purpose should work.

The customer AI opt-out still applies. If *Customers → (customer) → AI Report* is off, including the report is refused rather than quietly dropped. Sent without it, no part of the report goes out, on any route, even one whose own settings include the full report: see [The AI Report setting and report content](#the-ai-report-setting-and-report-content).

---

## Testing and troubleshooting

### Send test

Every saved route has a **Send test** button. It sends a **real** notification through the real path — so it consumes quota and appears in the dispatch log, exactly like a live one. That's deliberate: a test that took a different path wouldn't prove much.

### The dispatch log

*Customers → (customer) → Notifications → Dispatch log* records every attempt:

| Status | Meaning |
|---|---|
| **sent** | The provider accepted it |
| **failed** | It didn't go out — the reason is recorded |
| **skipped** | Deliberately not sent: rate limit, self-assignment, or the customer's AI reports are disabled |

`skipped` is not an error. It's CoPilot recording a decision it made, which is usually what you want to see when asking "why didn't I get an email".

A row also carries a **template error** when a custom template failed and the channel default went out in its place — so a broken template is visible without having to reproduce it.

### Delivery survives a restart, and transient failures are retried

The notifications routes deliver (new alerts, assignments, SLA notices, AI reports and reviews) are first written to a queue in the database, the **notification outbox**, and delivered from there, normally within a second. If CoPilot restarts or crashes before or during a delivery, the job *drain_notification_outbox* (every minute) picks it up. An AI report and its notification are saved in the same transaction, so a stored report has its notification queued; the one exception is a queue write that fails on its own, which is logged as an error and falls back to queueing the notification right after the report is saved.

Outside the outbox: **Send test** and manual sends (they report their result straight away, as before), Talon's own `POST /notifications/dispatch`, the Customer Portal's bell and emails, including the daily digest (their own queue, `customer_portal_notification`), and the temporary-password email (sent over SMTP when an admin presses Send).

CoPilot retries a route only when nothing can have been delivered: the connection was never made (refused, timed out while connecting, DNS) or the provider answered **429** or **503**. It tries **that route** again with growing waits: about 1.5 min, 6 min, 24 min, 1.6 h, then every 6–8 h, 8 attempts over about a day. A delivery that fails as a whole (it runs out of time, or the database is unreachable) is retried on the same schedule; only the same unexpected error twice in a row, with nothing delivered either time, ends it early. Routes that already went out are not sent again. Anything else is final and logged: a read timeout, a dropped connection or any other 5xx may come after the provider accepted the message, and a webhook, Teams or Shuffle would deliver a second copy; any other 4xx (an unverified Resend domain, a bad webhook URL, a connector that isn't configured) won't fix itself; and anything `skipped` was a decision. Each attempt writes its row in the dispatch log, so a route that failed and then succeeded reads `sent`. Resend is also sent an `Idempotency-Key` per notification and route, so a retried email can never go out twice.

A notification that still fails after the last attempt is marked **dead** and logged as an error. The dispatch log's response carries the customer's outbox counts (`outbox`: pending, processing, dead, and the age of the oldest pending one). Delivered entries are kept 7 days and dead ones 30 (`NOTIFICATION_OUTBOX_DONE_RETENTION_DAYS`, `NOTIFICATION_OUTBOX_DEAD_RETENTION_DAYS`), pruned by the same job when it first runs and daily after; the attempts and waits are set with `NOTIFICATION_OUTBOX_MAX_ATTEMPTS`, `NOTIFICATION_OUTBOX_BACKOFF_BASE_SECONDS` and `NOTIFICATION_OUTBOX_BACKOFF_MAX_SECONDS`.

A notification normally reaches a route once. It can arrive twice in two narrow cases: CoPilot stopping in the instant between a provider accepting it and CoPilot recording that; or a delivery running out of time (each notification is given 45 s per route, at most 10 minutes) while a request to a provider is in flight, when that request is abandoned and sent again on the retry (email through Resend is protected by its idempotency key; webhooks, Teams and Shuffle are not). A retry goes to the routes that match the notification at the time of the retry, so a route created in between receives it too.

### Nothing arrived

Work down this list:

1. **Is there a route for that trigger at all?** The most common cause by far. An *alert is created* route does not fire when an AI investigation completes — see [Which trigger do I want?](#which-trigger-do-i-want). Check the backend log for `no route is configured for this trigger`.
2. **Is the route enabled?**
3. **Is the severity high enough?** Assignment routes must be set to *Informational and above*. AI routes filter on the **AI's** assessment, which is often lower than the alert's.
4. **Right scope?** Assignment notifications only reach **internal** routes. A customer route with an assignment trigger can never fire — which is why the UI doesn't offer that combination.
5. **Check the dispatch log.** A `failed` row carries the provider's own message. A `skipped` row says which rule applied. **No row at all** means no route matched — go back to step 1.
6. **Is the connector verified?** Connectors → Resend → Verify.

### AI report notifications aren't arriving for one customer

There's a separate switch: *Customers → (customer) → AI Report*. It controls whether AI-written findings may reach that customer at all, and it's **opt-in** — a customer who has never been enabled is disabled. The same setting decides whether the report's content appears in that customer's other notifications ([The AI Report setting and report content](#the-ai-report-setting-and-report-content)).

When it's off, AI notifications to that customer's routes are suppressed and logged as `skipped`. Internal routes are unaffected, so you can keep running investigations while keeping results in-house.

### The email arrived but the formatting is wrong

- **Asterisks showing as literal `*text*`** — the template's format is `text`. Change it to `markdown` and email will render it. Chat channels treat markdown natively either way.
- **Tables showing as rows of `|` characters** — same cause. Markdown or HTML format renders them properly on email; chat channels can't render tables at all.
- **HTML tags visible in the message** — an `html` template sent to a chat channel. Only email renders HTML.

### The template previewed fine but the real message is the default

Almost always a `context.…` variable that exists on the sample event and not on the real one. The preview uses a fully-populated sample; real events are sparser. Guard every `context.…` reference with `{% if %}`.

---

## Overlap with Notification Workflows

CoPilot has an older per-customer feature — *Customers → (customer) → Notification Workflows* — that fires a single Shuffle workflow when an alert is created.

That still works and is untouched. But it fires on the **same event** as an *alert is created* route, so a customer with both configured gets **two notifications per alert**.

Both are opt-in, so this only happens if you set up both. The route form warns you when it applies. If you see that warning, disable whichever you don't want.

---

## Reference

### Trigger → scope

| Trigger | Routes |
|---|---|
| An alert is created | Customer |
| An AI investigation completes | Customer |
| An AI report is reviewed | **Customer and internal** |
| Every other trigger | Internal |

### Channel capabilities

| Channel | Assignee delivery | Internal routes | HTML | Secret |
|---|---|---|---|---|
| Email (Resend) | Yes | Yes | Yes | API key on the connector |
| Microsoft Teams | No | Yes | No | The webhook URL itself |
| Webhook | No | Yes | No | Custom headers |
| Shuffle | No | **No** | No | Deployment API key |

### Environment variables

```bash
# Email (Resend)
RESEND_URL=https://api.resend.com
RESEND_API_KEY=re_your_key_here
RESEND_FROM_ADDRESS=alerts@yourdomain.com

# Severity assumed for alerts whose source carries no rule level.
# Default: High
DEFAULT_ALERT_SEVERITY=High

# Base URL used to build "Open in CoPilot" links. Without it, links are omitted.
COPILOT_URL=https://copilot.yourdomain.com
```

Teams and webhook routes need no environment configuration — their URLs live on the route. Shuffle uses the existing deployment-wide `SHUFFLER_API_KEY`.

---

## Related

- [CoPilot ↔ Shuffle Integration](./shuffle-integration.md)
- [Alerting → Shuffle (notifications)](./ui/alerting-shuffle.md)
- [Connectors](./ui/connectors.md)
- [Customers](./ui/customers.md)
