"""Stands in for ProjectDiscovery's tools in the runner's tests.

Started as ``python fake_pd.py <tool> <arguments>``, it records each invocation as
``<tool>-<n>.json`` in $FAKE_RECORD_DIR (argv, environment and its input files), then
writes JSON lines on standard output in the real tool's shape (recorded from subfinder
2.17.0, dnsx 1.3.1, cdncheck 1.4.0, httpx 1.13.1 and tlsx 1.5.0), from the world in
$FAKE_PD_WORLD:

- ``subfinder``: domain -> [[name, [sources]], ...]
- ``dns``: name -> {"a": [...], "aaaa": [...], "cname": [...]}; ``wildcard``: parent ->
  the answer for any random name under it; ``ptr``: address -> [names]
- ``edges``: address -> {"cdn": name} | {"waf": name} | {"cloud": name}
- ``http``: "name:port" -> httpx fields (``host_ip``, where the name leads and the site is, is
  checked against ``-allow``; with ``anywhere`` the site is at every other address too, as S3's
  are), or ``error``, what httpx says when it got no answer (nothing listens on a port left out)
- ``tls``: "address:port:sni" -> tlsx fields
- ``fail``: {"tool": <tool>, "exit": n, "after": how many of its runs go well first};
  ``sleep``: {"tool": <tool>, "seconds": n}
"""

import json
import os
import re
import sys
import time
from pathlib import Path


def value_after(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def lines_of(path):
    return [line.strip() for line in Path(path).read_text().splitlines() if line.strip()] if path else []


def record(tool, argv):
    """Note this run, and say how many of the tool's came before it."""
    record_dir = os.environ.get("FAKE_RECORD_DIR")
    if not record_dir:
        return 0
    record_dir = Path(record_dir)
    record_dir.mkdir(parents=True, exist_ok=True)
    count = len(list(record_dir.glob(f"{tool}-*.json")))
    inputs = {}
    for flag in ("-l", "-dL", "-i", "-allow", "-sni"):
        path = value_after(argv, flag)
        if path and Path(path).is_file():
            inputs[flag] = lines_of(path)
    data = {"argv": argv, "env": dict(os.environ), "inputs": inputs, "home_exists": Path(os.environ.get("HOME", "/nonexistent")).is_dir()}
    (record_dir / f"{tool}-{count}.json").write_text(json.dumps(data))
    return count


def emit(value):
    print(json.dumps(value), flush=True)


def subfinder(argv, world):
    sources = set((value_after(argv, "-s") or "").split(","))
    for domain in lines_of(value_after(argv, "-dL")):
        for name, found_by in world.get("subfinder", {}).get(domain, []):
            used = [source for source in found_by if source in sources]
            if used:
                emit({"host": name, "input": domain, "sources": used})


def dnsx(argv, world):
    if "-ptr" in argv:
        for address in lines_of(value_after(argv, "-l")):
            names = world.get("ptr", {}).get(address)
            if names:
                emit({"host": address, "ttl": 300, "resolver": ["192.0.2.53:53"], "ptr": names, "status_code": "NOERROR"})
        return
    for name in lines_of(value_after(argv, "-l")):
        answer = world.get("dns", {}).get(name)
        match = re.match(r"^x[0-9a-f]{16}\.(.+)$", name)
        if answer is None and match:
            answer = world.get("wildcard", {}).get(match.group(1))
        if answer:
            emit({"host": name, "ttl": 300, "resolver": ["192.0.2.53:53"], **answer, "status_code": "NOERROR"})


def cdncheck(argv, world):
    for address in lines_of(value_after(argv, "-i")):
        edge = world.get("edges", {}).get(address)
        if edge:
            kind, name = next(iter(edge.items()))
            emit({"timestamp": "2026-12-17T12:00:00Z", "input": address, "ip": address, kind: True, f"{kind}_name": name})


def httpx(argv, world):
    allowed = set(lines_of(value_after(argv, "-allow")))
    ports = [int(port) for port in value_after(argv, "-p").split(",")]
    sites = world.get("http", {})
    leads_to = {key.rpartition(":")[0]: entry["host_ip"] for key, entry in sites.items() if "host_ip" in entry}
    for line in lines_of(value_after(argv, "-l")):
        # A name, or an object that also gives the address: that one is asked, and nothing is looked up.
        told = json.loads(line) if line.startswith("{") else {"target": line}
        name = told["target"]
        address = told.get("ip") or leads_to.get(name)
        failure = {"input": line, "words": 0, "lines": 0, "status_code": 0, "content_length": 0, "failed": True}
        failure.update({"host_ip": told["ip"]} if "ip" in told else {})
        for port in ports:
            entry = dict(sites.get(f"{name}:{port}") or {})
            anywhere = entry.pop("anywhere", False)
            if address and address not in allowed:
                # As httpx 1.13.1 does: a failure before connecting reports 443's fallback as port 80.
                url = f"http://{name}:80" if port == 443 else f"https://{name}:{port}"
                emit({**failure, "url": url, "error": 'cause="denied address found for host"'})
            elif "host_ip" in entry and (anywhere or entry["host_ip"] == address):
                emit({"input": line, "host": name, "port": str(port), "failed": False, **entry, "host_ip": address})
            else:
                emit({**failure, "url": f"https://{name}:{port}", "error": entry.get("error", f'{port} chain="connection refused"')})


def tlsx(argv, world):
    ports = value_after(argv, "-p").split(",")
    snis = lines_of(value_after(argv, "-sni"))
    for address in lines_of(value_after(argv, "-l")):
        for port in ports:
            for sni in snis:
                entry = world.get("tls", {}).get(f"{address}:{port}:{sni}")
                if entry is None:
                    error = f'cause="port closed or filtered" address={address}:{port} chain="connection refused"'
                    emit({"host": address, "port": port, "probe_status": False, "error": error, "sni": sni})
                else:
                    emit({"host": address, "ip": address, "port": port, "probe_status": True, "sni": sni, **entry})


def main(argv):
    tool, arguments = argv[0], argv[1:]
    world_file = Path(os.environ.get("FAKE_PD_WORLD", "/nonexistent"))
    world = json.loads(world_file.read_text()) if world_file.is_file() else {}
    before = record(tool, arguments)
    sleep = world.get("sleep") or {}
    if sleep.get("tool") == tool:
        time.sleep(sleep.get("seconds", 600))
    fail = world.get("fail") or {}
    if fail.get("tool") == tool and before >= fail.get("after", 0):
        print("[FTL] fake failure", file=sys.stderr)
        return fail.get("exit", 1)
    print("[INF] fake tool starting", file=sys.stderr)
    {"subfinder": subfinder, "dnsx": dnsx, "cdncheck": cdncheck, "httpx": httpx, "tlsx": tlsx}[tool](arguments, world)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
