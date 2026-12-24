---
title: Notifications (routes & channels)
description: Send alerts, AI investigation results and assignment events to email, Teams, Shuffle or a webhook.
---

# Notifications (routes & channels)

CoPilot sends a message when something happens — a new alert lands, an AI investigation finishes, an analyst is assigned a case, an SLA is about to slip. You choose the **trigger**, the **severity floor**, the **channel**, and optionally the **message template**.

Four channels ship today:

| Channel | Delivers to |
|---|---|
| **Email (Resend)** | Fixed addresses, or whoever an item is assigned to |
| **Microsoft Teams** | A Teams channel, via a Workflows webhook |
| **Shuffle** | An app in the customer's Shuffle org |
| **Webhook** | Any HTTPS endpoint |

## Where to configure it

**Per-customer routes** — *Customers → (customer) → Notifications*

Things the customer should know about: an alert was raised, an investigation concluded.

**Internal routes** — *Notifications → Internal Routes* (admin only)

Things your SOC should know about: who picked up which alert, and which alert or case is about to miss — or has missed — its SLA. These belong to no customer, which is the point — assigning an ACME alert to an analyst notifies your team, never ACME.

**Message templates** — *Notifications → Message Templates* (admin only)

Reusable message bodies shared across routes. Eight built-ins ship as working starting points; duplicate one to get an editable copy.

## The two things that catch people

**An alert being created and its AI investigation finishing are different triggers**, minutes apart. A route set to *An alert is created* will never fire when the investigation completes — and AI content only rides the second event. If you want the report, you need a route with the *An AI investigation completes* trigger. Nothing reports an error when no route matches; it just stays quiet.

**Assignment and SLA notifications are internal by design.** They only reach internal routes. A customer route with an assignment or SLA trigger could never fire, so the interface doesn't offer that combination.

If you want the assignee emailed directly, use the **Email (Resend)** channel with *Deliver to → Whoever it's assigned to*. It's the only channel that can address a person; a webhook targets a URL and Teams targets a channel.

## SLA at risk / breached

Two internal triggers watch the SLA clocks of every open alert and case ([SOC Management](./soc-management.md)):

- **An alert or case SLA is at risk** — a running clock entered the last quarter of its window;
- **An alert or case SLA is breached** — it ran out.

Each fires **once per clock** (response and resolution separately), checked every two minutes. Items waiting on the customer are not chased, and a breach already more than a day old when first noticed (right after an upgrade, for instance) is recorded without a message, so a backlog does not flood the channel. The event carries the item's own severity — set the route's floor accordingly — and its assignee, so *Email → Whoever it's assigned to* tells the analyst whose item is running late. The built-in template **SLA — running late** fits both triggers.

## Talon flags something in the stack

With [Talon's ops jobs](/power-features/talon-ops) on, the internal trigger **Talon flags something in the stack** delivers each ops finding (an endpoint gone quiet, a log source gone silent) when it is new, and again when it comes back after resolving, its severity rises or a mute on it expires. A finding nobody's route took (none, disabled, or a severity floor above it) is not sent later. It is internal only, like the SLA triggers: customers never receive ops findings. The route's severity floor applies to the finding's severity (Informational, Low, Medium or High). The default message holds only what Talon's code wrote; a template can add Talon's explanation and recommendation through `context.ops_finding`. Every string from Talon is escaped in HTML and Markdown templates and everywhere on Teams.

## An external scan finds something new

With [external attack surface scanning](/power-features/attack-surface) on, two internal triggers tell your SOC what a customer's scan found new, once the scan is over:

- **An external scan finds new services**: ports that answer now and didn't when a scan last looked. Severity Medium.
- **An external scan finds new exposures**: Remote Desktop open to the internet, an expired certificate and so on. As severe as the worst of them.

Each is one message per scan, however much it found. What a customer's first scans find isn't sent, and neither is what no route took at the time. Customers never receive them.

## Sending one item on demand

Open any alert or case and choose **Send to channel…** to push it to a configured route immediately, bypassing the trigger and severity filters. Alerts can carry their AI investigation report. Customer-facing targets are admin-only.

## Testing

Every saved route has a **Send test** button. It sends a real notification through the real path, so it consumes quota and appears in the dispatch log like any other.

For Teams, look at the channel afterwards rather than trusting the result. A malformed payload returns `200 OK` and displays nothing.

## Read the full guide

- **Notifications (Admin/Operator)**: ../notifications.md — worked route examples, setup for each channel, quota management, message templates, and troubleshooting

## Related pages

- Alerting → Shuffle (legacy notification workflows): ./alerting-shuffle.md
- Connectors (verify the Resend connector): ./connectors.md
- Customers: ./customers.md
