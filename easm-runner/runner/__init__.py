"""CoPilot's external attack surface runner (#1468): Nmap and ProjectDiscovery's tools for copilot-backend.

The backend owns everything product-facing (customers, seeds, approvals, schedules, the
inventory and its change rules, tenancy). This service only runs jobs: an Nmap scan of
addresses by profile name, a discovery of names, or a probe of names over HTTP and TLS,
and hands back one neutral JSON record per host, name or service.

Nmap is never in this image (route C): the MSSP adds it in a layer of its own, and the
runner refuses to start without it.
"""

__version__ = "0.1.0"

KINDS = ("scan", "discover", "probe")
PROFILES = ("daily", "weekly", "udp")
SCHEMA = "copilot-easm.result.v1"
