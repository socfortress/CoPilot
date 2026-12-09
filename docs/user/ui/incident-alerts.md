---
title: Incident alerts
description: How to triage, filter, tag, and collaborate on alerts in SOCFortress CoPilot.
---

# Incident alerts

**Menu:** Incidents → Alerts

This is your primary triage queue.

![Incident Alerts](../../assets/ui/incident-alerts.png)

---

## What you’re looking at

The Alerts view is split into two parts:

- **Alerts list** (left): your queue (newest/most relevant alerts)
- **Alert details** (right or modal): the selected alert, with tabs like **Overview** and **Timeline**

Deep link tip: you can open/highlight an alert directly with:

`/incident-management/alerts?alert_id=<id>`

---

## Priority: what to act on first

Every alert carries a priority, **P1** (act first) to **P5**. The list shows it before the severity on each row, and the alert's page shows it beside the title with the reason.

It starts from the alert's severity: Critical is P1, High P2, Medium P3, Low P4 and Informational P5 (an alert whose source gives no severity counts as `DEFAULT_ALERT_SEVERITY`, **High** unless set). Then it looks at the agents the alert's assets are, among the alert's own customer's agents, and their [criticality](/user/ui/agents#record-what-an-asset-is-asset-context):

- a **Critical** asset raises it one step (a High alert becomes P1; a P1 stays P1);
- the alert is lowered one step (a High alert becomes P3; a P5 stays P5) only when **every** asset is an agent set to **Low**;
- High, Medium, **Not set** and an asset with no agent leave it where its severity puts it. An asset nobody has assessed, or one CoPilot can't match to an agent, never makes an alert wait.

The row's badge carries an up or down arrow when an asset's criticality moved it (hover the badge for the reason). The alert's page says why in a sentence, and its asset card marks the asset that decided it. Changing an agent's criticality re-prioritises its alerts at once, and an agent that moves to another customer stops counting at once.

**Sort and filter by it:** the list stays newest first. Pick **Priority** in the sort menu beside the pager to list P1 first, newest first within each. **Add filter → Priority** keeps the priorities you pick; the filter stays in the page's address (`?priority=P1&priority=P2`), so a link opens the same queue. The count beside the pager counts the same alerts.

> **Upgrading:** an alert's assets are matched to agents when the alert is created. The assets of alerts created before this release are matched by the **invoke_alert_asset_matching** job (every 10 minutes, newest first, a few thousand at a time). Until an asset is matched it doesn't count, so the alert keeps its severity's priority, and its asset card says the match is pending. The same job checks the assets of open alerts again, so an agent renamed, enrolled or deleted since counts as it is now within minutes.

---

## Step 1 — Triage an alert (quick workflow)

1) Open **Incidents → Alerts**
2) Click an alert in the list to open **details**
3) In **Overview**, confirm:
   - **Customer** (tenant)
   - **Title / Description**
   - **Assets** impacted (an alert can include multiple assets)
   - Any existing **Tags**, **Comments**, and **IOCs**
4) Decide your next action:
   - add a **Comment** (notes + handoff)
   - add an **IOC** (evidence you want tracked)
   - apply **Tags** (triage labels + RBAC visibility)
   - move to a **Case** (if you need investigation tracking)

---

## Step 2 — Filter the queue (find what matters fast)

Use the filter controls to narrow your queue.

![Filter by Customer Code + Tag](../../assets/ui/incident-alerts-filters-customer-tag.png)

### UI callout: Add filter → Customer Code + Tag

1) Click **Add filter**
2) Add **Customer Code**
   - Pick a tenant from the dropdown (shows as `#<code> - <name>`)
3) Add **Tag**
   - The Tag filter is **multi-select**
   - You can type a tag and press **Enter** to add it
4) Click **Submit** to apply

Available filters include:

- **Status** (multi-select: Open / In progress / Waiting on customer / Closed; pick the first three for everything not closed)
- **Severity** (multi-select: Critical / High / Medium / Low / Informational)
  - An alert whose source gives no severity (Office 365, CrowdStrike, Huntress, …) counts as the deployment default, `DEFAULT_ALERT_SEVERITY` (**High** unless set), exactly as it does for notifications and SLA targets
- **Priority** (multi-select: P1 to P5; see [Priority](#priority-what-to-act-on-first))
- **Opened** (date range: the days the alert reached the SOC, both included, in your local time)
  - This is when the alert was first opened, which later triggers never move; the date shown on an alert row is its latest trigger
- **Assigned To** (dropdown; **Unassigned** lists the alerts nobody has picked up)
- **Customer Code** (dropdown)
- **Source** (dropdown)
- **Tag** (multi-select; type + Enter)
- **Title** (text)
- **Asset Name** (text)
- **IoC** (text)
- **Verdict** / **FP Reason** (dropdown)
- **Escalated** (Yes / No; an escalated alert carries an amber **Escalated** badge on its row and a notice at the top of its details)
- **Linked to Case** (Yes / No: whether the alert is in at least one case)

Notes:
- Filters are intended to speed up triage — they don’t bypass security.
- **Customer scoping** and **tag-based visibility** are enforced server-side.

---

## Step 3 — Apply tags (triage + access control)

Tags are used for two things:

1) **Triage / workflow labels** (examples: `needs-validation`, `high-confidence`, `containment`, `false-positive`)
2) **Role-based access control (RBAC)**: some environments restrict alert visibility by tag.

Operator-facing tips:
- If an alert “disappears” from your view, it may be because:
  - you no longer have access to that **customer**, or
  - you don’t have access to one of the alert’s **tags**.

---

## Step 4 — Understand assets on alerts (why one alert can have many)

![Alert details (Overview)](../../assets/ui/incident-alerts-details-overview.png)

![Alert details (Assets)](../../assets/ui/incident-alerts-details-assets.png)

An alert can be linked to **multiple assets** (hosts/users/entities).

CoPilot also has **dedup/merge** behavior:

- If a *new incoming alert* matches an **existing OPEN alert** for the **same customer** and has the **same title**, CoPilot will **not** create a second alert.
- Instead, it **adds the new asset** to the existing alert.
- A new alert is created when:
  - the previous alert was moved to a **CLOSED** phase for that customer, or
  - the same title appears for a **different customer**.

Why this matters in triage:
- The alert title may look “unchanged,” but the **asset list grows**, which is often your first signal that scope expanded.

### The agent behind an asset

On the **Assets** tab, click **View** on an asset. Above the tabs, the pop-up shows the agent the asset is and [what the SOC recorded about it](/user/ui/agents#record-what-an-asset-is-asset-context): criticality, role, tags, owner, business unit, hosted services and notes. Click the host name to open the agent's page.

CoPilot looks for the agent among the alert's own customer's agents only. On a Wazuh alert, **Artifact Collection**, **File Collection** and **Data Store** work on that agent, even when another customer has a host with the same name.

- **No agent of this customer matches this asset:** nothing can be collected from here. If the machine runs an agent, check that **Endpoints → Agents** lists it under this customer.
- **Several of this customer's agents answer to this name:** CoPilot doesn't guess which one it is. Use the agent's own page, or delete the entry that is no longer in use.

---

## Step 5 — Comments and IOCs (collaboration + evidence)

![Alert details (Comments)](../../assets/ui/incident-alerts-details-comments.png)

![Alert details (IoCs)](../../assets/ui/incident-alerts-details-iocs.png)

In the alert details pane, use the tabs:
- **Comments** (for notes + handoff)
- **IoCs** (for evidence you want tracked)

### UI callout: Add a comment

1) Open the alert details
2) Click the **Comments** tab
3) Type into **“Write a new comment…”**
4) Click **Send comment**

Tip: use comments for decision logging (“why we think this is benign/malicious”), scope notes, and handoff.

### UI callout: Add an IOC

![Create IoC form](../../assets/ui/incident-alerts-create-ioc.png)

1) Open the alert details
2) Click the **IoCs** tab
3) Click **Create IoC**
4) Fill out:
   - **Description**
   - **Type** (IP / DOMAIN / HASH / URL)
   - **Value**
5) Click **Submit**

Notes:
- The **Value** field is disabled until you select a **Type**.
- IOCs can be deleted later from the IoCs list.

---

## Timeline (audit trail)

Use the **Timeline** tab to review alert activity over time (updates, notes, linked context).

---

## Common gotchas

### “Why didn’t a new alert get created?”
It was likely merged into an existing OPEN alert (same customer + same title) and the new entity showed up under **Assets**.

### “I can’t delete this alert in bulk”
Bulk delete intentionally skips alerts that are **linked to cases**.

### “Why can’t I see an alert my teammate can see?”
Tag-based RBAC and customer access are enforced server-side. Differences in **tag access** or **customer access** can change visibility.
