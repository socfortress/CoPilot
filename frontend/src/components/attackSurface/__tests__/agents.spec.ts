/**
 * The agents behind an open port (#1468): why CoPilot takes one for it and what speaks against it, in words that keep
 * a host's own text apart, and what each of a person's choices sends.
 */
import type { AgentAction } from "../agents"
import type { Segment } from "../attackSurface"
import type { AgentMatch } from "@/types/attack-surface"
import { describe, expect, it } from "vitest"
import {
	actionsFor,
	agentsNote,
	agentsUpdate,
	decidedFor,
	decisionSegments,
	decisionsFor,
	doubtSegments,
	isOld,
	isSilent,
	namedFor,
	nameSegments,
	reasonSegments,
	replacedSegments,
	shownAgents,
	untouchedText,
	withChosen
} from "../agents"
import { agentDecision, agentMatch, exposedAgent } from "./fixtures"

const HTTPS = { transport: "tcp", port: 443 } as const
const WEB_01 = exposedAgent()
const WEB_02 = exposedAgent({ agent_id: "015", hostname: "web-02" })
const WEB_03 = exposedAgent({ agent_id: "016", hostname: "web-03" })

/** A sentence with what a host or a person wrote in «». */
function marked(segments: Segment[] | null): string | null {
	return segments && segments.map(part => (part.untrusted ? `«${part.text}»` : part.text)).join("")
}

function reason(over: Partial<AgentMatch>): string | null {
	return marked(reasonSegments(agentMatch(over), value => `on ${value.slice(0, 10)}`))
}

function sent(action: AgentAction): string {
	const said = action.agents.map(agent => `${agent.is_match ? "" : "not "}${agent.hostname}`).join(", ")
	return `${action.label} -> ${action.scope ? action.scope.port : "every port"}: ${said || "nothing"}`
}

describe("the words for a match", () => {
	it("says what each kind of match goes by", () => {
		expect(reason({})).toBe("It has 192.0.2.10 on a network card, and it listens on the port («nginx»).")
		expect(reason({ evidence: { address: "192.0.2.10", listening: true } })).toBe(
			"It has 192.0.2.10 on a network card, and it listens on the port."
		)
		expect(reason({ evidence: { address: "192.0.2.10", listening: false } })).toBe(
			"It has 192.0.2.10 on a network card."
		)
		expect(reason({ method: "manual", evidence: { by: "ana", at: "2026-12-20T20:00:00Z" } })).toBe(
			"«ana» said so (on 2026-12-20)."
		)
		expect(
			reason({ method: "manual", evidence: { by: "ana", at: "2026-12-20T20:00:00Z", every_port: true } })
		).toBe("«ana» said so, for every port (on 2026-12-20).")
		expect(reason({ method: "manual", evidence: {} })).toBe("Set by hand.")
		expect(reason({ method: "host_name", evidence: { name: "WEB01", source: "ntlm" } })).toBe(
			"The port gives the computer's name in its Windows sign-in answer: «WEB01»."
		)
		expect(
			reason({
				method: "host_name",
				evidence: {
					name: "WEB01",
					source: "rdp_certificate",
					inventory_name: "web01.corp.example",
					address: "192.0.2.10"
				}
			})
		).toBe(
			"The port gives the computer's name in its Remote Desktop certificate: «WEB01». Wazuh's inventory calls this agent «web01.corp.example». It has 192.0.2.10 on a network card too."
		)
		expect(
			reason({
				method: "connects_from",
				evidence: { address: "192.0.2.10", seen_by: "velociraptor", listening: true, process: "sshd" }
			})
		).toBe(
			"It reaches Velociraptor from 192.0.2.10, and it is the only one there that listens on the port («sshd»)."
		)
		expect(
			reason({
				method: "same_address",
				evidence: { address: "192.0.2.10", listening: true, transport: "udp", port: 53 }
			})
		).toBe("It answers on 53/udp of the same address, and it listens on this port too.")
		expect(reason({ method: "banner", evidence: { name: "web-01.example.com" } })).toBe(
			"The port's greeting names this agent: «web-01.example.com»."
		)
	})

	it("says at which address a website's agent was found, and shows a later CoPilot's reason as it came", () => {
		expect(reason({ evidence: { address: "192.0.2.10", listening: true, via: "192.0.2.10" } })).toBe(
			"It has 192.0.2.10 on a network card, and it listens on the port. Found at 192.0.2.10, where the name leads."
		)
		expect(reason({ method: "from_later" as AgentMatch["method"], evidence: {} })).toBe("from_later")
	})

	it("says what speaks against one, but never against a person's word", () => {
		const doubt = (over: Partial<AgentMatch>) => marked(doubtSegments(agentMatch(over)))
		expect(doubt({})).toBeNull()
		expect(doubt({ evidence: { address: "192.0.2.10" } })).toBeNull()
		expect(doubt({ evidence: { address: "192.0.2.10", listening: false } })).toBe(
			"Wazuh doesn't list it as listening on the port, so it may only pass the port on to another computer."
		)
		expect(doubt({ evidence: { address: "192.0.2.10", listening: false, other_name: "TS01" } })).toBe(
			"The port gave another computer's name, «TS01», so this one may only pass the port on."
		)
		expect(doubt({ method: "host_name", evidence: { name: "ACME-FILESERVER", source: "ntlm", cut: true } })).toBe(
			"Only the first 15 characters of the two names are the same. Windows cuts a name off there, so it could be another computer."
		)
		expect(doubt({ method: "manual", evidence: { by: "ana", listening: false } })).toBeNull()
	})

	it("tells what nothing has shown lately", () => {
		const now = Date.parse("2026-12-23T00:00:00Z")
		expect(isOld(agentMatch({ confirmed_at: "2026-12-22T00:00:00Z" }), now)).toBe(false)
		expect(isOld(agentMatch({ confirmed_at: "2026-12-20T00:00:00Z" }), now)).toBe(true)
		expect(isOld(agentMatch({ method: "manual", confirmed_at: "2026-01-01T00:00:00Z" }), now)).toBe(false)
		expect(isSilent(exposedAgent({ last_seen: "2026-12-22T00:00:00Z" }), now)).toBe(false)
		expect(isSilent(exposedAgent({ last_seen: "2026-12-20T00:00:00Z" }), now)).toBe(true)
	})

	it("gives a row the agents that count, or else those suggested, as many as it has room for", () => {
		const suggested = agentMatch({ agent: WEB_02, state: "suggested" })
		expect(shownAgents([agentMatch(), suggested])).toEqual({ agents: [WEB_01], more: 0, suggested: false })
		const three = [WEB_01, WEB_02, WEB_03].map(agent => agentMatch({ agent, state: "suggested" }))
		expect(shownAgents(three)).toEqual({ agents: [WEB_01, WEB_02], more: 1, suggested: true })
	})

	it("explains suggestions only while nothing counts", () => {
		const one = agentMatch({ state: "suggested" })
		expect(agentsNote([])).toBe("")
		expect(agentsNote([agentMatch(), one])).toBe("")
		expect(agentsNote([one])).toContain("isn't sure")
		expect(agentsNote([one, agentMatch({ agent: WEB_02, state: "suggested" })])).toContain("can't tell which")
	})
})

describe("what a person says", () => {
	const ofPort = agentDecision({ agent: WEB_02, is_match: false })
	const ofEvery = agentDecision({ agent: WEB_03, transport: null, port: null })
	const ofOther = agentDecision({ agent: WEB_03, port: 22 })
	const decisions = [ofPort, ofEvery, ofOther]

	it("offers what makes sense for each match, and sends all that is said of the scope", () => {
		const suggested = agentMatch({ state: "suggested" })
		expect(actionsFor(suggested, decisions, HTTPS).map(sent)).toEqual([
			"Confirm -> 443: not web-02, web-01",
			"Not this agent -> 443: not web-02, not web-01"
		])
		expect(actionsFor(agentMatch(), decisions, HTTPS).map(sent)).toEqual([
			"Not this agent -> 443: not web-02, not web-01"
		])

		const byHand = [agentDecision(), ...decisions]
		const manual = agentMatch({ method: "manual", evidence: { by: "ana" } })
		expect(actionsFor(manual, byHand, HTTPS).map(sent)).toEqual(["Take back -> 443: not web-02"])

		const everywhere = agentMatch({ agent: WEB_03, method: "manual", evidence: { by: "ana", every_port: true } })
		expect(actionsFor(everywhere, decisions, HTTPS).map(sent)).toEqual([
			"Not on this port -> 443: not web-02, not web-03",
			"Take back for every port -> every port: nothing"
		])
	})

	it("offers to take back only what was said of the asset itself, not what a name has from its address", () => {
		const via = agentMatch({ method: "manual", evidence: { by: "ana", via: "192.0.2.10" } })
		expect(actionsFor(via, [], HTTPS).map(sent)).toEqual(["Not this agent -> 443: not web-01"])
		const everywhere = agentMatch({
			method: "manual",
			evidence: { by: "ana", every_port: true, via: "192.0.2.10" }
		})
		expect(actionsFor(everywhere, [], HTTPS).map(sent)).toEqual(["Not this agent -> 443: not web-01"])
	})

	it("says who makes way for a choice", () => {
		const goes = (all: typeof decisions, scope: typeof HTTPS | null, ...chosen: (typeof WEB_01)[]) =>
			marked(replacedSegments("Your choice", all, scope, chosen))
		// Those named there before, and on a port nobody is named for alone, those named for every port.
		expect(goes([agentDecision(), ofEvery], HTTPS, WEB_02)).toBe("Your choice replaces «web-01».")
		expect(goes(decisions, HTTPS, WEB_01)).toBe("Your choice replaces «web-03», which is set for every port.")
		expect(goes(decisions, null, WEB_01)).toBe("Your choice replaces «web-03».")
		const both = [ofEvery, agentDecision({ transport: null, port: null })]
		expect(goes(both, HTTPS, WEB_02)).toBe(
			"Your choice replaces «web-03» and «web-01», which are set for every port."
		)
		// Nobody, when they are chosen too, were ruled out there already, or nobody is chosen.
		expect(goes(decisions, HTTPS, WEB_01, WEB_03)).toBeNull()
		expect(goes([ofEvery, agentDecision({ agent: WEB_03, is_match: false })], HTTPS, WEB_01)).toBeNull()
		expect(goes(decisions, HTTPS)).toBeNull()
		expect(marked(nameSegments([WEB_01, WEB_02, WEB_03]))).toBe("«web-01», «web-02» and «web-03»")
	})

	it("says which ports a choice for every port doesn't reach", () => {
		expect(untouchedText(decisions, [WEB_01])).toBe("22/tcp keeps what was said of it alone.")
		// 443 has web-02 ruled out, and 22 has web-03 already.
		expect(untouchedText(decisions, [WEB_02])).toBe("22/tcp and 443/tcp keep what was said of them alone.")
		expect(untouchedText(decisions, [WEB_03])).toBeNull()
		expect(untouchedText([], [WEB_01])).toBeNull()
		const many = [25, 3389, 80, 8443, 22].map(port => agentDecision({ agent: WEB_03, port }))
		expect(untouchedText(many, [WEB_01])).toBe(
			"22/tcp, 25/tcp, 80/tcp and 2 more keep what was said of them alone."
		)
	})

	it("replaces who is named and keeps who is ruled out, unless that one is chosen now", () => {
		const all = [agentDecision(), ...decisions]
		expect(namedFor(all, HTTPS)).toEqual([WEB_01])
		expect(namedFor(all, null)).toEqual([WEB_03])
		const chosen = (...agents: (typeof WEB_01)[]) =>
			withChosen(all, HTTPS, agents).map(one => `${one.is_match ? "" : "not "}${one.hostname}`)
		expect(chosen(WEB_03)).toEqual(["web-03", "not web-02"])
		expect(chosen(WEB_02)).toEqual(["web-02"])
		expect(chosen()).toEqual(["not web-02"])
	})

	it("keeps two agents apart that share an id or a host name", () => {
		const twin = exposedAgent({ agent_id: "099" })
		const [confirm] = actionsFor(agentMatch({ agent: twin, state: "suggested" }), [agentDecision()], HTTPS)
		expect(confirm.agents).toEqual([
			{ agent_id: "014", hostname: "web-01", is_match: true },
			{ agent_id: "099", hostname: "web-01", is_match: true }
		])
	})

	it("sends the version it read, and both halves of a port or neither", () => {
		const said = [{ agent_id: "014", hostname: "web-01", is_match: true }]
		expect(agentsUpdate({ version: 7 }, HTTPS, said)).toEqual({
			expected_version: 7,
			transport: "tcp",
			port: 443,
			agents: said
		})
		expect(agentsUpdate({ version: 7 }, null, [])).toEqual({
			expected_version: 7,
			transport: null,
			port: null,
			agents: []
		})
	})

	it("lists what a port goes by: its own, and what is said of every port", () => {
		expect(decisionsFor(decisions, HTTPS)).toEqual([ofPort, ofEvery])
		expect(decisions.map(decidedFor)).toEqual([HTTPS, null, { transport: "tcp", port: 22 }])
		expect(decisions.map(decision => marked(decisionSegments(decision)))).toEqual([
			"«web-02» doesn't answer on 443/tcp",
			"«web-03» answers on every port",
			"«web-03» answers on 22/tcp"
		])
	})
})
