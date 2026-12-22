"""Stands in for ``nmap`` in the runner's tests: never Nmap's code or data.

The runner starts it as ``python fake_nmap.py <arguments>``, and as the raw-socket copy
(``nmap-raw``) as ``python fake_nmap.py --fake-raw <arguments>``. It records each
invocation (argv, environment, the target list, ``raw``) as ``nmap-<n>-<pass>.json`` in
$FAKE_RECORD_DIR, then answers from the world in $FAKE_NMAP_WORLD (a JSON file, read only
when it exists) the way Nmap does: an XML file at ``-oX`` in Nmap's shape, and debug lines
on standard output.

The world:

- ``version``: what ``--version`` and the XML report (default 7.993)
- ``hosts``: by address, ``tcp`` and ``udp`` ports (by number) with an optional
  ``service`` and ``scripts``; ``host_scripts``; ``timeout`` (pass names in which the host
  ran past its time); ``no_route`` (an IPv6 host with no route); ``missing`` (left out);
  ``rest``: the state of its ports that aren't listed (``filtered`` by default)
- a script: ``output``, ``elems`` (raw XML inside its element) and ``log``: ``finished``
  (the default), ``threw``, ``reason:<text>``, ``timeout``, ``started`` or ``none``
- ``fail``: ``{"pass": <name>, "mode": "raw" | "exit" | "bad_xml" | "sleep", "after": n}``,
  failing that pass from its (n+1)th process on
- ``send_errors``: pass names whose processes report failed sends

Passes are told apart by their arguments: ``-sU`` (udp), ``-sS`` with ``--top-ports``
(top_ports), ``-p-`` (all_ports) or ``-p`` (must_not_miss), ``-sT`` with ``ssl-cert`` in
``--script`` (tls), else services. The fake's "top ports" are an invented short list.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from xml.sax.saxutils import escape
from xml.sax.saxutils import quoteattr

FAKE_TOP = [21, 22, 25, 80, 110, 143, 443, 445, 993, 3389, 8080]


def ports_from(spec):
    ports = []
    for part in spec.replace("U:", "").replace("T:", "").split(","):
        if "-" in part:
            low, high = part.split("-")
            ports.extend(range(int(low), int(high) + 1))
        elif part:
            ports.append(int(part))
    return ports


def ranges(ports):
    values = sorted(set(ports))
    parts = []
    index = 0
    while index < len(values):
        start = end = values[index]
        while index + 1 < len(values) and values[index + 1] == end + 1:
            index += 1
            end = values[index]
        parts.append(str(start) if start == end else f"{start}-{end}")
        index += 1
    return ",".join(parts)


def value_after(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def pass_of(argv):
    if "-sU" in argv:
        return "udp"
    if "-sS" in argv:
        if "--top-ports" in argv:
            return "top_ports"
        if "-p-" in argv:
            return "all_ports"
        return "must_not_miss"
    scripts = value_after(argv, "--script") or ""
    return "tls" if "ssl-cert" in scripts.split(",") else "services"


def record(argv, record_dir, pass_name, targets, raw):
    if not record_dir:
        return 0
    record_dir = Path(record_dir)
    record_dir.mkdir(parents=True, exist_ok=True)
    count = len(list(record_dir.glob("nmap-*.json")))
    earlier = len(list(record_dir.glob(f"nmap-*-{pass_name}.json")))
    data = {"argv": argv, "env": dict(os.environ), "cwd": os.getcwd(), "pass": pass_name, "targets": targets, "raw": raw}
    (record_dir / f"nmap-{count:04d}-{pass_name}.json").write_text(json.dumps(data))
    return earlier


def script_xml(script_id, script):
    output = script.get("output", "")
    elems = script.get("elems", "")
    return f"<script id={quoteattr(script_id)} output={quoteattr(output)}>{elems}</script>"


def log_script(lines, script_id, target, script):
    mode = script.get("log", "finished")
    if mode == "none":
        return
    lines.append(f"NSE: Starting {script_id} against {target}.")
    if mode == "finished":
        lines.append(f"NSE: Finished {script_id} against {target}.")
    elif mode == "threw":
        lines.append(f"NSE: {script_id} against {target} threw an error!")
        lines.append("attempt to index a nil value")
        lines.append("stack traceback:")
        lines.append("\t[C]: in ?")
    elif mode.startswith("reason:"):
        lines.append(f"NSE: Finished {script_id} against {target}. Reason: {mode[7:]}")
    elif mode == "timeout":
        lines.append(f"NSE: {script_id} against {target} timed out")


def writes_xml(script):
    return script.get("log", "finished") in ("finished", "none") and ("output" in script or "elems" in script)


def main(argv):
    world_file = Path(os.environ.get("FAKE_NMAP_WORLD", "/nonexistent"))
    world = json.loads(world_file.read_text()) if world_file.is_file() else {}
    version = world.get("version", "7.993")
    if argv == ["--version"]:
        print("Nmap version " + version + " ( https://nmap.org )")
        print("Platform: fake")
        return 0
    # The tests start the raw-socket copy as ``fake_nmap.py --fake-raw``.
    raw = argv[:1] == ["--fake-raw"]
    argv = argv[1:] if raw else argv
    pass_name = pass_of(argv)
    targets = [line.strip() for line in Path(value_after(argv, "-iL")).read_text().splitlines() if line.strip()]
    earlier = record(argv, os.environ.get("FAKE_RECORD_DIR"), pass_name, targets, raw)
    xml_path = Path(value_after(argv, "-oX"))
    fail = world.get("fail") or {}
    if fail.get("pass") == pass_name and earlier >= fail.get("after", 0):
        mode = fail.get("mode")
        if mode == "raw":
            print("Couldn't open a raw socket. Error: Operation not permitted (1)", file=sys.stderr)
            print("QUITTING!", file=sys.stderr)
            return 1
        if mode == "exit":
            print("Segmentation fault", file=sys.stderr)
            return 2
        if mode == "bad_xml":
            xml_path.write_text("<nmaprun><host>")
            return 0
        if mode == "sleep":
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
            Path(os.environ["FAKE_RECORD_DIR"], "child.pid").write_text(str(child.pid))
            time.sleep(600)
            return 0
    ipv6 = "-6" in argv
    if pass_name == "top_ports":
        covered = FAKE_TOP
    elif pass_name == "all_ports":
        covered = list(range(1, 65536))
    else:
        covered = ports_from(value_after(argv, "-p"))
    protocol = "udp" if pass_name == "udp" else "tcp"
    scripts_asked = set((value_after(argv, "--script") or "").split(",")) - {""}
    lines = []
    hosts_xml = []
    hosts = world.get("hosts", {})
    if pass_name in world.get("send_errors", []):
        lines.append("sendto in send_ip_packet_sd: sendto(5, packet, 44, 0, 192.0.2.1, 16) => Operation not permitted")
    lines.append("SYN Stealth Scan Timing: About 50.00% done; ETC: 12:00 (0:00:30 remaining)")
    up = 0
    for address in targets:
        host = hosts.get(address, {})
        if host.get("missing"):
            continue
        if host.get("no_route") and ipv6:
            print(f"setup_target: failed to determine route to {address}", file=sys.stderr)
            continue
        family = "ipv6" if ":" in address else "ipv4"
        head = f'<status state="up" reason="user-set" reason_ttl="0"/>\n<address addr="{address}" addrtype="{family}"/>\n<hostnames>\n</hostnames>\n'
        up += 1
        if pass_name in host.get("timeout", []):
            hosts_xml.append(f'<host starttime="1" endtime="2" timedout="true">{head}<times srtt="1" rttvar="1" to="100000"/>\n</host>')
            continue
        ports_xml = []
        listed = 0
        for number, port in sorted(host.get(protocol, {}).items(), key=lambda item: int(item[0])):
            number = int(number)
            if number not in covered:
                continue
            state = port.get("connect_state", "open") if pass_name in ("services", "tls") else port.get("state", "open")
            listed += 1
            service = port.get("service")
            service_xml = ""
            if service and pass_name in ("services", "tls", "udp"):
                attrs = " ".join(f"{key}={quoteattr(str(value))}" for key, value in service.items() if key != "cpe")
                cpes = "".join(f"<cpe>{escape(cpe)}</cpe>" for cpe in service.get("cpe", []))
                service_xml = f"<service {attrs}>{cpes}</service>"
            scripts_xml = ""
            for script_id, script in port.get("scripts", {}).items():
                if script_id not in scripts_asked:
                    continue
                log_script(lines, script_id, f"{address}:{number}", script)
                if writes_xml(script):
                    scripts_xml += script_xml(script_id, script)
            reason = "syn-ack" if protocol == "tcp" else "udp-response"
            ports_xml.append(
                f'<port protocol="{protocol}" portid="{number}"><state state="{state}" reason="{reason}" reason_ttl="61"/>'
                f"{service_xml}{scripts_xml}</port>",
            )
        others = len(covered) - listed
        extra = f'<extraports state="{host.get("rest", "filtered")}" count="{others}">\n</extraports>\n' if others else ""
        host_scripts = ""
        for script_id, script in host.get("host_scripts", {}).items():
            if script_id not in scripts_asked:
                continue
            log_script(lines, script_id, address, script)
            if writes_xml(script):
                host_scripts += script_xml(script_id, script)
        hostscript = f"<hostscript>{host_scripts}</hostscript>" if host_scripts else ""
        hosts_xml.append(f'<host starttime="1" endtime="2">{head}<ports>{extra}{"".join(ports_xml)}</ports>{hostscript}</host>')
    scan_type = {"udp": "udp", "services": "connect", "tls": "connect"}.get(pass_name, "syn")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE nmaprun>\n'
        f'<nmaprun scanner="nmap" args="nmap (fake)" start="1" version="{version}" xmloutputversion="1.05">\n'
        f'<scaninfo type="{scan_type}" protocol="{protocol}" numservices="{len(covered)}" services="{ranges(covered)}"/>\n'
        '<verbose level="0"/>\n<debugging level="1"/>\n'
        + "\n".join(hosts_xml)
        + f'\n<runstats><finished time="2" timestr="fake" summary="fake" elapsed="1.50" exit="success"/>'
        f'<hosts up="{up}" down="0" total="{len(targets)}"/>\n</runstats>\n</nmaprun>\n'
    )
    for line in lines:
        print(line)
    sys.stdout.flush()
    xml_path.write_text(xml)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
