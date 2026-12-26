"""OpenSearch, by what it answers a web request (#1468). Pure.

Nmap 7.993 recognises it only when it asks for a password, and only up to version 2. But it keeps the answers that it can't tell
(``fingerprint-strings``), and OpenSearch's say what it is.
"""

import re
from typing import Any
from typing import Dict
from typing import Mapping
from typing import Optional

ANSWERS = "fingerprint-strings"
#: Nmap's name for the web request. Requests that got the same answer are listed together.
_REQUEST = "GetRequest"

_STATUS = re.compile(r"\s*HTTP/1\.[01] ([0-9]{3})\b")
#: What nothing else says: a header since version 3, the realm that asks for a password, and the end of its greeting.
_ITS_OWN = re.compile(
    r'^[ \t]*(X-OpenSearch-Version: OpenSearch/|WWW-Authenticate: \S+ realm="OpenSearch Security"|"tagline" : "The OpenSearch Project)',
    re.IGNORECASE | re.MULTILINE,
)
_VERSION = re.compile(r'^[ \t]*(?:X-OpenSearch-Version: OpenSearch/|"number" : ")([0-9][\w.+-]*)', re.IGNORECASE | re.MULTILINE)
_SCHEME = re.compile(r"^[ \t]*WWW-Authenticate: (\S+)", re.IGNORECASE | re.MULTILINE)
_GREETING = re.compile(r'^[ \t]*"(name|cluster_name|lucene_version)" : "([^"\n]*)"', re.MULTILINE)


def recognise(scripts: Mapping[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """What Nmap would say of a port where OpenSearch answered, had it known: its ``service``, in the words that it has for
    Elasticsearch. None when something else answered. ``scripts``: this scan's, by id."""
    data = scripts.get(ANSWERS, {}).get("data")
    answers = data.items() if isinstance(data, dict) else ()
    page = next((str(answer) for requests, answer in answers if _REQUEST in requests), "")
    status = _STATUS.match(page)
    if not status or not _ITS_OWN.search(page):
        return None
    version = _VERSION.search(page)
    return {
        "name": "http",
        "product": "OpenSearch",
        "version": version.group(1) if version else None,
        "extrainfo": _more(status.group(1), page),
        "method": "probed",
        "conf": 10,
    }


def _more(status: str, page: str) -> Optional[str]:
    greeting = dict(_GREETING.findall(page))
    if len(greeting) == 3:
        return "name: {name}; cluster: {cluster_name}; Lucene {lucene_version}".format(**greeting)
    if status == "401":
        scheme = _SCHEME.search(page)
        return f"{scheme.group(1) if scheme else 'HTTP'} auth"
    # As while it starts: it greets nobody then, and asks nobody for a password.
    return None
