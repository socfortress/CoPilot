/**
 * What to fix first (#1468): the words for a row of that list, and why it is as urgent as it is. Pure.
 *
 * CoPilot ranks the rows (`backend/app/attack_surface/utils/fixes.py`). What a server, a product or a person is called is
 * a host's or a person's text: untrusted segments.
 */
import type { Segment } from "./attackSurface"
import type {
	AttackSurfaceFix,
	FixKind,
	FixListResponse,
	FixPlace,
	FixPriority,
	FixSoftware,
	TriageStatus
} from "@/types/attack-surface"
import { criticalityLabel } from "@/components/agents/assetContext/criticality"
import { sameAgent } from "./agents"
import { sentence, SEVERITY_LABELS, totalOf, TRIAGE_STATUSES } from "./attackSurface"
import { calledSegments, epssText, NO_KEV } from "./software"

export const FIX_PRIORITIES: FixPriority[] = ["P1", "P2", "P3", "P4", "P5"]

export const FIX_KIND_OPTIONS: { label: string; value: FixKind | "all" }[] = [
	{ label: "Exposures and software", value: "all" },
	{ label: "Exposures", value: "exposure" },
	{ label: "Vulnerable software", value: "software" }
]

export function fixKey(fix: Pick<AttackSurfaceFix, "kind" | "id">): string {
	return `${fix.kind}-${fix.id}`
}

/** The id in the page of the button that opens a port of a row. */
export function placeId(fix: Pick<AttackSurfaceFix, "kind" | "id">, serviceId: number): string {
	return `attack-surface-fix-${fixKey(fix)}-on-${serviceId}`
}

/** "The certificate has expired", "NGINX 1.24.0 is vulnerable", or "HTTP.sys and IIS (Windows 10.0.20348.2762) are vulnerable". */
export function titleSegments({ software, title, rule }: AttackSurfaceFix): Segment[] {
	if (!software) return sentence(title ?? rule ?? "?")
	const are = software.names.length > 1 ? "are" : "is"
	return [...calledSegments(software.names, software), ...sentence(` ${are} vulnerable`)]
}

// --- why it is that urgent ----------------------------------------------------------------------------------

function startReason({ start, basis, severity, epss, software }: AttackSurfaceFix): Segment[] {
	const at = `Starts at ${start}: `
	const rated = SEVERITY_LABELS[severity] ?? severity
	if (!software) return sentence(`${at}the exposure is rated ${rated}.`)
	const its = `${software.names.length > 1 ? "their" : "its"} vulnerabilities`
	if (basis === "kev") {
		const known = software.kev > 1 ? `${software.kev} of ${its}, which are` : `one of ${its}, which is`
		return sentence(`${at}attackers are known to exploit ${known} on CISA's list.`)
	}
	if (basis === "epss") {
		// Of all CVEs, 4 % have a score that starts at P1, and a third one that starts at P2 or higher.
		const how = start === "P1" ? "among the likeliest" : "likelier than most"
		return sentence(`${at}one of ${its} is ${how} to be exploited in the next 30 days (EPSS ${epssText(epss)}).`)
	}
	const worst = severity === "unrated" ? `Wazuh hasn't rated ${its} yet` : `the worst of ${its} is rated ${rated}`
	// From 1 % on it would start by its score.
	const most = epss === null ? "" : ` of 1% or more (${epssText(epss)} at most)`
	return sentence(`${at}${worst}, and none has an EPSS score${most}.`)
}

/** What has the level that counts: an address or a name, or else the server that a row names first. */
function whose({ criticality_of, agents: [first] }: AttackSurfaceFix) {
	return { said: criticality_of ?? first?.agent.hostname ?? "?" }
}

/** Whether that is a server with another level everywhere else, which it only has for facing the internet. */
function countsOtherwise({ criticality_of, facing, agents: [first] }: AttackSurfaceFix): boolean {
	return !criticality_of && !!facing && sameAgent(facing, first.agent)
}

/** What the criticality of what it is on did. Null while that is Not set. */
function criticalityReason(fix: AttackSurfaceFix): Segment[] | null {
	const { change, criticality, start } = fix
	if (!criticality) return null
	const level = `${countsOtherwise(fix) ? "counts as" : "is"} ${criticality}`
	if (change === "raised") return sentence("Raised one step: ", whose(fix), ` ${level}.`)
	if (change === "lowered") {
		return sentence("Lowered one step: ", whose(fix), ` ${level}, and nothing else here is more critical.`)
	}
	if (criticality === "Critical") return sentence(whose(fix), ` ${level}, and nothing comes before ${start}.`)
	if (criticality === "Low") return sentence(whose(fix), ` ${level}, and nothing comes after ${start}.`)
	return sentence(whose(fix), ` ${level}, which moves nothing: only Critical and Low do.`)
}

/** Why the level that a server has everywhere else isn't the one that counts here. */
function facingReason({ facing }: AttackSurfaceFix): Segment[] | null {
	if (!facing) return null
	return sentence(
		{ said: facing.hostname },
		` is ${criticalityLabel(facing.criticality)} only because it faces the internet. Everything here does, so that doesn't count.`
	)
}

/** What would move it, while nobody has said how critical the server is, or which one it is. */
function missingReason(fix: AttackSurfaceFix): Segment[] | null {
	if (fix.criticality || fix.start === "P1") return null
	const [first] = fix.agents
	if (first?.state === "matched") {
		if (countsOtherwise(fix)) return null
		return sentence("Nobody has said how critical ", whose(fix), " is. A Critical server is raised a step.")
	}
	const which = first ? "Nobody has confirmed" : "CoPilot doesn't know"
	return sentence(`${which} which server this is. A Critical one is raised a step.`)
}

/** Why a row is where it is, a sentence for each reason. */
export function reasons(fix: AttackSurfaceFix): Segment[][] {
	return [startReason(fix), criticalityReason(fix), facingReason(fix), missingReason(fix)].filter(
		reason => reason !== null
	)
}

// --- where it is, and who is on it --------------------------------------------------------------------------

/** The ports of a row, those together on which the scans saw the same. */
export function byEvidence(places: FixPlace[]): { evidence: FixPlace["evidence"]; places: FixPlace[] }[] {
	const found = new Map<string, { evidence: FixPlace["evidence"]; places: FixPlace[] }>()
	for (const place of places) {
		const key = JSON.stringify(place.evidence)
		const same = found.get(key)
		if (same) same.places.push(place)
		else found.set(key, { evidence: place.evidence, places: [place] })
	}
	return [...found.values()]
}

/** What people made of the addresses and names it is on. `on`: of how many of its ports, unless it is all of them. */
export function triageTags({
	triage,
	places_total: total
}: Pick<AttackSurfaceFix, "triage" | "places_total">): { status: TriageStatus; on: string }[] {
	return TRIAGE_STATUSES.flatMap(status => {
		const count = triage[status] ?? 0
		if (!count || status === "untriaged") return []
		return [{ status, on: count < total ? `${count.toLocaleString()} of ${total.toLocaleString()}` : "" }]
	})
}

/** Who the addresses and names are assigned to. */
export function assignees(places: FixPlace[]): string[] {
	return [...new Set(places.map(place => place.triage_assignee).filter(name => name !== null))]
}

/** Why these of its vulnerabilities show. */
export const LISTED_LABELS: Record<FixSoftware["listed_by"], string> = {
	kev: "Known to be exploited",
	epss: "Likeliest to be exploited",
	severity: "The worst vulnerabilities",
	search: "What you searched for"
}

/** How many of its vulnerabilities the few that show leave out. "" when they are all there is. */
export function restText({ names, vulnerabilities, listed }: FixSoftware): string {
	const total = totalOf(vulnerabilities)
	if (total <= listed.length) return ""
	// A port has those of its own part of Windows only.
	const which = names.length > 1 ? "those of the part that answers there" : "the rest"
	return `${listed.length} of ${total.toLocaleString()}. Open a port to see ${which}.`
}

// --- what the list says of itself ---------------------------------------------------------------------------

type Ports = Pick<FixListResponse, "open_ports" | "unknown_ports" | "unscanned_ports">

/** What the list doesn't know, a sentence for each. */
export function notes({
	has_epss,
	has_kev,
	...ports
}: Ports & Pick<FixListResponse, "has_epss" | "has_kev">): string[] {
	const scored = has_epss
		? ""
		: "CoPilot has no EPSS scores for the vulnerable software here, so it is ranked by its severity alone, unless attackers are known to exploit it."
	return [unknownText(ports), unscannedText(ports), has_kev ? "" : NO_KEV, scored].filter(Boolean)
}

/** Why there is nothing in the list, when no filter is why. */
export function nothingText({ open_ports, unscanned_ports }: Ports): string {
	if (open_ports) return "Nothing to fix that CoPilot knows of"
	return unscanned_ports ? "No open port has been scanned for weeks" : "CoPilot knows of no open ports yet"
}

/** That a port without anything to fix can be one that CoPilot can't tell about. "" when it can for all of them. */
function unknownText({ open_ports: open, unknown_ports: unknown }: Ports): string {
	if (!unknown) return ""
	const ports =
		open === 1
			? "the open port"
			: unknown === open
				? `any of the ${open.toLocaleString()} open ports`
				: `${unknown.toLocaleString()} of the ${open.toLocaleString()} open ports`
	return `CoPilot can't tell whether the software behind ${ports} is vulnerable: no agent is confirmed there, it isn't known what answers, or Wazuh lists nothing at all for its agent.`
}

/** That the list leaves out what nobody scans any more, as once scanning is switched off. */
function unscannedText({ open_ports: open, unscanned_ports: unscanned }: Ports): string {
	if (!unscanned) return ""
	const ports = `${unscanned.toLocaleString()} ${open ? "more " : ""}open ${unscanned === 1 ? "port" : "ports"}`
	return `No scan has looked at ${ports} for weeks, so what is there isn't in this list.`
}
