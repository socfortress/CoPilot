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

**Where you set it:** the agent's page. The criticality is the picker in the page's header (and on each card of the agent lists); the rest is the **Asset context** card at the top of the Overview tab (**Add context** / **Edit**, **Clear**). Admins, analysts and responders edit it. Clearing removes everything but the criticality and the [automatic tags](#see-what-an-agent-runs-automatic-tags). For many agents at once, see [below](#edit-many-agents-at-once), or [import a list](#import-an-asset-list) of a customer's agents. [Criticality rules](#set-the-criticality-by-rule) can set the criticality for you.

**Where you see it:**
- **Agents list**: each card shows its criticality, role and tags. Filter by criticality (Not set included), role and tags, and sort with the most critical first. The Critical Assets list beside it holds the agents set to Critical.
- **Alert view**: the alert's Overview lists its assets with their agent's criticality, role, tags, owner and notes, and links the agent. An asset is matched to an agent of the alert's own customer only; when no agent, or several, answer to its name, it says so instead.
- **Alert priority**: an alert's priority (P1 to P5) follows the criticality of its assets' agents. A Critical agent raises it one step; it is lowered one step only when every asset is a Low agent; Not set never lowers it. See [Incident alerts](/user/ui/incident-alerts#priority-what-to-act-on-first).
- **Customer Portal**: the customer's users see the criticality, role, services, owner and business unit of their agents, and set the criticality (unless they are read-only). Tags and notes stay with the SOC.

If the customer's **Knowledge** section records a role for the host (an *asset role* fact), the card shows it beside the agent's own role, read-only, with a link to it. The two are recorded separately: the agent's role describes this machine, Customer Knowledge's is one of the customer's facts, edited in its Knowledge section.

> **Upgrading:** agents marked critical before this release start as **Critical**; every other agent starts as **Not set**, and new agents arrive Not set. The older on/off `critical_asset` flag is still returned, true exactly when the criticality is Critical.

### See what an agent runs (automatic tags)

Every 30 minutes, CoPilot goes through Wazuh's inventory of every agent and tags the ones that run software from this list. Agents send their inventory hourly by default, so a new tag can take an hour and a half to show.

| Tag | What is running |
|---|---|
| `domain-controller` | Active Directory, or Samba as a domain controller |
| `database` | `database=SQL Server`, `MySQL`, `MariaDB`, `PostgreSQL`, `Oracle` or `MongoDB` |
| `web-server` | `web-server=IIS`, `Apache` or `NGINX` |
| `app-server` | `app-server=Tomcat` |
| `mail-server` | `mail-server=Exchange` |
| `dns-server`, `dhcp-server`, `certificate-authority` | Those Windows Server roles, or BIND, ISC DHCP and Kea on Linux |
| `virtualization-host`, `container-host` | `virtualization-host=Hyper-V`, `container-host=Docker` |
| `public-ip` | Any TCP port listening on a public IPv4 address of one of its network cards |
| `internet-exposed` | A port that [external scans](/power-features/attack-surface#the-agent-behind-a-port) found open to the internet |

They show beside the tags people add, with a radar icon: on the Agents list, the agent's page and the alert. Each says what it's based on, on the agent's page or when you point at it: `PostgreSQL 17.12: postgresql-x64-17 is running and listens on port 5432`. The **Tags** filter finds both kinds: `database` lists every database server, `database=PostgreSQL` only those.

- **Installed isn't enough.** Software counts when its service is running or its process listens on a port.
- **A tag outlasts its software by a week.** When a database stops, its tag reads **not found now**, and goes once the agent has reported on 7 different days without it. An agent that is offline keeps its tags. `internet-exposed` goes by the scans instead: it goes when the port closes, or 21 days after the last scan of its address.
- **`public-ip` doesn't mean reachable from the internet.** Wazuh sees the address, not the firewall in front of it. It also can't see an address that isn't on the machine, such as a load balancer's or most cloud VMs'.
- **`internet-exposed` does mean it.** It needs [external attack surface scanning](/power-features/attack-surface), and an agent CoPilot is sure of or someone confirmed. The agent's page lists the ports, under **Exposed to the internet**, with what Wazuh lists as [vulnerable behind each](/power-features/attack-surface#what-is-vulnerable-behind-a-port). For servers you don't scan, add the tag by hand: the [Internet-facing servers](#set-the-criticality-by-rule) rule goes by either.
- Nobody can edit automatic tags, and the Customer Portal doesn't show them. They only change the criticality if a [rule](#set-the-criticality-by-rule) goes by them. An agent without a customer gets none.

**Agents that couldn't be fully checked** are counted under the filters. They may run more than their tags say. **Why?** gives the reasons, and **Show them** lists them:

| Reason | What to do |
|---|---|
| **No services reported** | Update Wazuh to 4.14 on the agent and the manager. Until then CoPilot goes by the listening ports, which can show SQL Server or a domain controller, but not IIS. |
| **No inventory** | Wazuh keeps it in the indexer from version 4.13 on, for agents that have `syscollector` switched on. |
| **Ambiguous inventory** | Two agents in CoPilot have the same ID and host name, or two Wazuh managers report it. After a manager was renamed or replaced, delete the old one's `wazuh-states-inventory-*` indices. |
| **Not checked** | The agent is new, or CoPilot couldn't read the indexer in the last 3 hours. The backend log has the error: search it for `Automatic tags`. |

### Set the criticality by rule

**Menu:** Endpoints → Criticality Rules (admins only)

A rule gives a criticality to every agent with one of its tags, automatic or added by a person. These come with CoPilot, all switched off:

| Rule | Which agents | Criticality |
|---|---|---|
| **Domain controllers** | Tagged `domain-controller` | Critical |
| **Internet-facing servers** | Servers tagged `public-ip` or `internet-exposed` | Critical |
| **Database servers** | Servers tagged `database`, if the database listens on the network | Critical |
| **Web and application servers** | Servers tagged `web-server` or `app-server` | High |

Switch them on, edit or delete them, or add your own, up to 50 in all. A rule can be limited to servers, to software that listens on the network, and to some customers, or all but some.

**Start with Internet-facing servers.** Many attacks begin on a server the internet can reach. With the rule on, those servers are Critical: their alerts rise one step in [priority](/user/ui/incident-alerts#priority-what-to-act-on-first), and their vulnerabilities come first when the [Vulnerability overview](/user/ui/agents-vulnerability-overview) is sorted by asset criticality. Only the attack surface's [Fix first](/power-features/attack-surface#what-to-fix-first) list leaves this rule out, since everything there faces the internet.

- **Find the servers Wazuh can't see as public.** The automatic tag [`public-ip`](#see-what-an-agent-runs-automatic-tags) only finds a public address on the machine itself. It misses a server a firewall forwards a port to, one behind a load balancer, and most cloud VMs, whose provider maps the public address to a private one. [External scans](/power-features/attack-surface#the-agent-behind-a-port) find those: CoPilot tags the ones it is sure of `internet-exposed`, and suggests the others for you to confirm. Without the scans, add that tag by hand: on the agent's page, on [many agents at once](#edit-many-agents-at-once), or in the `tags` column of an [imported list](#import-an-asset-list).
- **A public address isn't always reachable.** A firewall in front of the server can still keep everything out. When you switch the rule on, the review lists each server it makes Critical before anything is saved. For one the firewall keeps off the internet, set its level by hand, and the rule leaves it alone.

**You always see the effect first.** Switching, saving or deleting a rule shows which agents change level, which keep a level set by hand, and how many open alerts get a higher or lower priority. Nothing is saved until you confirm. If an agent changes in the meantime, nothing is saved and you get a new review.

- **A level set by hand always stays**, whether an analyst set it, a customer set it in the portal, or it was there before the upgrade. Rules only decide for agents that are Not set, so setting an agent to **Not set** hands it to the rules.
- **If several rules match, the highest level counts.**
- **Levels follow the tags.** A tag someone adds or removes counts at once, and so does confirming the agent [behind an open port](/power-features/attack-surface#the-agent-behind-a-port). Automatic tags count when they are refreshed, every 30 minutes. An agent no rule matches any more goes back to Not set. A database that stops keeps its tag for a week, and its level with it.
- **The agent's page names the rule** that set its level. To keep that level whatever the rules say, pick it again in the page's header.
- **What counts as a server:** everything except macOS and Windows without "Server" in its name. Nothing tells a Linux desktop from a server, so it counts as one.
- **The audit log** has every level a rule changes, with the rule's name, and every change to the rules.

Customers see the level in the portal, but not the rule or the tags behind it.

### Edit many agents at once

New agents all arrive as **Not set**. To describe a whole group of them in one go:

1. On the Agents page, find them with the filters and the search box. The search also matches the OS: `Windows 11` lists those machines.
2. Click **Select all** to select every agent that matches, on all pages, or tick them one by one. The selection stays when you change the filters, so you can add to it.
3. Click **Edit** and choose what to change. What you leave alone stays as it is on each agent.
4. Click **Review changes**. Nothing is saved yet: the review says how many agents get each value and which values it replaces, what the [criticality rules](#set-the-criticality-by-rule) do right after it, and names the agents that would drop from Critical or High.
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

### Import an asset list

To describe a customer's agents from a spreadsheet, such as one the customer filled in:

1. On the Agents page, click **Import** and choose the customer.
2. Click **Download template**: a CSV of the customer's agents with what is recorded for them now. It leaves out tags and notes, which the customer's portal users don't see, so you can send it to the customer.
3. Fill it in, save it as a CSV, and drop it in the dialog.
4. Click **Review import**. Nothing is saved yet: the review says how many agents get each value and which values it replaces, what the [criticality rules](#set-the-criticality-by-rule) do right after it, and names the agents that would drop from Critical or High. It lists the rows it leaves out, by line number.
5. Click **Update**.

| Column | What it does |
|---|---|
| `hostname` | Required. Finds the agent among the customer's, ignoring case. |
| `agent_id` | Says which agent, when two of the customer's agents have the same host name. |
| `criticality` | Sets `Low`, `Medium`, `High` or `Critical`. |
| `role`, `owner`, `business_unit` | Sets them. |
| `services`, `tags` | Adds them: one per line in the cell, or separated by semicolons. A tag is a label or `key=value`. |

Other columns are left alone, and the review names them.

- **An empty cell changes nothing, and services and tags are only added**, so an import never clears anything. To remove a value or set an agent back to Not set, [edit the agents](#edit-many-agents-at-once).
- **A level a rule gave stays the rule's** when the list gives the same level, as the template does. A different level counts as set by hand.
- **Only fill in what's missing** keeps the criticality, role, owner and business unit an agent already has.
- **An import never adds an agent.** Agents come from Wazuh, and the list only describes the ones CoPilot already has for the customer.
- **Rows left out:** a host name no agent of the customer has, or several have (add an `agent_id` column to say which), two rows for the same agent, and a value CoPilot can't save. The other rows are imported.
- **From Excel**, save as *CSV UTF-8*, *CSV* or *Unicode Text*: commas, semicolons and tabs between cells all work. Excel turns agent ID `014` into `14`, which still finds the agent. The template puts an apostrophe before a value a spreadsheet could run as a formula (one starting with `=`, `+`, `-` or `@`); the import reads it without.
- **Up to 10,000 rows and 5 MB**, of which up to 2,000 agents can change. An import saves all of them or none, as an edit does: if an agent changes after the review, nothing is saved and you get a new review.
- **The audit log** has the old and new values of each agent that changed. The details of every entry start with the import's ID (`Import 4f1c09ab72de`).

### Export the list

**Export** downloads the agents the page lists as a CSV file: every agent the search and filters match, on every page, in the page's order. Which agents are ticked doesn't matter. With one customer picked in the **Customer** filter the file is named `agents_<customer code>_<date>.csv`, otherwise `agents_<date>.csv`.

| Column | What it holds |
|---|---|
| `Customer Code`, `Hostname`, `Agent ID`, `IP Address`, `Operating System` | As on the page. |
| `Wazuh Status`, `Wazuh Last Seen` | The agent's status in Wazuh, and when Wazuh last heard from it, in UTC (`2026-12-01T14:03:00Z`). Empty for an agent that never connected. |
| `Criticality` | `Low`, `Medium`, `High` or `Critical`. Empty for Not set. |
| `Role`, `Services`, `Owner`, `Business Unit` | The agent's [asset context](#record-what-an-asset-is-asset-context). Services are separated by semicolons, or one per line in the cell when one of them holds a semicolon. |
| `Tags` | The tags people added, the same way. |
| `Automatic Tags` | The tags CoPilot found in Wazuh's inventory ([automatic tags](#see-what-an-agent-runs-automatic-tags)). |

- **It opens in Excel as it is**: UTF-8 with the mark Excel looks for. A value a spreadsheet could run as a formula (one starting with `=`, `+`, `-` or `@`) gets an apostrophe in front, as the import's template does.
- **It can go back through [Import](#import-an-asset-list).** Its columns are the ones the import reads, so a file of one customer's agents, edited, imports the changes and nothing else. The import leaves out the columns it doesn't read, *Automatic Tags* included, and an empty criticality changes nothing.
- The roles and tags are read again when you click **Export**, so the file holds what is recorded at that moment.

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
