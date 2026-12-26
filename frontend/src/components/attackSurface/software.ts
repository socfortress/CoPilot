/**
 * The software that answers on an open port, and what Wazuh lists as vulnerable in it (#1468): the words for it. Pure.
 *
 * CoPilot finds it through Wazuh's inventory of the agent behind the port. Where it can't, it says why, which never reads
 * as "no vulnerabilities". The names of processes, services, packages and of what the scan recognised are a host's:
 * untrusted segments.
 */
import type { Segment } from "./attackSurface"
import type {
	AgentMatch,
	PortSoftware,
	PortVulnerability,
	SoftwareProblem,
	VulnerableFilter
} from "@/types/attack-surface"
import { epssPercent } from "@/components/vulnerabilities/findings"
import { inBrackets, listOf, sentence, severityEntries, totalOf, WORST_FIRST } from "./attackSurface"

export const VULNERABLE_FILTER_OPTIONS: { label: string; value: VulnerableFilter | "all" }[] = [
	{ label: "Vulnerable or not", value: "all" },
	{ label: "Critical", value: "critical" },
	{ label: "Critical or high", value: "high" },
	{ label: "Any vulnerability", value: "any" },
	{ label: "None listed", value: "none" },
	{ label: "Not known", value: "unknown" }
]

/** Whether only ports with a vulnerability that CoPilot knows of are asked for. That leaves out those it can't tell of. */
export function asksForKnown(filter: VulnerableFilter | "all", search: string): boolean {
	return ["critical", "high", "any"].includes(filter) || search.trim().toUpperCase().startsWith("CVE-")
}

/** What an EPSS score is, where one is shown. */
export const EPSS_HINT = "How likely it is that a vulnerability is exploited in the next 30 days (EPSS)"

/** What says that attackers are known to exploit a vulnerability. That doesn't say that they did here. */
export const KEV_LABEL = "Known exploited"

/** What to say when CoPilot has no recent copy of CISA's list: without the label, a vulnerability can be on it all the same. */
export const NO_KEV =
	"CoPilot has no recent copy of CISA's list of known exploited vulnerabilities, so what is on it may not be marked here."

/** How many of a piece of software's vulnerabilities show at first. */
export const FIRST_LISTED = 5

/** An EPSS score, 0 to 1, as a percentage. "—" without one. */
export function epssText(score: number | null): string {
	return epssPercent(score === null ? null : String(score))
}

// --- what a row has room for ------------------------------------------------------------------------------

const PROBLEM_LABELS: Record<SoftwareProblem, string> = {
	no_inventory: "no inventory of its ports",
	ambiguous: "two agents share its ID",
	not_listening: "nothing listens there",
	no_process: "process not named",
	container: "in a container",
	hands_over: "program not named",
	interpreter: "program not named",
	no_services: "no inventory of its services",
	no_package: "package not found",
	no_data: "no data from Wazuh"
}

/** Why it isn't known what is vulnerable behind a port, or not of all that is there. "" when it is. */
export function unknownText(agents: AgentMatch[]): string {
	const reasons = agents
		.filter(match => match.state === "matched")
		.flatMap(match =>
			match.software.length
				? match.software.map(one => one.problem && (PROBLEM_LABELS[one.problem] ?? one.problem))
				: ["not looked at yet"]
		)
	return [...new Set(reasons.filter(Boolean))].join(", ")
}

/** Why there is nothing to say of a port's vulnerabilities: no agent counts there. */
export function noAgentText(agents: AgentMatch[]): string {
	return agents.length ? "Not known until someone confirms the agent" : "Not known: no agent is known behind it"
}

// --- what to look at first --------------------------------------------------------------------------------

/**
 * Sorts what answers on a port: what is known to be exploited first, then the likeliest to be, then the worst, what isn't
 * known, and what has nothing listed. Null is an agent that CoPilot hasn't looked at yet.
 */
export function byUrgency(a: PortSoftware | null, b: PortSoftware | null): number {
	const [first, second] = [urgency(a), urgency(b)]
	const at = first.findIndex((value, index) => value !== second[index])
	return at < 0 ? 0 : first[at] - second[at]
}

function urgency(software: PortSoftware | null): number[] {
	const worst = severityEntries(software?.vulnerabilities)[0]
	if (!software || !worst) return [!software || software.problem ? 1 : 2]
	const known = software.listed?.some(one => one.kev)
	// Without a score isn't the same as with a score of 0.
	const score = [software.epss === null ? 1 : 0, -(software.epss ?? 0)]
	return [0, known ? 0 : 1, ...score, WORST_FIRST.indexOf(worst.severity)]
}

/** The worst of the vulnerabilities that a short list leaves out, each counted once. "" when none is high or worse. */
export function hiddenText(vulnerabilities: PortVulnerability[]): string {
	const others = vulnerabilities.filter(one => !one.kev)
	const counts = [
		{ count: vulnerabilities.length - others.length, what: "known to be exploited" },
		...["critical", "high"].map(what => ({ count: others.filter(one => one.severity === what).length, what }))
	]
	const hidden = listOf(counts.filter(({ count }) => count).map(({ count, what }) => `${count} ${what}`))
	return hidden.length ? `${hidden.map(({ text }) => text).join("")} not shown` : ""
}

// --- one piece of software --------------------------------------------------------------------------------

type Installed = Pick<PortSoftware, "version" | "packages">

/** "NGINX 1.24.0", or "Remote Desktop (Windows 10.0.20348.2762)" for a part of Windows. */
export function softwareSegments({ name, ...its }: Installed & Pick<PortSoftware, "name">): Segment[] {
	return name ? calledSegments([name], its) : sentence("Not known")
}

/** The same of several parts of Windows: "HTTP.sys and IIS (Windows 10.0.20348.2762)". */
export function calledSegments(names: string[], { version, packages }: Installed): Segment[] {
	const its = version ? [" ", { said: version }] : []
	return [...listOf(names), ...(packages ? sentence(...its) : sentence(" (Windows", ...its, ")"))]
}

function recognisedBy({ evidence }: PortSoftware): Segment[] {
	const { process, service, port } = evidence
	const recognised = sentence("The scan recognised ", { said: evidence.recognised ?? "?" })
	if (port)
		return [...recognised, ...sentence(`, which listens on port ${port} of the agent`), ...inBrackets(process)]
	if (service) return [...recognised, ...sentence(", and the agent runs the service ", { said: service })]
	const holder = process ? sentence(", and ", { said: process }, " listens on the port") : []
	return [...recognised, ...sentence(", which the agent has"), ...holder]
}

function listener(software: PortSoftware): Segment[] {
	const { process, service, recognised } = software.evidence
	const listens = sentence({ said: process ?? "?" }, " listens on the port")
	switch (software.method) {
		case "service":
			return [
				...sentence("The Windows service ", { said: service ?? "?" }, " listens on the port"),
				...inBrackets(process)
			]
		case "parent":
			return [...listens, ...sentence(", started by the Windows service ", { said: service ?? "?" })]
		case "name":
			return recognised ? [...listens, ...sentence(", and the scan recognised ", { said: recognised })] : listens
		case "system": {
			const said = service ? sentence(", and the service ", { said: service }, " runs") : []
			const seen = recognised ? sentence(", and the scan recognised ", { said: recognised }) : []
			return [...sentence("Windows itself answers on the port"), ...said, ...seen]
		}
		case "scan":
			return recognisedBy(software)
		default:
			return sentence(String(software.method))
	}
}

/** Its packages, unless the only one is called what the software is. */
function packagesOf({ name, packages }: PortSoftware): Segment[] {
	const names = [...new Set((packages ?? []).map(one => one.name))]
	if (!names.length || (names.length === 1 && names[0].toLowerCase() === name?.toLowerCase())) return []
	return [
		...sentence(names.length > 1 ? " Its packages are " : " Its package is "),
		...listOf(names),
		...sentence(".")
	]
}

/** How CoPilot knows that this is what answers. */
export function tracedSegments(software: PortSoftware): Segment[] {
	return [...listener(software), ...sentence("."), ...packagesOf(software)]
}

/** A package that the inventory has more than once: it can keep the old version beside the new one. */
export function leftoverSegments({ packages }: PortSoftware): Segment[] | null {
	const versions = new Map<string, Set<string>>()
	for (const { name, version } of packages ?? []) versions.set(name, (versions.get(name) ?? new Set()).add(version))
	const twice = [...versions].find(([, its]) => its.size > 1)
	if (!twice) return null
	const [name, its] = twice
	return [
		...sentence("Wazuh's inventory has ", { said: name }, " as "),
		...listOf([...its]),
		...sentence(". One of them may be left from before an update.")
	]
}

/** An agent of an older Wazuh. */
const NO_SERVICES = "Wazuh's inventory has none of them: agents report them from Wazuh 4.14 on."

/** Why it isn't known what answers, or not all of it. */
export function untracedSegments({ problem, evidence }: PortSoftware): Segment[] {
	const process = { said: evidence.process ?? "?" }
	const forAnother = "Windows itself answers on the port for another program or service, and"
	const byWindows = evidence.process === "System"
	switch (problem) {
		case "no_inventory":
			return sentence(
				"Wazuh's inventory lists no listening port of this agent at all. It may be switched off there."
			)
		case "ambiguous":
			return sentence(
				"Two agents report to Wazuh with this ID and name, so their inventories can't be told apart."
			)
		case "not_listening":
			return sentence(
				"Wazuh's inventory lists nothing that listens on the port.",
				evidence.own_address
					? " It may have opened since the agent last reported."
					: " The agent may answer on another one, or pass it on to a container or another computer."
			)
		case "no_process":
			return sentence("Wazuh's inventory doesn't say which process listens on the port.")
		case "container":
			return sentence(
				"A container answers (",
				process,
				"). Wazuh's inventory of the agent doesn't cover what is in it."
			)
		case "hands_over":
			if (byWindows) return sentence(`${forAnother} Wazuh's inventory doesn't say which.`)
			return sentence(
				process,
				" listens on the port for another program, and Wazuh's inventory doesn't say which."
			)
		case "interpreter":
			return sentence(
				process,
				" listens on the port. It runs other programs, and Wazuh's inventory doesn't say which."
			)
		case "no_services":
			if (byWindows) return sentence(`${forAnother} only the agent's services would say which. ${NO_SERVICES}`)
			return sentence(
				process,
				` listens on the port, and only the agent's Windows services would say what it belongs to. ${NO_SERVICES}`
			)
		case "no_package":
			return sentence(
				process,
				" listens on the port",
				...(evidence.service ? [" (the Windows service ", { said: evidence.service }, ")"] : []),
				", and CoPilot found no package that it comes with."
			)
		default:
			return sentence(String(problem))
	}
}

/** What is known of its vulnerabilities when none shows. Null when the list says it all. */
export function verdictSegments(software: PortSoftware): Segment[] | null {
	if (software.problem === "no_data") {
		return sentence(
			"Wazuh lists no vulnerabilities at all for this agent, so it isn't known whether this has any. Its vulnerability detection may be switched off."
		)
	}
	if (totalOf(software.vulnerabilities)) return null
	if (software.packages) return sentence("Wazuh lists no vulnerability in it.")
	return sentence(
		"None of the vulnerabilities that Wazuh lists in Windows names ",
		{ said: software.name ?? "?" },
		"."
	)
}

/** How far to trust what shows for the parts of Windows on a port. Null when none has a vulnerability that shows. */
export function windowsSegments(software: PortSoftware[]): Segment[] | null {
	const parts = software.filter(one => one.name && !one.packages && totalOf(one.vulnerabilities))
	if (!parts.length) return null
	return sentence(
		"Wazuh finds vulnerabilities in Windows as a whole. Shown are those whose description names "
	).concat(
		listOf([...new Set(parts.map(one => one.name ?? ""))], "or"),
		sentence(", so one can be missing, or be about something else.")
	)
}
