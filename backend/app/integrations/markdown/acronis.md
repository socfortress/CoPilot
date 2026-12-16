# [Acronis Cyber Protect Cloud Integration](https://developer.acronis.com/doc/platform/management/v2/guide/index)

Collects a customer's Acronis Cyber Protect Cloud **EDR incidents** (with their detections) and **security alerts** into the SOCFortress SIEM stack, through the CoPilot Acronis module.

## What is collected

-   **EDR incidents** (Advanced Security + EDR): each new incident, and again whenever it changes (marked `acronis_change=updated`), with its latest activity.
-   **EDR detections**: one event per detection of an incident, sent once.
-   **Security alerts** of warning, error or critical severity from the alert manager (for example `ProtectionServiceNotWorking` or `QuarantineFailed`). The `Detection and response` category (the same EDR incidents again), `System` and `Backup` are left out.

Events reach Graylog through the **Event Shipper** with `integration=acronis` and the customer's code, into the customer's `acronis-<customer_code>` index set.

## Requirements

1. The **Event Shipper** connector is set up and verified, and its GELF TCP input in Graylog has a **JSON extractor on `message`** (not flattened, key separator `_`, list separator `, `, no key prefix).
2. The **copilot-acronis-module** container runs on the same Docker network as `copilot-backend` (image `ghcr.io/socfortress/copilot-acronis-module:latest`). It is not part of the default docker-compose stack.

## Create the API client

Create the API client **in the customer's own tenant**, not at partner level, so that its secret only gives access to that customer.

1. Sign in to the Acronis management portal and open the customer's tenant.
2. Go to **Settings → API clients** and click **Create API client**.
3. Copy the **Client ID**, the **Secret** and the **Data center URL**.

**The secret is shown only once. If it is lost, reset it in the Acronis portal and enter the new one here.**

## Configure

| Key | Value |
| --- | --- |
| `BASE_URL` | The data center URL, `https://<host>` only (for example `https://us5-cloud.acronis.com`) |
| `CLIENT_ID` | The API client's id |
| `CLIENT_SECRET` | The API client's secret (write-only: never shown again) |

Then click **Deploy**. It creates the index set and stream, the Grafana datasource and dashboard, registers the `acronis` alert source and schedules the collection. Each run reads what changed since the customer's last successful collection (at most the last 24 hours, which is also what a new customer gets) and skips what the customer's index already holds.

## Alerts

Under **Monitoring Alerts**, provision:

-   **ACRONIS EDR INCIDENT NEW**: a CoPilot alert for every new EDR incident.
-   **ACRONIS PROTECTION COMPROMISED**: a CoPilot alert when protection isn't working on an endpoint or a quarantine failed.

Set *search within* equal to *execute every*.
