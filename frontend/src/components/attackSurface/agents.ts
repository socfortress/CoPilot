/**
 * Which agent answers on an open port (#1468): the words for it, and what a person's choice sends. Pure.
 *
 * A match either counts (`matched`) or waits for a person (`suggested`). CoPilot says why in a sentence. The names,
 * processes and usernames in it are what a host or a person wrote: untrusted segments.
 */
import type { Segment } from "./attackSurface"
import type {
	AgentDecision,
	AgentFilter,
	AgentMatch,
	AgentSaid,
	AgentsUpdate,
	AttackSurfaceAssetDetail,
	AttackSurfaceService,
	ExposedAgent,
	Transport
} from "@/types/attack-surface"
import { portText } from "./attackSurface"

/** One port, or every port of an asset (null). */
export type AgentScope = { transport: Transport; port: number } | null

/** Saves all that is said of a scope. Whether it was saved. */
export type SayAgents = (scope: AgentScope, agents: AgentSaid[]) => Promise<boolean>

type Named = Pick<ExposedAgent, "agent_id" | "hostname">

export const AGENT_FILTER_OPTIONS: { label: string; value: AgentFilter | "any" }[] = [
	{ label: "Any agent or none", value: "any" },
	{ label: "Agent known", value: "matched" },
	{ label: "Agent suggested", value: "suggested" },
	{ label: "No agent known", value: "none" }
]

/** As many as one save can name. */
export const MAX_AGENTS = 20

export function sameAgent(a: Named, b: Named): boolean {
	return a.agent_id === b.agent_id && a.hostname === b.hostname
}

/** For a list's key: one customer's agents can share an id, or a host name. */
export function agentKey(agent: Named): string {
	return `${agent.agent_id} ${agent.hostname}`
}

/** What a row has room for: the agents that count, or else those suggested. */
export function shownAgents(
	matches: AgentMatch[],
	room = 2
): { agents: ExposedAgent[]; more: number; suggested: boolean } {
	const counting = matches.filter(match => match.state === "matched")
	const listed = (counting.length ? counting : matches).map(match => match.agent)
	return { agents: listed.slice(0, room), more: Math.max(0, listed.length - room), suggested: !counting.length }
}

// --- why ------------------------------------------------------------------------------------------------

const NAME_SOURCES: Record<string, string> = {
	ntlm: "in its Windows sign-in answer",
	smb: "in its file sharing answer",
	ldap: "in its directory answer",
	rdp_certificate: "in its Remote Desktop certificate"
}

const CLIENTS: Record<string, string> = { velociraptor: "Velociraptor", wazuh: "Wazuh" }

/** The parts of a sentence: CoPilot's words as they are, and `untrusted` text in an object. */
function sentence(...parts: (string | { said: string })[]): Segment[] {
	return parts.map(part => (typeof part === "string" ? { text: part } : { text: part.said, untrusted: true }))
}

/** "web-01, web-02 and web-03", each an endpoint's own text. */
export function nameSegments(agents: Named[]): Segment[] {
	return agents.flatMap((agent, index) => {
		const name = { said: agent.hostname }
		const left = agents.length - 1 - index
		return left ? sentence(name, left > 1 ? ", " : " and ") : sentence(name)
	})
}

/** " (nginx)", when Wazuh knows the process. */
function program(process: string | undefined): Segment[] {
	return process ? sentence(" (", { said: process }, ")") : []
}

function why(match: AgentMatch, date: (value: string) => string): Segment[] {
	const { evidence } = match
	const address = evidence.address ?? "the address"
	switch (match.method) {
		case "manual":
			return [
				...(evidence.by ? sentence({ said: evidence.by }, " said so") : sentence("Set by hand")),
				...sentence(
					evidence.every_port ? ", for every port" : "",
					evidence.at ? ` (${date(evidence.at)}).` : "."
				)
			]
		case "host_name": {
			const given = NAME_SOURCES[evidence.source ?? ""]
			const parts = sentence(
				"The port gives the computer's name",
				given ? ` ${given}: ` : ": ",
				{ said: evidence.name ?? "?" },
				"."
			)
			if (evidence.inventory_name) {
				parts.push(...sentence(" Wazuh's inventory calls this agent ", { said: evidence.inventory_name }, "."))
			}
			if (evidence.address) parts.push(...sentence(` It has ${evidence.address} on a network card too.`))
			return parts
		}
		case "address":
			return evidence.listening
				? [
						...sentence(`It has ${address} on a network card, and it listens on the port`),
						...program(evidence.process),
						...sentence(".")
					]
				: sentence(`It has ${address} on a network card.`)
		case "connects_from":
			return [
				...sentence(
					`It reaches ${CLIENTS[evidence.seen_by ?? ""] ?? "the SOC's tools"} from ${address}, and it is the only one there that listens on the port`
				),
				...program(evidence.process),
				...sentence(".")
			]
		case "same_address":
			return [
				...sentence(
					`It answers on ${evidence.port ?? "?"}/${evidence.transport ?? "tcp"} of the same address, and it listens on this port too`
				),
				...program(evidence.process),
				...sentence(".")
			]
		case "banner":
			return sentence("The port's greeting names this agent: ", { said: evidence.name ?? "?" }, ".")
		default:
			return sentence(String(match.method))
	}
}

/** Why CoPilot takes an agent for the one behind a port. `date` writes a moment as the reader's settings have it. */
export function reasonSegments(match: AgentMatch, date: (value: string) => string): Segment[] {
	const via = match.evidence.via ? sentence(` Found at ${match.evidence.via}, where the name leads.`) : []
	return [...why(match, date), ...via].filter(part => part.text)
}

/** What speaks against it, or null. */
export function doubtSegments(match: AgentMatch): Segment[] | null {
	const { evidence, method } = match
	if (method === "manual") return null
	if (evidence.other_name) {
		return sentence(
			"The port gave another computer's name, ",
			{ said: evidence.other_name },
			", so this one may only pass the port on."
		)
	}
	if (evidence.cut) {
		return sentence(
			"Only the first 15 characters of the two names are the same. Windows cuts a name off there, so it could be another computer."
		)
	}
	if (evidence.listening === false) {
		return sentence(
			"Wazuh doesn't list it as listening on the port, so it may only pass the port on to another computer."
		)
	}
	return null
}

/** How long ago something can have been seen and still be taken for news. */
const RECENT_MS = 2 * 24 * 3600 * 1000

/** Whether nothing has shown lately that a match still holds. What a person said doesn't age. */
export function isOld(match: AgentMatch, now = Date.now()): boolean {
	return match.method !== "manual" && now - Date.parse(match.confirmed_at) > RECENT_MS
}

/** Whether Wazuh hasn't heard from an agent for so long. */
export function isSilent(agent: Pick<ExposedAgent, "last_seen">, now = Date.now()): boolean {
	return now - Date.parse(agent.last_seen) > RECENT_MS
}

/** Said above a port's agents when nothing counts yet. */
export function agentsNote(matches: AgentMatch[]): string {
	if (!matches.length || matches.some(match => match.state === "matched")) return ""
	return matches.length === 1
		? "CoPilot isn't sure of this one. It counts once someone confirms it."
		: "CoPilot can't tell which of these it is. None counts until someone confirms it."
}

// --- what people said -------------------------------------------------------------------------------------

export function scopeOf(service: Pick<AttackSurfaceService, "transport" | "port">): AgentScope {
	return { transport: service.transport, port: service.port }
}

function isOf(decision: AgentDecision, scope: AgentScope): boolean {
	return decision.port === (scope?.port ?? null) && decision.transport === (scope?.transport ?? null)
}

/** Where a decision was made: the port it names, or every port. */
export function decidedFor(decision: AgentDecision): AgentScope {
	return decision.port === null || decision.transport === null
		? null
		: { transport: decision.transport, port: decision.port }
}

/** What was said that a port goes by: of the port itself, and of every port. */
export function decisionsFor(decisions: AgentDecision[], scope: AgentScope): AgentDecision[] {
	return decisions.filter(decision => isOf(decision, scope) || isOf(decision, null))
}

/** The agents a person named for exactly this scope. */
export function namedFor(decisions: AgentDecision[], scope: AgentScope): ExposedAgent[] {
	return decisions.filter(decision => decision.is_match && isOf(decision, scope)).map(decision => decision.agent)
}

function said(agent: Named, isMatch: boolean): AgentSaid {
	return { agent_id: agent.agent_id, hostname: agent.hostname, is_match: isMatch }
}

/** All that is said of a scope once what was said of an agent there is taken back. */
export function withoutSaid(decisions: AgentDecision[], scope: AgentScope, agent: Named): AgentSaid[] {
	return decisions
		.filter(decision => isOf(decision, scope) && !sameAgent(decision.agent, agent))
		.map(decision => said(decision.agent, decision.is_match))
}

/** ...and once an agent is said to answer there, or not to. */
export function withSaid(decisions: AgentDecision[], scope: AgentScope, agent: Named, isMatch: boolean): AgentSaid[] {
	return [...withoutSaid(decisions, scope, agent), said(agent, isMatch)]
}

/** ...and once these agents, and no others, are said to answer there. Those ruled out stay so. */
export function withChosen(decisions: AgentDecision[], scope: AgentScope, chosen: Named[]): AgentSaid[] {
	const ruledOut = decisions.filter(
		decision =>
			!decision.is_match && isOf(decision, scope) && !chosen.some(agent => sameAgent(agent, decision.agent))
	)
	return [...chosen.map(agent => said(agent, true)), ...ruledOut.map(decision => said(decision.agent, false))]
}

/**
 * The agents that stop answering in a scope once these do: those named there before. On a port that nobody is named for
 * alone, it is those named for every port, since what is said of a port itself outweighs that.
 */
function replacedBy(
	decisions: AgentDecision[],
	scope: AgentScope,
	chosen: Named[]
): { agents: ExposedAgent[]; everyPort: boolean } {
	if (!chosen.length) return { agents: [], everyPort: false }
	const without = (agents: ExposedAgent[], others: Named[]) =>
		agents.filter(agent => !others.some(other => sameAgent(other, agent)))
	const own = namedFor(decisions, scope)
	if (!scope || own.length) return { agents: without(own, chosen), everyPort: false }
	const ruledOut = decisions.filter(decision => !decision.is_match && isOf(decision, scope))
	return {
		agents: without(namedFor(decisions, null), [...chosen, ...ruledOut.map(decision => decision.agent)]),
		everyPort: true
	}
}

/** Who makes way for a choice, in a sentence that begins with what makes it. Null when nobody has to. */
export function replacedSegments(
	what: string,
	decisions: AgentDecision[],
	scope: AgentScope,
	chosen: Named[]
): Segment[] | null {
	const { agents, everyPort } = replacedBy(decisions, scope, chosen)
	if (!agents.length) return null
	const set = `, which ${agents.length === 1 ? "is" : "are"} set for every port.`
	return [{ text: `${what} replaces ` }, ...nameSegments(agents), { text: everyPort ? set : "." }]
}

/** The ports that naming these agents for every port leaves as they are: something else was said of them alone. */
function untouchedPorts(decisions: AgentDecision[], chosen: Named[]): NonNullable<AgentScope>[] {
	const isChosen = (agent: Named) => chosen.some(one => sameAgent(one, agent))
	const ports = new Map<string, NonNullable<AgentScope>>()
	for (const decision of decisions) {
		const port = decidedFor(decision)
		if (port) ports.set(portText(port), port)
	}
	return [...ports.values()]
		.filter(port => {
			const own = namedFor(decisions, port)
			if (own.length) return own.length !== chosen.length || !own.every(isChosen)
			return decisions.some(decision => isOf(decision, port) && isChosen(decision.agent))
		})
		.sort((a, b) => a.port - b.port || a.transport.localeCompare(b.transport))
}

/** "22/tcp and 443/tcp keep what was said of them alone." Null when it reaches every port. */
export function untouchedText(decisions: AgentDecision[], chosen: Named[], room = 4): string | null {
	const ports = untouchedPorts(decisions, chosen).map(portText)
	if (!ports.length) return null
	if (ports.length === 1) return `${ports[0]} keeps what was said of it alone.`
	const listed = ports.length > room ? [...ports.slice(0, room - 1), `${ports.length - room + 1} more`] : ports
	return `${listed.slice(0, -1).join(", ")} and ${listed.at(-1)} keep what was said of them alone.`
}

/** The request that saves it, against the asset as it was read. */
export function agentsUpdate(
	asset: Pick<AttackSurfaceAssetDetail, "version">,
	scope: AgentScope,
	agents: AgentSaid[]
): AgentsUpdate {
	return { expected_version: asset.version, transport: scope?.transport ?? null, port: scope?.port ?? null, agents }
}

/** What a person can say of an agent listed for a port, each with what it saves. */
export interface AgentAction {
	key: "confirm" | "not" | "undo"
	label: string
	scope: AgentScope
	agents: AgentSaid[]
}

export function actionsFor(match: AgentMatch, decisions: AgentDecision[], scope: AgentScope): AgentAction[] {
	const { agent } = match
	const confirm: AgentAction = {
		key: "confirm",
		label: "Confirm",
		scope,
		agents: withSaid(decisions, scope, agent, true)
	}
	const not: AgentAction = {
		key: "not",
		label: "Not this agent",
		scope,
		agents: withSaid(decisions, scope, agent, false)
	}
	if (match.state === "suggested") return [confirm, not]
	// What was said at the address a name leads to is taken back there.
	if (match.method !== "manual" || match.evidence.via) return [not]
	const of = match.evidence.every_port ? null : scope
	const undo: AgentAction = {
		key: "undo",
		label: of ? "Take back" : "Take back for every port",
		scope: of,
		agents: withoutSaid(decisions, of, agent)
	}
	return of ? [undo] : [{ ...not, label: "Not on this port" }, undo]
}

/** "web-01 answers on 443/tcp". */
export function decisionSegments(decision: AgentDecision): Segment[] {
	const port = decidedFor(decision)
	const where = port ? portText(port) : "every port"
	return sentence(
		{ said: decision.agent.hostname },
		decision.is_match ? ` answers on ${where}` : ` doesn't answer on ${where}`
	)
}
