/**
 * The software that answers on an open port, and what Wazuh lists as vulnerable in it (#1468), in words: how CoPilot
 * found it, why it couldn't, and what isn't known never read as "none", with a host's own text kept apart.
 */
import type { Segment } from "../attackSurface"
import type { PortSoftware } from "@/types/attack-surface"
import { describe, expect, it } from "vitest"
import {
	byUrgency,
	epssText,
	hiddenText,
	leftoverSegments,
	noAgentText,
	softwareSegments,
	tracedSegments,
	unknownText,
	untracedSegments,
	verdictSegments,
	windowsSegments
} from "../software"
import { agentMatch, rated, software, untraced, vulnerability } from "./fixtures"

/** A sentence with what a host wrote in «». */
function marked(segments: Segment[] | null): string | null {
	return segments && segments.map(part => (part.untrusted ? `«${part.text}»` : part.text)).join("")
}

const VULNERABLE = rated({ high: 1 })
/** One that is on CISA's list. */
const KNOWN = vulnerability({ severity: "critical", kev: { added: "2026-12-18", ransomware: false } })

/** A part of Windows: it has no package of its own. */
function windows(name: string, over: Partial<PortSoftware> = {}): PortSoftware {
	return software({
		name,
		version: "10.0.20348.2113",
		packages: null,
		method: "system",
		evidence: { process: "System" },
		vulnerabilities: VULNERABLE,
		...over
	})
}

describe("the software that answers on a port", () => {
	it("is named with its version, and a part of Windows with Windows' own", () => {
		expect(marked(softwareSegments(software()))).toBe("«NGINX» «1.24.0-2ubuntu7»")
		expect(marked(softwareSegments(software({ version: null })))).toBe("«NGINX»")
		expect(marked(softwareSegments(windows("SMB")))).toBe("«SMB» (Windows «10.0.20348.2113»)")
		expect(marked(softwareSegments(windows("SMB", { version: null })))).toBe("«SMB» (Windows)")
		expect(marked(softwareSegments(untraced("container")))).toBe("Not known")
	})

	it("comes with how CoPilot found it", () => {
		const how = (method: PortSoftware["method"], evidence: PortSoftware["evidence"]) =>
			marked(tracedSegments(software({ method, evidence })))
		expect(how("service", { service: "nginxsvc", process: "nginx.exe" })).toBe(
			"The Windows service «nginxsvc» listens on the port («nginx.exe»)."
		)
		expect(how("parent", { service: "postgresql-x64-16", process: "postgres.exe" })).toBe(
			"«postgres.exe» listens on the port, started by the Windows service «postgresql-x64-16»."
		)
		expect(how("name", { process: "nginx" })).toBe("«nginx» listens on the port.")
		expect(how("name", { process: "master", recognised: "Postfix smtpd" })).toBe(
			"«master» listens on the port, and the scan recognised «Postfix smtpd»."
		)
		expect(how("system", {})).toBe("Windows itself answers on the port.")
		expect(how("system", { service: "W3SVC" })).toBe(
			"Windows itself answers on the port, and the service «W3SVC» runs."
		)
		expect(how("system", { recognised: "Microsoft IIS httpd 10.0" })).toBe(
			"Windows itself answers on the port, and the scan recognised «Microsoft IIS httpd 10.0»."
		)
		expect(how("scan", { recognised: "nginx 1.24.0", port: 8080, process: "nginx" })).toBe(
			"The scan recognised «nginx 1.24.0», which listens on port 8080 of the agent («nginx»)."
		)
		expect(how("scan", { recognised: "Microsoft Terminal Services", service: "TermService" })).toBe(
			"The scan recognised «Microsoft Terminal Services», and the agent runs the service «TermService»."
		)
		expect(how("scan", { recognised: "OpenSSH 9.6p1", process: "systemd" })).toBe(
			"The scan recognised «OpenSSH 9.6p1», which the agent has, and «systemd» listens on the port."
		)
	})

	it("names its packages, unless the only one is called what it is", () => {
		const packages = (...names: string[]) => names.map(name => ({ name, version: "1.0" }))
		const how = (over: Partial<PortSoftware>) => marked(tracedSegments(software(over)))
		expect(how({ packages: packages("nginx") })).toBe("«nginx» listens on the port.")
		expect(how({ packages: packages("nginx-core") })).toBe(
			"«nginx» listens on the port. Its package is «nginx-core»."
		)
		expect(how({ packages: packages("nginx", "nginx-core", "nginx-common") })).toBe(
			"«nginx» listens on the port. Its packages are «nginx», «nginx-core» and «nginx-common»."
		)
	})

	it("says when the inventory has a package in two versions", () => {
		const twice = [
			{ name: "nginx", version: "1.24.0-2ubuntu7" },
			{ name: "nginx", version: "1.24.0-2ubuntu7.4" }
		]
		expect(marked(leftoverSegments(software({ packages: twice })))).toBe(
			"Wazuh's inventory has «nginx» as «1.24.0-2ubuntu7» and «1.24.0-2ubuntu7.4». One of them may be left from before an update."
		)
		expect(leftoverSegments(software({ packages: [twice[0], twice[0]] }))).toBeNull()
		expect(leftoverSegments(software())).toBeNull()
		expect(leftoverSegments(windows("SMB"))).toBeNull()
	})

	it("isn't known for a reason", () => {
		const why = (problem: PortSoftware["problem"], evidence: PortSoftware["evidence"] = {}) =>
			marked(untracedSegments(untraced(problem, evidence)))
		expect(why("no_inventory")).toContain("lists no listening port of this agent at all")
		expect(why("ambiguous")).toContain("Two agents report to Wazuh with this ID and name")
		expect(why("not_listening", { own_address: true })).toBe(
			"Wazuh's inventory lists nothing that listens on the port. It may have opened since the agent last reported."
		)
		expect(why("not_listening")).toBe(
			"Wazuh's inventory lists nothing that listens on the port. The agent may answer on another one, or pass it on to a container or another computer."
		)
		expect(why("no_process")).toContain("doesn't say which process listens on the port")
		expect(why("container", { process: "docker-proxy" })).toBe(
			"A container answers («docker-proxy»). Wazuh's inventory of the agent doesn't cover what is in it."
		)
		expect(why("hands_over", { process: "systemd" })).toBe(
			"«systemd» listens on the port for another program, and Wazuh's inventory doesn't say which."
		)
		expect(why("interpreter", { process: "java" })).toBe(
			"«java» listens on the port. It runs other programs, and Wazuh's inventory doesn't say which."
		)
		expect(why("no_package", { process: "acme.exe", service: "AcmeSvc" })).toBe(
			"«acme.exe» listens on the port (the Windows service «AcmeSvc»), and CoPilot found no package that it comes with."
		)
		expect(why("no_package", { process: "acmed" })).toBe(
			"«acmed» listens on the port, and CoPilot found no package that it comes with."
		)
	})

	it("isn't all known where Windows answers for something else", () => {
		const why = (problem: PortSoftware["problem"], process: string) =>
			marked(untracedSegments(untraced(problem, { process })))
		expect(why("hands_over", "System")).toBe(
			"Windows itself answers on the port for another program or service, and Wazuh's inventory doesn't say which."
		)
		// An agent from before Wazuh 4.14.
		expect(why("no_services", "System")).toBe(
			"Windows itself answers on the port for another program or service, and only the agent's services would say which. Wazuh's inventory has none of them: agents report them from Wazuh 4.14 on."
		)
		expect(why("no_services", "acme.exe")).toBe(
			"«acme.exe» listens on the port, and only the agent's Windows services would say what it belongs to. Wazuh's inventory has none of them: agents report them from Wazuh 4.14 on."
		)
	})
})

describe("its vulnerabilities", () => {
	it("put what is known to be exploited first, then the likeliest, the worst, what isn't known, and what has none", () => {
		const one = (name: string, over: Partial<PortSoftware>) =>
			software({ name, vulnerabilities: VULNERABLE, ...over })
		const scored = one("scored", { epss: 0.02 })
		const likely = one("likely", { epss: 0.9, vulnerabilities: rated({ low: 1 }) })
		// Its score is what someone thinks of the next 30 days: this one is exploited already.
		const exploited = one("exploited", { epss: 0.0004, listed: [vulnerability(), KNOWN] })
		// A CVE without a score isn't one with a score of 0, and comes after every scored one.
		const unscored = one("unscored", { vulnerabilities: rated({ critical: 1 }) })
		const milder = one("milder", { vulnerabilities: rated({ medium: 9 }) })
		const all = [software(), milder, untraced("container"), null, unscored, scored, likely, exploited]
		const sorted = all.sort(byUrgency)
		expect(sorted.map(found => found?.problem ?? found?.name ?? "not looked at")).toEqual([
			"exploited",
			"likely",
			"scored",
			"unscored",
			"milder",
			"container",
			"not looked at",
			"NGINX"
		])
	})

	it("that a short list leaves out are named when they are the worst", () => {
		const listed = (...severities: ("critical" | "high" | "medium")[]) =>
			severities.map(severity => vulnerability({ severity }))
		expect(hiddenText(listed("critical", "high", "high", "medium"))).toBe("1 critical and 2 high not shown")
		expect(hiddenText(listed("high"))).toBe("1 high not shown")
		expect(hiddenText(listed("medium"))).toBe("")
		// Those that attackers are known to exploit come first, and are counted once.
		expect(hiddenText([KNOWN, ...listed("medium")])).toBe("1 known to be exploited not shown")
		expect(hiddenText([KNOWN, KNOWN, ...listed("critical", "high")])).toBe(
			"2 known to be exploited, 1 critical and 1 high not shown"
		)
	})

	it("aren't known for a reason a row has room for, each once, of the agents that count", () => {
		expect(
			unknownText([
				agentMatch({ software: [untraced("container"), untraced("container")] }),
				agentMatch({ software: [software({ problem: "no_data" }), software()] }),
				agentMatch({ state: "suggested", software: [] })
			])
		).toBe("in a container, no data from Wazuh")
		expect(unknownText([agentMatch({ software: [windows("HTTP.sys"), untraced("no_services")] })])).toBe(
			"no inventory of its services"
		)
		expect(unknownText([agentMatch({ software: [] })])).toBe("not looked at yet")
		expect(unknownText([agentMatch({ software: [software({ vulnerabilities: VULNERABLE }), software()] })])).toBe(
			""
		)
	})

	it("can't be told without an agent that counts", () => {
		expect(noAgentText([])).toBe("Not known: no agent is known behind it")
		expect(noAgentText([agentMatch({ state: "suggested" })])).toBe("Not known until someone confirms the agent")
	})

	it("say so when none shows, and why", () => {
		expect(marked(verdictSegments(software()))).toBe("Wazuh lists no vulnerability in it.")
		expect(marked(verdictSegments(windows("SMB", { vulnerabilities: rated() })))).toBe(
			"None of the vulnerabilities that Wazuh lists in Windows names «SMB»."
		)
		expect(marked(verdictSegments(software({ problem: "no_data" })))).toContain(
			"so it isn't known whether this has any"
		)
		// The list says the rest.
		expect(verdictSegments(software({ vulnerabilities: VULNERABLE }))).toBeNull()
		expect(verdictSegments(windows("SMB"))).toBeNull()
	})

	it("of the parts of Windows are explained once for the port", () => {
		expect(marked(windowsSegments([windows("IIS"), windows("HTTP.sys"), windows("IIS")]))).toBe(
			"Wazuh finds vulnerabilities in Windows as a whole. Shown are those whose description names «IIS» or «HTTP.sys», so one can be missing, or be about something else."
		)
		// Nothing of Windows shows.
		expect(windowsSegments([windows("SMB", { vulnerabilities: rated() }), untraced("no_package")])).toBeNull()
		expect(windowsSegments([software({ vulnerabilities: VULNERABLE })])).toBeNull()
	})

	it("have an EPSS score as the Vulnerabilities page writes it, and none isn't 0", () => {
		expect(epssText(0.94421)).toBe("94.4%")
		expect(epssText(0.00042)).toBe("0.04%")
		expect(epssText(0)).toBe("0.00%")
		expect(epssText(null)).toBe("—")
	})
})
