"""PB-1: the scenario starter templates, appended to ``services.library.STARTER_TEMPLATES``.

Grouped by scenario (each template carries one ``scenario:<key>`` tag, see ``domain.scenarios``). Slugs are stable:
a saved playbook names a template by ``template:<slug>``.
"""
from __future__ import annotations

from typing import Any
from typing import Dict
from typing import List

from app.playbooks.services.scenario_templates.edr import EDR
from app.playbooks.services.scenario_templates.general import GENERAL
from app.playbooks.services.scenario_templates.identity import IDENTITY
from app.playbooks.services.scenario_templates.linux import LINUX
from app.playbooks.services.scenario_templates.network import NETWORK
from app.playbooks.services.scenario_templates.windows import WINDOWS

SCENARIO_TEMPLATES: List[Dict[str, Any]] = [*GENERAL, *WINDOWS, *LINUX, *EDR, *IDENTITY, *NETWORK]
