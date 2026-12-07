---
title: Incident sources (Graylog → Alerts)
description: Configure how CoPilot reads Graylog event alerts and turns them into Incident Management alerts.
---

# Incident sources (Graylog → Alerts)

**Menu:** Incidents → Alert Sources & Exclusions

**Best for:** Admin / Engineer

Incident Sources define how CoPilot **turns Graylog event alerts into CoPilot Incident Alerts**.

In practice, Sources answer:
- *Which logs/index patterns are eligible to create alerts?*
- *How do we group alerts by “source” (Wazuh vs O365 vs Mimecast vs …)?*
- *Which fields become the alert title, asset, timestamp, and context we see in CoPilot?*

![Incident Sources](../../assets/ui/incident-sources.png)

---

## How alerting works (mental model)

CoPilot uses **Graylog** to do the detection logic and searching.

High level:

1) Graylog evaluates **Event Definitions** (your detection logic)
2) When an event fires, Graylog writes an alert into an index (commonly `gl-events*`)
3) CoPilot reads those event alerts and **creates/updates** alerts inside **Incidents → Alerts**

![Graylog event definition → gl-events* (placeholder)](../../assets/ui/incident-sources-graylog-event-def.png)

---

## What a “Source” means in CoPilot

A **Source** is essentially an **alert category**.

Examples:
- **Wazuh** (endpoint alerts)
- **Office 365**
- **Mimecast**
- **CrowdStrike**
- **Firewall / Syslog**

This keeps your triage queue clean and helps you group alerts by where they came from.

---

## Step 1 — Create a source

![Sources list (placeholder)](../../assets/ui/incident-sources-list.png)

1) Open **Incidents → Alert Sources & Exclusions**
2) Click to **add** a new source
3) Give it a name you’ll use consistently (example: `wazuh`, `office365`, `mimecast`)

---

## Step 2 — Choose the index pattern(s) for this source

![Create source (placeholder)](../../assets/ui/incident-sources-create-source.png)

You’ll select which index patterns/log sources are relevant for this alert source.

Important:
- This does **not** mean “alerts can only be created from this one index.”
- It’s defining what data CoPilot can use as **alert context** when it builds the alert record.

---

## Step 3 — Map the fields CoPilot needs (the important part)

![Field mapping (placeholder)](../../assets/ui/incident-sources-field-mapping.png)

A source defines which fields CoPilot should use when it creates an alert.

### Alert title field
This becomes the alert’s **title** in CoPilot.

Example (Wazuh):
- rule description is often the best title field (it explains *why* it fired).

### Asset name field
This controls which entity becomes the **Asset** on the alert (and is key for dedup/merging behavior).

Example (Wazuh):
- agent name is commonly used as the asset name.

### Time field
This controls which timestamp CoPilot uses for alert ordering/timelines.

Tip:
- Pick the most reliable timestamp for the detection record you’re using.

### Context fields
These are the fields you want visible inside the alert details.

Important distinction:
- Context fields are **not** the detection logic.
- Detection logic stays in **Graylog Event Definitions**.
- Context fields define what metadata CoPilot stores/displays when the alert fires.

When you create a `wazuh` source, **SOCFortress Recommends** fills in the fields SOCFortress recommends.

#### Fields that name a file

Talon can ask for [a single file an alert named](/power-features/ai-analyst#automation-levels) (automation level 2). An alert names a file only through these context fields:

| Field | The file it names |
|---|---|
| `data_win_eventdata_image`, `data_win_eventdata_parentImage` | The program in a Windows event, and the one that started it |
| `data_win_eventdata_targetFilename` | A file a program created (Sysmon) |
| `data_win_eventdata_imageLoaded` | A DLL or driver that was loaded (Sysmon) |
| `data_win_eventdata_sourceImage`, `data_win_eventdata_targetImage` | A program that opened another program's process, and that other program (Sysmon) |
| `data_win_eventdata_path` | A file Microsoft Defender detected |
| `syscheck_path` | A file whose change Wazuh's file integrity monitoring reported |
| `data_audit_exe` | The program in a Linux audit event |

Keep `data_win_system_computer` too: the computer a Windows event came from. With it, an event another computer forwarded to the agent's host (Windows Event Forwarding) names no file, because the file is on the other computer. CoPilot compares that name with the agent's, up to the first dot and ignoring case. So if a Wazuh agent isn't named after its computer, its Windows alerts name no file; a level-1 collection can still find one.

**SOCFortress Recommends** fills in all of them. A source created before it did keeps its old list, where an alert names only the event's program and its parent. To add the other fields, open the source, click **Edit**, choose one of its indices under **Index name**, and add them under **Field names**. Only fields that index already has are listed. New alerts keep the added fields; existing alerts don't change.

---

## Step 4 — Validate end-to-end

1) In Graylog, confirm your **Event Definition** is firing (test with a known event)
2) Confirm Graylog writes events into `gl-events*`
3) In CoPilot, confirm a new alert appears under **Incidents → Alerts** with:
   - correct **Source**
   - correct **Title**
   - correct **Asset**
   - useful **Context** fields

---

## Common gotchas

### “Graylog is alerting, but CoPilot shows nothing”
Usually one of:
- the event alerts aren’t being written where CoPilot expects (index / permissions)
- source field mappings don’t match the fields in the event payload

### “Alerts are grouped wrong / mixed between integrations”
Create separate Sources (Wazuh vs O365 vs Mimecast vs firewall) and ensure your Graylog event definitions populate the fields needed to classify them.

### “Alerts don’t have enough metadata”
Add more **context fields** to the source mapping so CoPilot can store/display the details operators need.
