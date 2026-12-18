"""External attack surface management (#1468).

Scans, discoveries and probes run in the ``copilot-easm`` service (``easm-runner/`` at the repo
root); this module keeps what CoPilot owns: which customers are scanned and what was approved,
their declared domains, names and ranges, and what the scans found. So far it holds the rules a
customer's seeds must meet (``utils/``) and the runner's client (``services/runner_client.py``).
"""
