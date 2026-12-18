"""Where a job's files live: ``<work dir>/<job id>/``.

- ``home/``: the tools' HOME (ProjectDiscovery's tools write their config files there)
- ``in/``: the target lists the runner writes for each tool, one address or name per line
- ``out/``: what the tools write (Nmap's XML), deleted as soon as it is read
- ``records.ndjson``: the job's records as they are made
- ``result.ndjson``: the summary, then the records, once the job ends
"""

import re

JOB_ID = re.compile(r"^[0-9a-f]{32}$")
HOME_DIR = "home"
IN_DIR = "in"
OUT_DIR = "out"
RECORDS_FILE = "records.ndjson"
RESULT_FILE = "result.ndjson"
