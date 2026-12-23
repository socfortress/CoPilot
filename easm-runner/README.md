# CoPilot EASM runner (`copilot-easm`)

Runs CoPilot's external attack surface scans (#1468): Nmap for open ports and the
services behind them, and ProjectDiscovery's
[subfinder](https://github.com/projectdiscovery/subfinder),
[dnsx](https://github.com/projectdiscovery/dnsx),
[cdncheck](https://github.com/projectdiscovery/cdncheck),
[httpx](https://github.com/projectdiscovery/httpx) and
[tlsx](https://github.com/projectdiscovery/tlsx) for names, web services and
certificates. It is a small job API for `copilot-backend`, on the pattern of the
Prowler runner (`prowler-runner/`).

The backend owns everything product-facing: customers and their seeds, approvals,
schedules, the inventory and its change rules, tenancy. The runner only runs jobs, and
hands back one neutral JSON record per host, name or service. It keeps nothing beyond
a job's result, until the backend fetches and deletes it.

The image carries Nmap 7.993, built from nmap.org's source ([Nmap](#nmap)), and the
runner refuses to start without it.

## Nmap

[Nmap](https://nmap.org) is built from nmap.org's source in the Dockerfile's
`nmap-build` stage: the source's SHA-256 is pinned (`NMAP_SHA256`), and the build
checks that the program reports its version (`NMAP_VERSION`). Nmap is under the
[Nmap Public Source License](https://nmap.org/npsl/). The image's
`/usr/local/share/doc/nmap/` holds its licence (`LICENSE`), the libraries it bundles
and their licences (`3rd-party-licenses.txt`, `licenses/`), the source it was built
from (`nmap-7.993.tar.bz2`) and how it was built (`BUILD.txt`).

Wherever CoPilot shows what Nmap found, it says so: "Port scanning by the Nmap Security
Scanner, https://nmap.org".

The runner never reads Nmap's data files: the must-not-miss ports and the script
allowlist are CoPilot's own (`runner/profiles.py`).

### Two copies of Nmap

| Path | For | Privilege |
| - | - | - |
| `/usr/local/bin/nmap` | Version detection and the scripts, as an unprivileged connect scan (`--unprivileged -sT`) | None |
| `/usr/local/libexec/copilot-easm/nmap-raw` | The SYN and UDP scans | The `cap_net_raw+eip` file capability; mode 0750, root and the `easm` group only |

The container needs `NET_RAW` and nothing else: `cap_drop: [ALL]` and
`cap_add: [NET_RAW]`. Never give Nmap `cap_net_admin` (it then won't start in a
container without it) or the setuid bit (Nmap's own notice says it "should never be
installed with special privileges").

At startup the runner looks for `nmap` on `/usr/local/bin:/usr/bin:/bin`, asks for its
version, and checks that `nmap-raw` carries the capability, that the container's
bounding set has `NET_RAW`, and that `no-new-privileges` is off. Any of those missing
stops it with the reason in its log. `GET /v1/health` reports the version and how raw
sockets are reached, and every scan's summary records the version. CoPilot has tested
7.993 and 7.95 (`TESTED_NMAP_VERSIONS` in `runner/toolchain.py`); any other version runs,
with a warning in `/v1/health`: `nmap_older_than_tested` below 7.95 (the RHEL family
ships 7.92), `nmap_untested_version` otherwise.

Version detection and the scripts always run in a second, unprivileged Nmap process.
That keeps `NET_RAW` away from the scripts that parse what scanned hosts send, and
works round a bug of Nmap 7.991 to 7.993, which in a privileged scan binds every
version-detection connection to the raw scan's source port, so a service that needs a
second probe goes unnamed ([nmap#3603](https://github.com/nmap/nmap/issues/3603)). Script
failures are read with each version's own texts (`KNOWN_FAILURES` in
`runner/scripts.py`). On 7.992 and 7.993, `rdp-enum-encryption` and `rdp-ntlm-info` stop
at the server's first answer, a bug that Nmap has fixed but not yet released
([nmap#3592](https://github.com/nmap/nmap/issues/3592)). The first ends with a Lua error,
the second without a word, and both read as `failed` (`nmap_bug`), never as "nothing
found". Debian's 7.95 (below) is older than the bug.

### Debian's Nmap instead

The Dockerfile's `debian` target builds the same runner with Debian 13's Nmap package
(7.95, in `/usr/bin`) in place of the one built from source, with the same `nmap-raw`
copy of it. The package's licence is in `/usr/share/doc/nmap/copyright`.

```bash
# From the repository's root
docker build --target debian -t copilot-easm:debian easm-runner
```

### no-new-privileges

Docker's `no-new-privileges` cancels file capabilities, so `nmap-raw` couldn't open a
raw socket and the runner refuses to start. On a host that sets it for every container
(`"no-new-privileges": true` in `daemon.json`), either:

- exempt the runner: `security_opt: ["no-new-privileges=false"]` (better), or
- run it as root with only `NET_RAW`: `user: "0"`, `cap_drop: [ALL]`,
  `cap_add: [NET_RAW]`, and `EASM_WORK_DIR=/tmp/easm`, since root without other
  capabilities can't use the image's `/work`, which belongs to the `easm` user. Plain
  `nmap` then opens raw sockets itself, and every process the runner starts has
  `NET_RAW`, the scripts' included.

## The packet budget

One budget, `EASM_PACKET_BUDGET` packets a second (300 by default), covers every Nmap
process the runner runs. Each of its at most `EASM_MAX_CONCURRENT` processes gets an
equal share, as both `--min-rate` and `--max-rate`, and a job may ask for less.

The scan host's connection tracking sets the budget, not Nmap. Every probe to a port
that doesn't answer holds an entry in Linux's connection-tracking table (through
Docker's NAT) and, on EC2, in the instance's own tracking allowance, for about 120
seconds. Above the smaller of the two, a scan silently loses open ports, which Nmap
reports as filtered, and the host's own connections start failing. In the lab checks of
17 December 2026, on a 2-vCPU, 4 GiB EC2 instance, 300 a second lost nothing; 500 lost
up to 4 of 25 open ports and failed 1% of the host's own requests; 5,000 found as few as
none of the 25. On an m7i.xlarge, 2,000 a second lost nothing.

Raise it from the host's tables: about 0.7 × the smaller table ÷ 120.

```bash
sysctl net.netfilter.nf_conntrack_max            # Linux: 65,536 up to 4 GiB of memory, 262,144 above
ethtool -S eth0 | grep conntrack_allowance       # EC2: the instance's allowance and how much is left
```

At 300 a second, a weekly all-ports pass of 256 hosts takes about 31 hours.

## Where to run it

On a host of its own, never on the SOC server: abuse complaints and blocklists land on
the scanning address. At a provider whose terms allow authorised scanning (Hetzner's
forbid it), from static addresses the MSSP publishes to its customers, with reverse DNS
naming the scanner, a web page on the address explaining it, and an abuse contact. AWS's
[network scanning guidelines](https://aws.amazon.com/blogs/security/introducing-guidelines-for-network-scanning/)
ask the same of anyone scanning workloads on AWS, and for HTTP a user agent that names
the scanner and an opt-out page: set `EASM_HTTP_USER_AGENT`. EC2 blocks outbound TCP
port 25 over IPv4 by default, so SMTP isn't seen over IPv4 from there unless AWS lifts
the limit for the account. List the scan host's public addresses in
`EASM_PUBLIC_ADDRESSES`: every scan's summary carries them.

`docker-compose.yml` has the service, commented out, for labs: it runs the published
image, keeps only `NET_RAW`, and gives the runner a dual-stack network of its own as its
default route (`gw_priority`, Docker Engine 28 and Compose 2.33 or later), so scans
leave over IPv4 and IPv6 while `copilot-backend` reaches the runner on the stack's
network. Docker picks a unique local IPv6 prefix for it and masquerades it, so the
probes leave from the host's own address.

## API

Every `/v1` route needs `Authorization: Bearer $EASM_RUNNER_TOKEN` (at least 32
characters). Without such a token the runner answers 503 to everything, so the rest of
the stack still starts. Every answer is `no-store`. An error is
`{"detail": "<fixed text>", "code": "<code>"}`: no request value, tool message or
anything a scanned host sent is ever echoed. A 422 names only the fields that were
wrong and the kind of problem (`fields: [{"field": "targets.3", "problem": "not_public"}]`).

| Route | |
| - | - |
| `GET /healthz` | Liveness for Docker (no token) |
| `GET /v1/health` | Nmap's version and how raw sockets are reached, the tools' versions, the profiles, the budget and each process's share, the user agent, the declared addresses, subfinder's sources |
| `POST /v1/jobs` | Starts a job: `202` and the job. `429 busy` while `EASM_MAX_CONCURRENT` jobs run, `429 too_many_jobs` at `EASM_MAX_JOBS` held |
| `GET /v1/jobs/{job_id}` | `status` (`running`, `completed`, `partial`, `failed`, `cancelled`), `progress`, `records`, `warnings`, `error` |
| `GET /v1/jobs/{job_id}/result` | The result, as NDJSON ([below](#the-result)); `409 not_ready` unless `completed` or `partial` |
| `DELETE /v1/jobs/{job_id}` | Stops the job if it runs, then deletes everything it left: `204` |

Three kinds of job. Nothing in a request is ever passed on as a command-line option:
addresses and names are checked by shape, numbers by range, profiles and sources by
name, and unknown fields are refused.

**A scan** of addresses by profile:

```json
{
  "kind": "scan",
  "profile": "daily",
  "targets": ["203.0.113.0/28", "2001:db8::10"],
  "exclude": ["203.0.113.5"],
  "extra_ports": [8834],
  "options": {"timeout_seconds": 172800, "max_rate": 100, "ssl_enum_ciphers": false}
}
```

| Profile | Discovery (`nmap-raw`, SYN or UDP) | Then |
| - | - | - |
| `daily` | Nmap's top 1,000 TCP ports, then CoPilot's 32 must-not-miss ports and `extra_ports` | Version detection and the service scripts on the open ports; the TLS scripts where version detection found TLS, and on RDP |
| `weekly` | All 65,535 TCP ports | The same |
| `udp` | DNS, NTP, SNMP, IKE, SSDP, mDNS and memcached, with their scripts | Nothing |

Every address must be public: the runner refuses private, shared, reserved and
documentation space, IPv4 ranges wider than /16 (/20 for reverse DNS), and IPv6 other
than single addresses; a job takes at most 65,536 IPv4 and 4,096 IPv6 addresses. They
are scanned 256 at a time, one family at a time, and each chunk's records are written
when it is done. Hosts are grouped by their exact set of open ports for version
detection, so each process scans exactly the ports it reports on; a host with more
than 256 open ports (a tarpit or an edge) is reported, not enriched.
`ssl-enum-ciphers` is in Nmap's intrusive category too, so it runs only when a job asks.

**A discovery** of names:

```json
{
  "kind": "discover",
  "domains": ["example.com"],
  "names": ["vpn.example.com"],
  "reverse": ["203.0.113.0/24"],
  "options": {"sources": ["crtsh", "scanmalware"], "max_names": 20000}
}
```

subfinder looks for the domains' names in passive sources ([below](#discovery-sources)),
dnsx resolves them and the given names (a wildcard parent is checked, so a name that
only answers through a wildcard says so) and looks up reverse DNS, and cdncheck names
the CDN, cloud or WAF in front of each address.

**A probe** of names over HTTP and TLS:

```json
{
  "kind": "probe",
  "targets": [{"name": "www.example.com", "addresses": ["203.0.113.10"]}],
  "http_ports": [80, 443],
  "tls_ports": [443]
}
```

Most web services answer only when asked by name, so web and TLS detail comes from
names. The probes connect only to the addresses the backend vetted, whatever a name
resolves to by then: httpx resolves each name itself but may connect only to those
(`-allow`). S3, a CDN or a load balancer can answer with other addresses at every lookup,
so a name that leads httpx to none it may connect to is asked a second time at the first
of its `addresses`, still by name. httpx follows no redirect. tlsx connects to the vetted
addresses with each name as SNI.

## The result

`GET /v1/jobs/{id}/result` is NDJSON: a summary line, then one record a line.

The summary: `schema` (`copilot-easm.result.v1`), `type: "summary"`, `job_id`, `kind`,
`profile`, `status`, `runner_version`, `started_at`, `finished_at`, `records`,
`warnings` (codes and counts), `error`, and per kind:

- a scan: `nmap` (version, raw-socket mode), `source` (the scan's local source address
  per family, and `declared`: `EASM_PUBLIC_ADDRESSES`), `targets`, `rate`,
  `user_agent`, `chunks`, `groups` (each chunk's `family`, its `targets` as ranges, and
  when it was `started_at` and `finished_at`; a job stopped during a chunk lists it
  without a finish), `passes` (each Nmap pass's arguments, ports, processes, hosts,
  timeouts, unroutable hosts, send errors, time) and `counts`;
- a discovery: `sources`, the tools' versions and `counts`;
- a probe: `source` (`declared`), `user_agent`, the tools' versions and `counts`.

A `partial` job stopped early (its time limit, or a later step failing) after some of
it finished: the result holds exactly the finished units (a scan's chunks; a probe's
first HTTP look, its second and each TLS group), and the summary says why it stopped.

| Record | Fields |
| - | - |
| `host` | `address`, `family`, `state` (`up`, `timed_out`, `no_route`, `missing`), each pass's state, `enrichment` (`done`, `timed_out`, `failed`, `skipped_too_many_ports`, `not_needed`), `ports`, `host_scripts` |
| `name` | `name`, `origins` (domain, name), `sources`, `resolved`, `a`, `aaaa`, `cname`, `wildcard` |
| `address` | `address`, `family`, `public`, `names`, `edge` (cdncheck's CDN, cloud or WAF) |
| `reverse` | `address`, `names` |
| `web` | `name`, `address`, `port`, `scheme`, `status` (`ok`, `refused`, `timeout`, `not_allowed`, `no_address`, `no_answer`, `failed`), `status_code`, `title`, `server`, `content_type`, `content_length`, `location`, `technologies`, `cname`, `cdn`, `body_sha256`, `header_sha256`, `certificate` |
| `tls` | `name` (the SNI), `address`, `port`, `status` (`ok`, `closed`, `timeout`, `failed`), `version`, `cipher`, `certificate` |

A port on a `host`: `protocol`, `port`, `state: "open"`, `reason`, `found_by` (the
passes that saw it), `connect_state` (what the unprivileged connect scan saw),
`service` (Nmap's name, product, version, CPEs and the rest, bounded; never the raw
fingerprint), and `scripts`. Each script says how it went, so "nothing found" is never
confused with "never ran": `outcome` is `output` (with `output`, and `data` when the
script structures it: a certificate's subject, names and fingerprints; an SSH key's
type, bits and SHA-256 as `ssh-keygen` writes it), `empty` (it ran and returned
nothing), `failed` (with a `reason`: a known failure for that Nmap version, the reason
Nmap gave, or `error`) or `timeout`. A script that never started on a port isn't
listed. Everything a scanned host or a tool sent is cleaned and bounded.

## Settings

| Variable | Default | |
| - | - | - |
| `EASM_RUNNER_TOKEN` | none | Required, at least 32 characters (`openssl rand -hex 32`); the backend sends the same value |
| `EASM_PACKET_BUDGET` | 300 | Packets a second for all of the runner's Nmap processes together (10–100,000) |
| `EASM_MAX_CONCURRENT` | 2 | Jobs at once (1–8), which share the budget |
| `EASM_SCAN_TIMEOUT` | 172800 | Seconds before a scan is stopped (300–604,800), unless the job sets its own |
| `EASM_DISCOVER_TIMEOUT` | 3600 | Seconds, for a discovery (60–86,400) |
| `EASM_PROBE_TIMEOUT` | 3600 | Seconds, for a probe (60–86,400) |
| `EASM_JOB_TTL_SECONDS` | 86400 | A finished job's result is deleted after this, if the backend hasn't already |
| `EASM_MAX_JOBS` | 200 | Jobs held at once, finished ones included |
| `EASM_HTTP_USER_AGENT` | `CoPilot-EASM/<version> (authorised external attack surface scan)` | The user agent of httpx and Nmap's HTTP scripts: name the MSSP and its opt-out page. Printable ASCII, no quotes or backslashes |
| `EASM_PUBLIC_ADDRESSES` | none | The scan host's published addresses, comma-separated, recorded in every scan's and probe's summary |
| `EASM_RESOLVERS` | the host's | DNS resolvers for dnsx and httpx, comma-separated addresses |
| `EASM_WORK_DIR` | `/work` | Where jobs keep their files |
| `HTTP(S)_PROXY`, `NO_PROXY` | none | Passed on to subfinder only: a scan or probe through a proxy would come from the proxy's address |

Jobs live in memory, in one uvicorn worker. A restart forgets them and empties the
work directory; the backend then gets a 404 for the job.

## Discovery sources

subfinder's default sources include some whose terms forbid commercial use, and some
that are gone, so the runner always passes its own list (`runner/sources.py`, checked
against subfinder 2.17.0):

- **On by default**: crt.sh, [ScanMalware](https://scanmalware.com) and Common Crawl.
  ScanMalware's terms allow its results to protect your organisation or your customers,
  with credit where they are published, and no bulk resale: CoPilot credits it wherever
  it shows a name found there.
- **Opt-in**, per job: RapidDNS, Anubis, THC and crt.name. They publish no terms, so
  ideally with the operator's written OK.
- **Never**: sources whose terms forbid this use (subdomaincenter, waybackarchive,
  shodanct, hackertarget, hudsonrock) and sources that are gone.

Each source is asked within its operator's published or reported limits (subfinder's
`-rls`).

## Tests

```bash
cd easm-runner
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

No Nmap, no ProjectDiscovery tool and no network are needed. Fakes (`tests/fakes/`)
stand in for every tool: `fake_nmap.py` answers each pass with Nmap-shaped XML and debug
lines, `fake_pd.py` the five tools with their JSON lines, from a plan each test writes.
The parsers are tested on recorded output (`tests/fixtures/`): Nmap 7.993 and 7.95 XML
and debug lines, failed scripts included, and each tool's JSON lines, all rewritten to
documentation addresses and example names.

The image itself is checked by starting it, as CI does before every push: with only
`NET_RAW`, `GET /v1/health` must report Nmap 7.993, `raw_mode: "capability"` and no
warnings, and `nmap-raw` must find the runner's own port open in a SYN scan of the
container's loopback address.

```bash
# From the repository's root
docker build -t copilot-easm:test easm-runner
token=$(openssl rand -hex 32)
docker run -d --name easm-test --cap-drop ALL --cap-add NET_RAW \
    -e EASM_RUNNER_TOKEN="$token" -p 127.0.0.1:18080:8080 copilot-easm:test
# Once it has started, in a few seconds
curl -s -H "Authorization: Bearer $token" http://127.0.0.1:18080/v1/health
docker exec easm-test /usr/local/libexec/copilot-easm/nmap-raw --privileged -n -Pn -sS -p 8080 127.0.0.1
docker rm -f easm-test
```

## Upgrading

### Upgrading a tool

Change its `version`, URLs and SHA-256s in `tools.json`, from the release's own
checksums file (`<tool>_<version>_checksums.txt`). The build checks each download
against them, checks that the binary is a Linux program for the image's architecture,
and that it reports that version, and keeps its licence beside it in
`/opt/copilot-easm/tools/<tool>/`. Then run a job of each kind against a lab: a changed
JSON field shows as a record with nulls where there were values.

### Upgrading Python

Change `PYTHON_IMAGE` in the `Dockerfile`, tag and digest
(`docker buildx imagetools inspect python:3.12-slim-trixie`).

### Upgrading Nmap

Change `NMAP_VERSION` and `NMAP_SHA256` in the `Dockerfile`, from
`https://nmap.org/dist/sigs/nmap-<version>.tar.bz2.digest.txt`. Test the new version
first: record its XML and debug output for the fixtures, check `KNOWN_FAILURES` in
`runner/scripts.py` against its script failures (a script that says nothing where the
version before had an answer is one too), and add it to `TESTED_NMAP_VERSIONS` in
`runner/toolchain.py` (`tests/test_build.py` fails while the Dockerfile builds a version
that isn't there).

## Licences

The runner is part of CoPilot (AGPL-3.0). Nmap is under the Nmap Public Source License:
its licence, the licences of the libraries it bundles and the source the image's Nmap
was built from are in `/usr/local/share/doc/nmap/`. ProjectDiscovery's tools are
MIT-licensed; their licence files are in the image beside each tool. Debian's packages
carry theirs in `/usr/share/doc/<package>/copyright`.
