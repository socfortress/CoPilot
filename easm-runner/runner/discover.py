"""Discovery jobs: names under a customer's domains, what they resolve to, and the
reverse names of its ranges.

1. subfinder asks the chosen passive sources (runner/sources.py) for names under each
   domain. Its failure isn't the job's: the given names still resolve.
2. dnsx resolves every name (A, AAAA, CNAME), plus one random name under each parent, so
   a wildcard record is told apart from real names: a name whose addresses all come from
   its parent's wildcard (or whose CNAME chain is the wildcard's) is marked ``wildcard``.
3. dnsx looks up the PTR names of the requested addresses.
4. cdncheck marks the addresses of CDN, WAF and cloud edges, which CoPilot checks by name
   and never port-scans.

Records: one ``name`` per name kept, one ``address`` per address a name resolved to, one
``reverse`` per address with a PTR name. Nothing here sends a packet to a customer's host:
DNS goes to the resolvers, subfinder to its sources.
"""

from __future__ import annotations

import ipaddress
import secrets

from runner import addresses
from runner import names
from runner.jobs import JobContext
from runner.jobs import JobFailure
from runner.layout import OUT_DIR
from runner.models import DiscoverRequest
from runner.pd_output import DnsAnswer
from runner.pd_output import cdncheck_edges
from runner.pd_output import dnsx_answers
from runner.pd_output import dnsx_ptr
from runner.pd_output import subfinder_names
from runner.sources import RATE_LIMITS

MAX_PARENTS = 1000


def is_wildcard(answer: DnsAnswer, probe: DnsAnswer | None) -> bool:
    if probe is None:
        return False
    if answer.cname and probe.cname and answer.cname == probe.cname:
        return True
    found = answer.addresses()
    return bool(found) and found <= probe.addresses()


def _resolver_arguments(resolvers: tuple[str, ...]) -> list[str]:
    return ["-r", ",".join(resolvers)] if resolvers else []


def _ignore(_line: str) -> None:
    """Tool messages are never relayed or logged: they can name the customer's hosts."""


class DiscoverJob:
    def __init__(self, ctx: JobContext, request: DiscoverRequest) -> None:
        self.ctx = ctx
        self.request = request
        self.tools = ctx.toolchain.tools
        self.max_names = request.options.max_names
        # name -> origins ("domain", "given", "subfinder") and passive sources
        self.names: dict[str, dict] = {}
        self.capped = False

    def _add(self, name: str, origin: str, sources: set[str] | None = None) -> None:
        entry = self.names.get(name)
        if entry is None:
            if len(self.names) >= self.max_names:
                self.capped = True
                return
            entry = self.names[name] = {"origins": [], "sources": set()}
        if origin not in entry["origins"]:
            entry["origins"].append(origin)
        if sources:
            entry["sources"].update(sources)

    async def subfinder(self) -> None:
        sources = self.request.options.chosen_sources()
        if not self.request.domains or not sources:
            return
        self.ctx.set_progress(step="subfinder")
        domains_file = self.ctx.write_lines("domains", self.request.domains)
        output = self.ctx.path(OUT_DIR, "subfinder", ".jsonl")
        # subfinder's own limit, in minutes: half the job's time, at most 30 minutes.
        minutes = max(1, min(30, self.ctx.job.timeout // 120))
        limits = [limit for limit in RATE_LIMITS if limit.split("=", 1)[0] in sources]
        argv = [
            *self.tools["subfinder"],
            "-dL",
            str(domains_file),
            "-s",
            ",".join(sources),
            "-oJ",
            "-cs",
            "-silent",
            "-nc",
            "-duc",
            "-timeout",
            "30",
            "-max-time",
            str(minutes),
            "-t",
            "10",
            "-rls",
            ",".join(limits),
        ]
        exit_code = await self.ctx.run(argv, feed=_ignore, stdout_path=output, proxies=True)
        if exit_code != 0:
            self.ctx.warn("subfinder_failed")
        for name, found_by in sorted(subfinder_names(output, self.request.domains).items()):
            self._add(name, "subfinder", found_by)
        output.unlink(missing_ok=True)

    async def resolve(self, queries: list[str], *, ptr: bool = False) -> dict:
        if not queries:
            return {}
        self.ctx.set_progress(step="reverse_dns" if ptr else "dns")
        input_file = self.ctx.write_lines("dns", queries)
        output = self.ctx.path(OUT_DIR, "dnsx", ".jsonl")
        records = ["-ptr"] if ptr else ["-a", "-aaaa", "-cname"]
        argv = [
            *self.tools["dnsx"],
            "-l",
            str(input_file),
            *records,
            "-j",
            "-or",
            "-silent",
            "-nc",
            "-duc",
            "-retry",
            "2",
            "-t",
            "25",
            "-rl",
            "200",
            *_resolver_arguments(self.ctx.settings.resolvers),
        ]
        exit_code = await self.ctx.run(argv, feed=_ignore, stdout_path=output)
        if exit_code != 0:
            raise JobFailure("tool_failed")
        answers = dnsx_ptr(output) if ptr else dnsx_answers(output)
        output.unlink(missing_ok=True)
        return answers

    async def edges(self, found: list[str]) -> dict[str, dict]:
        if not found:
            return {}
        self.ctx.set_progress(step="cdncheck")
        input_file = self.ctx.write_lines("edges", found)
        output = self.ctx.path(OUT_DIR, "cdncheck", ".jsonl")
        argv = [*self.tools["cdncheck"], "-i", str(input_file), "-j", "-silent", "-nc", "-duc"]
        exit_code = await self.ctx.run(argv, feed=_ignore, stdout_path=output)
        if exit_code != 0:
            raise JobFailure("tool_failed")
        edges = cdncheck_edges(output)
        output.unlink(missing_ok=True)
        return edges

    async def run(self) -> None:
        for domain in self.request.domains:
            self._add(domain, "domain")
        for name in self.request.names:
            self._add(name, "given")
        await self.subfinder()
        if self.capped:
            self.ctx.warn("names_capped")

        parents = sorted({parent for parent in (names.parent(name) for name in self.names) if parent})
        if len(parents) > MAX_PARENTS:
            self.ctx.warn("wildcard_check_capped")
            parents = parents[:MAX_PARENTS]
        probes = {f"x{secrets.token_hex(8)}.{parent}": parent for parent in parents}
        answers = await self.resolve([*sorted(self.names), *probes])
        wildcards = {parent: answers.get(probe) for probe, parent in probes.items()}

        reverse_addresses = []
        if self.request.reverse:
            plan = addresses.Plan(ipaddress.ip_network(target) for target in self.request.reverse)
            reverse_addresses = [str(address) for family in (4, 6) for address in plan.addresses(family)]
        ptr = await self.resolve(reverse_addresses, ptr=True)

        found: dict[str, set[str]] = {}
        for name in self.names:
            answer = answers.get(name)
            if answer is not None:
                for value in answer.addresses():
                    found.setdefault(value, set()).add(name)
        edges = await self.edges(sorted(found, key=lambda value: (ipaddress.ip_address(value).version, ipaddress.ip_address(value))))

        allow = addresses.allowed_networks(self.ctx.settings.test_public_networks)
        counts = {"names": 0, "resolved": 0, "wildcard": 0, "addresses": 0, "edges": 0, "reverse": 0}
        for name in sorted(self.names):
            entry = self.names[name]
            answer = answers.get(name) or DnsAnswer()
            wildcard = is_wildcard(answer, wildcards.get(names.parent(name) or ""))
            resolved = bool(answer.addresses() or answer.cname)
            self.ctx.write(
                {
                    "type": "name",
                    "name": name,
                    "origins": entry["origins"],
                    "sources": sorted(entry["sources"]),
                    "resolved": resolved,
                    "a": answer.a,
                    "aaaa": answer.aaaa,
                    "cname": answer.cname,
                    "wildcard": wildcard,
                },
            )
            counts["names"] += 1
            counts["resolved"] += resolved
            counts["wildcard"] += wildcard
        for value in sorted(found, key=lambda text: (ipaddress.ip_address(text).version, ipaddress.ip_address(text))):
            parsed = ipaddress.ip_network(value)
            self.ctx.write(
                {
                    "type": "address",
                    "address": value,
                    "family": parsed.version,
                    "public": addresses.is_public(parsed, allow),
                    "names": sorted(found[value]),
                    "edge": edges.get(value),
                },
            )
            counts["addresses"] += 1
            counts["edges"] += value in edges
        for value in reverse_addresses:
            if value in ptr:
                self.ctx.write({"type": "reverse", "address": value, "names": ptr[value]})
                counts["reverse"] += 1
        self.ctx.details.update(
            {
                "sources": self.request.options.chosen_sources() if self.request.domains else [],
                "tools": {tool: self.ctx.toolchain.tool_versions.get(tool) for tool in ("subfinder", "dnsx", "cdncheck")},
                "counts": counts,
            },
        )
        self.ctx.unit_done()


async def run(ctx: JobContext, request: DiscoverRequest) -> None:
    await DiscoverJob(ctx, request).run()
