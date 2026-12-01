# Connectors

**Menu:** Platform → Connectors & Integrations → Connectors

**Best for:** Admin/Engineer

Connectors are where you configure and verify CoPilot's connections to the tools it reads from and acts through. The page groups them into three sections:

- **Core SIEM**: the self-hosted services the SIEM runs on (Wazuh Indexer and Manager, Graylog, Event Shipper, Velociraptor, Shuffle, OpenCTI, Grafana, InfluxDB, Portainer).
- **SOCFortress**: services SOCFortress builds and ships for CoPilot (Talon, Talon Phoenix, SOCFortress UBA, Wazuh Worker Provisioning, HAProxy Provisioning).
- **Third-party**: outside services CoPilot enriches with or delivers through (VirusTotal, Sublime, Resend).

A connector from an older version of CoPilot that fits none of them is listed under **Other**.

Each card says where its connector stands:

| State | Meaning | Action |
|---|---|---|
| Verified | The last connection check passed. | Edit |
| Not verified | Settings are saved, but the check failed or hasn't run. | Verify, Edit |
| Not set up | No URL yet. | Set up |

The counts at the top filter the page by state, and the search box filters by name and description.

The settings dialog shows the connector's setup notes. Saving checks the connection, and the message says what the check found.

A link to `/connectors?connector=Talon` opens the page on that connector's card.

![Connectors](../../assets/ui/connectors.png)
