---
title: Agents
description: Operator-facing views and controls for endpoints, groups, actions, and security posture.
---

# Agents

**Menu:** Endpoints → Agents

![Agents](../../assets/ui/agents.png)

---

## What this page is

Agents are the onboarded endpoints reporting to the **Wazuh Manager**.

In CoPilot, the **Wazuh Manager is the source of truth** for agent inventory and core endpoint status.

This section includes:
- viewing agent inventory
- organizing agents into groups
- reviewing posture (vulnerabilities, Patch Tuesday, SCA)
- running response workflows (artifact collection, commands, quarantine, active response)

---

## When to use it

Use Agents when you need to:
- confirm an endpoint is onboarded and reporting
- find endpoints by hostname/customer/group
- pivot from an alert to the impacted endpoint

---

## Prerequisites

- Agents are enrolled and reporting into the stack
- Customer labels/grouping is configured (if you’re multi-tenant)

---

## Common tasks

### Open an agent’s dedicated page

You can open an agent directly by ID:

`/agents/<agent_id>`

On the dedicated agent page you can typically access:
- **Overview** (identity + last seen + versions + customer_code)
- **Vulnerabilities** (Wazuh vulnerability module)
- **SCA** (Wazuh SCA results)
- **Cases** the endpoint is part of
- **Artifacts** previously collected
- **Alerts** the endpoint is part of
- **Collect** (run Velociraptor artifacts)
- **Command** (run remote commands)
- **Quarantine** (isolate/unisolate endpoint)
- **Active Response** (run response capabilities)
- **File Collection** (collect a file)
- **Data Store** (endpoint data store)

### Set an agent's Velociraptor ID

CoPilot matches each agent to its Velociraptor client by host name. With more than one customer that isn't enough, since two customers can both have a `DC01`: Wazuh and Velociraptor must also report the same network cards (MAC addresses) for the endpoint.

When CoPilot can't match an agent, set the ID on the agent's **Overview** tab. That pins it, and the sync then leaves it alone. It can't match an agent when:

- Wazuh and Velociraptor have different names for the endpoint.
- Two Velociraptor clients fit, for example after the client was installed again. Deleting the old one in Velociraptor also works.
- There is more than one customer, and the endpoint is a VM on **Hyper-V** or **Google Cloud**. Their MAC addresses repeat from one customer to the next, so they prove nothing.
- There is more than one customer, and the endpoint's network cards changed after its Velociraptor client enrolled. **Interrogate** the client in Velociraptor, and a later sync matches it.
- There is more than one customer, and Wazuh has no network inventory for the endpoint.
- There is more than one customer, and the endpoint's Velociraptor client is too old to report MAC addresses (0.6.9, for example). Update the client.

The backend log names every agent that waits, with the clients that have its host name.

An agent keeps the client it has. The exception is an endpoint that registers in Wazuh under an existing agent's name and isn't known to be the same customer's: CoPilot removes the old endpoint's ID, pinned or not, and records it in the audit log. If the new endpoint is another customer's, the agent's criticality goes back to **Not set** too.

Everything CoPilot does on the endpoint goes to that client (collections, commands, quarantine), so who may set it depends on what CoPilot can confirm:

- **Admins** set any client. CoPilot warns them when another agent has it too.
- **Analysts and responders** set a client that one of the customer's agents already has, or one in a Velociraptor org where only this customer has agents (never `root`). For any other client, CoPilot tells them to ask an admin.
- **With a single customer in CoPilot**, analysts and responders set any client, except one that is on an agent without a customer.

**Unpin** lets the sync match the agent again. With more than one customer, only an admin can.

### Find the files collected from an agent

The agent's **Data Store** tab lists the files CoPilot collected from it. When the endpoint or its customer changes:

- **The endpoint registers in Wazuh again** and gets a new agent ID: its files stay on the agent.
- **Another customer's endpoint registers under the agent's name:** the files stay with the first customer. If that customer's endpoint comes back as another agent with the same Velociraptor client, they are listed there.
- **You move the agent to another customer's Wazuh group:** the files collected since it last registered move with it, if they came from the Velociraptor client it has now.
- **The agent has no customer:** only admins see its files.

> **Upgrading:** only admins see the files collected before an agent last got a new ID. Nothing shows whether it was the same customer's endpoint then.

### Record what an asset is (asset context)

Every agent carries an **asset context**: what the SOC knows about the machine that an alert can't say.

| Field | What it holds |
|---|---|
| **Criticality** | `Critical`, `High`, `Medium`, `Low`, or **Not set** (nobody has assessed it yet). Not set is never read as Low. |
| **Role** | What the asset is, in one line: `Domain controller`, `Jump host`, `Payroll database`. Customer Knowledge's asset roles are offered as suggestions; any other role can be typed. |
| **Hosted services** | The services and applications it runs (up to 32): `AD DS`, `IIS`, `SQL Server`. |
| **Owner**, **Business unit** | Who answers for it, and which part of the business it serves. |
| **Tags** | Labels (`PCI`) or key=value pairs (`env=prod`, `tier=1`), up to 50. |
| **Notes** | Anything an analyst should know (up to 4,000 characters), for the SOC only. |

**Where you set it:** the agent's page. The criticality is the picker in the page's header (and on each card of the agent lists); the rest is the **Asset context** card at the top of the Overview tab (**Add context** / **Edit**, **Clear**). Admins, analysts and responders edit it. Clearing removes everything but the criticality. For many agents at once, see [below](#edit-many-agents-at-once).

**Where you see it:**
- **Agents list**: each card shows its criticality, role and tags. Filter by criticality (Not set included), role and tags, and sort with the most critical first. The Critical Assets list beside it holds the agents set to Critical.
- **Alert view**: the alert's Overview lists its assets with their agent's criticality, role, tags, owner and notes, and links the agent. An asset is matched to an agent of the alert's own customer only; when no agent, or several, answer to its name, it says so instead.
- **Alert priority**: an alert's priority (P1 to P5) follows the criticality of its assets' agents. A Critical agent raises it one step; it is lowered one step only when every asset is a Low agent; Not set never lowers it. See [Incident alerts](/user/ui/incident-alerts#priority-what-to-act-on-first).
- **Customer Portal**: the customer's users see the criticality, role, services, owner and business unit of their agents, and set the criticality (unless they are read-only). Tags and notes stay with the SOC.

If the customer's **Knowledge** section records a role for the host (an *asset role* fact), the card shows it beside the agent's own role, read-only, with a link to it. The two are recorded separately: the agent's role describes this machine, Customer Knowledge's is one of the customer's facts, edited in its Knowledge section.

> **Upgrading:** agents marked critical before this release start as **Critical**; every other agent starts as **Not set**, and new agents arrive Not set. The older on/off `critical_asset` flag is still returned, true exactly when the criticality is Critical.

### Edit many agents at once

New agents all arrive as **Not set**. To describe a whole group of them in one go:

1. On the Agents page, find them with the filters and the search box. The search also matches the OS: `Windows 11` lists those machines.
2. Click **Select all** to select every agent that matches, on all pages, or tick them one by one. The selection stays when you change the filters, so you can add to it.
3. Click **Edit** and choose what to change. What you leave alone stays as it is on each agent.
4. Click **Review changes**. Nothing is saved yet: the review says how many agents get each value and which values it replaces, and names the agents that would drop from Critical or High.
5. Click **Update**.

| Field | What you can do |
|---|---|
| **Criticality** | Set a level, or **Not set** |
| **Role**, **Owner**, **Business unit** | Set or clear |
| **Hosted services**, **Tags** | Add or remove, up to 10 at a time |

Notes are about one machine, so they are only edited on the agent's page.

- **Only fill in what's missing** (in the review) keeps the criticality, role, owner and business unit an agent already has.
- **Agents of several customers:** only their criticality and tags can be edited together. The Customer Portal shows the other fields to the customer, so edit those one customer at a time.
- **Up to 2,000 agents** go in one edit, and it saves all of them or none. If one of them changes after the review, nothing is saved and you get a new review. If a response action is running on one of them, nothing is saved either: try again in a few minutes.
- **Agents left out** are listed in the review with the reason. An agent without a customer can only have its criticality set, and an agent holds at most 32 services and 50 tags.
- **The audit log** has the old and new values of each agent that changed. The details of every entry start with the edit's ID (`Bulk edit 4f1c09ab72de`), so searching for the ID finds the whole edit.

### Delete many agents

**Delete** removes the selected agents from Wazuh, Velociraptor and CoPilot, which can't be undone: type the number of agents to confirm. They are deleted 10 at a time. Keep the page open until it's done, or click **Stop** to keep the rest.

### Other pages in this section

- View agents: [Agents](/user/ui/agents)
- Manage groups: [Agent groups](/user/ui/agents-groups)
- Sysmon config: [Sysmon config](/user/ui/agents-sysmon-config)
- Detection rules: [Detection rules](/user/ui/agents-detection-rules)
- Response/actions: [CoPilot actions](/user/ui/agents-copilot-actions)
- Posture:
  - [Vulnerability overview](/user/ui/agents-vulnerability-overview)
  - [Patch Tuesday](/user/ui/agents-patch-tuesday)
  - [SCA overview](/user/ui/agents-sca-overview)

---

## Gotchas

- If an agent isn’t visible here, it’s usually an enrollment/ingestion issue upstream.
