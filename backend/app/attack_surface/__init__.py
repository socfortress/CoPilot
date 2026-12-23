"""External attack surface management (#1468).

Scans, discoveries and probes run in the ``copilot-easm`` service (``easm-runner/`` at the repo
root); this module keeps what CoPilot owns: which customers are scanned and who confirmed their
approval, what is declared as theirs and what is never scanned (``services/``), the rules those
values must meet (``utils/``) and the runner's client (``services/runner_client.py``). Nothing
starts a scan yet.
"""
