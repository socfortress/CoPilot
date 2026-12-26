/**
 * The words for what to fix first (#1468): what a row says, each reason for its priority, and what the list says it doesn't
 * know. What a host or a person wrote stays apart from CoPilot's words.
 */
import type { Segment } from "../attackSurface"
import type { FixSoftware } from "@/types/attack-surface"
import { describe, expect, it } from "vitest"
import { assignees, byEvidence, notes, nothingText, reasons, restText, titleSegments, triageTags } from "../fixes"
import { exposedAgent, fix, fixList, fixPlace, fixSoftware, rated, ref, softwareFix, vulnerability } from "./fixtures"

const said = (segments: Segment[]) => segments.map(segment => segment.text).join("")
const untrusted = (segments: Segment[]) => segments.filter(segment => segment.untrusted).map(segment => segment.text)
const why = (...args: Parameters<typeof fix>) => reasons(fix(...args)).map(said)
const whySoftware = (...args: Parameters<typeof softwareFix>) => reasons(softwareFix(...args)).map(said)

const matched = (hostname: string) => ({ agent: exposedAgent({ hostname }), state: "matched" as const })
const suggested = (hostname: string) => ({ agent: exposedAgent({ hostname }), state: "suggested" as const })

describe("what a row says", () => {
	it("says what to fix in a sentence", () => {
		expect(said(titleSegments(fix()))).toBe("Remote Desktop is open to the internet")
		expect(said(titleSegments(softwareFix()))).toBe("NGINX 1.24.0 is vulnerable")
		expect(untrusted(titleSegments(softwareFix()))).toEqual(["NGINX", "1.24.0"])
	})

	it("says that a part of Windows is one, and names several together", () => {
		const windows = (...names: string[]) =>
			titleSegments(softwareFix({ software: fixSoftware({ names, version: "10.0.20348.2762", packages: null }) }))
		expect(said(windows("Remote Desktop"))).toBe("Remote Desktop (Windows 10.0.20348.2762) is vulnerable")
		expect(said(windows("HTTP.sys", "IIS", "SMB"))).toBe(
			"HTTP.sys, IIS and SMB (Windows 10.0.20348.2762) are vulnerable"
		)
		expect(untrusted(windows("HTTP.sys", "IIS"))).toEqual(["HTTP.sys", "IIS", "10.0.20348.2762"])
	})

	it("names a rule that this CoPilot has no words for", () => {
		expect(said(titleSegments(fix({ title: null, rule: "exposed_thing" })))).toBe("exposed_thing")
	})
})

describe("why it is that urgent", () => {
	it("starts an exposure by its severity", () => {
		expect(why({ start: "P1", priority: "P1", severity: "critical" })[0]).toBe(
			"Starts at P1: the exposure is rated Critical."
		)
		expect(why()[0]).toBe("Starts at P2: the exposure is rated High.")
		expect(why({ start: "P5", priority: "P5", severity: "informational" })[0]).toBe(
			"Starts at P5: the exposure is rated Informational."
		)
	})

	it("starts software that attackers are known to exploit at P1, whatever its score, and says how much of it", () => {
		const known = (kev: number, over: Partial<FixSoftware> = {}) =>
			whySoftware({ start: "P1", basis: "kev", epss: 0.0004, software: fixSoftware({ kev, ...over }) })[0]
		expect(known(1)).toBe(
			"Starts at P1: attackers are known to exploit one of its vulnerabilities, which is on CISA's list."
		)
		expect(known(3)).toBe(
			"Starts at P1: attackers are known to exploit 3 of its vulnerabilities, which are on CISA's list."
		)
		expect(known(3, { names: ["HTTP.sys", "IIS"], packages: null })).toContain("3 of their vulnerabilities")
	})

	it("starts other software by how likely it is to be exploited", () => {
		expect(whySoftware({ start: "P1", epss: 0.91 })[0]).toBe(
			"Starts at P1: one of its vulnerabilities is among the likeliest to be exploited in the next 30 days (EPSS 91.0%)."
		)
		expect(whySoftware()[0]).toBe(
			"Starts at P2: one of its vulnerabilities is likelier than most to be exploited in the next 30 days (EPSS 4.2%)."
		)
	})

	it("starts it by the worst severity when nothing has a score that says more", () => {
		const bySeverity = { basis: "severity", start: "P3" } as const
		expect(whySoftware({ ...bySeverity, epss: 0.00999 })[0]).toBe(
			"Starts at P3: the worst of its vulnerabilities is rated High, and none has an EPSS score of 1% or more (0.99% at most)."
		)
		expect(whySoftware({ ...bySeverity, epss: null })[0]).toBe(
			"Starts at P3: the worst of its vulnerabilities is rated High, and none has an EPSS score."
		)
		expect(whySoftware({ basis: "severity", start: "P5", severity: "unrated", epss: null })[0]).toBe(
			"Starts at P5: Wazuh hasn't rated its vulnerabilities yet, and none has an EPSS score."
		)
	})

	it("says whose vulnerabilities they are when several parts of Windows are one row", () => {
		const software = fixSoftware({ names: ["HTTP.sys", "IIS"], packages: null })
		expect(whySoftware({ software })[0]).toContain("one of their vulnerabilities is likelier than most")
		expect(whySoftware({ software, basis: "severity", severity: "unrated", epss: null })[0]).toContain(
			"Wazuh hasn't rated their vulnerabilities yet"
		)
	})

	it("says what moved it, and names whose level that is", () => {
		expect(whySoftware()[1]).toBe("Raised one step: web-01 is Critical.")
		expect(untrusted(reasons(softwareFix())[1])).toEqual(["web-01"])
		const low = { change: "lowered", criticality: "Low", priority: "P3" } as const
		expect(why(low)[1]).toBe("Lowered one step: web-01 is Low, and nothing else here is more critical.")
		// It is Critical everywhere else, and Low for another of its tags.
		expect(why({ ...low, facing: exposedAgent() })[1]).toBe(
			"Lowered one step: web-01 counts as Low, and nothing else here is more critical."
		)
	})

	it("says why a level moved nothing", () => {
		const level = (criticality: string) => ({ criticality, criticality_of: "192.0.2.10" })
		expect(why(level("High"))[1]).toBe("192.0.2.10 is High, which moves nothing: only Critical and Low do.")
		expect(why({ ...level("Critical"), start: "P1", priority: "P1" })[1]).toBe(
			"192.0.2.10 is Critical, and nothing comes before P1."
		)
		expect(why({ ...level("Low"), start: "P5", priority: "P5" })[1]).toBe(
			"192.0.2.10 is Low, and nothing comes after P5."
		)
	})

	it("doesn't count the level that a server has only for facing the internet, and says so", () => {
		const facing = { facing: exposedAgent({ criticality: "Critical" }) }
		const rest = "only because it faces the internet. Everything here does, so that doesn't count."
		expect(why(facing)).toEqual(["Starts at P2: the exposure is rated High.", `web-01 is Critical ${rest}`])
		// An admin can have the rule give another level.
		expect(why({ facing: exposedAgent({ criticality: "High" }) }).at(-1)).toBe(`web-01 is High ${rest}`)
		// Another rule makes it High.
		expect(why({ ...facing, criticality: "High" }).slice(1)).toEqual([
			"web-01 counts as High, which moves nothing: only Critical and Low do.",
			`web-01 is Critical ${rest}`
		])
		// Another server on the same row is, or nobody has assessed it.
		const beside = { ...facing, agents: [matched("db-01"), matched("web-01")] }
		expect(why({ ...beside, criticality: "High" })[1]).toBe(
			"db-01 is High, which moves nothing: only Critical and Low do."
		)
		expect(why(beside).slice(1)).toEqual([
			`web-01 is Critical ${rest}`,
			"Nobody has said how critical db-01 is. A Critical server is raised a step."
		])
	})

	it("isn't mixed up by a name that is called as the server, or by two servers of one name", () => {
		const facing = { facing: exposedAgent({ criticality: "Critical" }) }
		const high = "web-01 is High, which moves nothing: only Critical and Low do."
		expect(why({ ...facing, criticality: "High", criticality_of: "web-01" })[1]).toBe(high)
		const other = { facing: exposedAgent({ agent_id: "015", criticality: "Critical" }) }
		expect(why({ ...other, criticality: "High" })[1]).toBe(high)
	})

	it("says what would move it while that isn't known", () => {
		expect(why()[1]).toBe("Nobody has said how critical web-01 is. A Critical server is raised a step.")
		// web-01 is Low, and nobody knows what answers at the other address.
		const both = { agents: [matched("web-01")], criticality_of: "192.0.2.20" }
		expect(why(both)[1]).toBe("Nobody has said how critical 192.0.2.20 is. A Critical server is raised a step.")
		expect(untrusted(reasons(fix(both))[1])).toEqual(["192.0.2.20"])
		// That of an address counts as long as nobody knows the server.
		const address = { criticality_of: "192.0.2.10" }
		expect(why({ ...address, agents: [suggested("web-01")] })[1]).toBe(
			"Nobody has confirmed which server this is. A Critical one is raised a step."
		)
		expect(why({ ...address, agents: [], agents_total: 0 })[1]).toBe(
			"CoPilot doesn't know which server this is. A Critical one is raised a step."
		)
		// Nothing would.
		expect(why({ start: "P1", priority: "P1", severity: "critical" })).toHaveLength(1)
	})

	it("doesn't go by what people made of the address", () => {
		expect(why({ triage: { expected: 1 } })).toEqual(why())
	})
})

describe("where it is, and who is on it", () => {
	it("puts the ports together on which the scans saw the same", () => {
		const evidence = { port: 443, offers: ["TLS 1.0"] }
		const places = [
			fixPlace({ service_id: 1, evidence }),
			fixPlace({ service_id: 2, evidence: { port: 443, offers: ["TLS 1.0", "TLS 1.1"] } }),
			fixPlace({ service_id: 3, evidence: { ...evidence } })
		]
		expect(byEvidence(places).map(group => group.places.map(place => place.service_id))).toEqual([[1, 3], [2]])
		expect(byEvidence(softwareFix().places)).toEqual([{ evidence: null, places: softwareFix().places }])
	})

	it("says what people made of its addresses and names, and of how many when that isn't all", () => {
		const tags = (triage: Parameters<typeof triageTags>[0]["triage"], places_total: number) =>
			triageTags({ triage, places_total })
		expect(tags({ untriaged: 3 }, 3)).toEqual([])
		expect(tags({ expected: 3 }, 3)).toEqual([{ status: "expected", on: "" }])
		expect(tags({ untriaged: 1196, not_ours: 1, investigating: 3 }, 1200)).toEqual([
			{ status: "investigating", on: "3 of 1,200" },
			{ status: "not_ours", on: "1 of 1,200" }
		])
	})

	it("names each person once", () => {
		const places = ["rita", null, "ana", "rita"].map(triage_assignee => fixPlace({ triage_assignee, asset: ref() }))
		expect(assignees(places)).toEqual(["rita", "ana"])
	})

	it("says how many vulnerabilities don't show", () => {
		expect(restText(fixSoftware())).toBe("1 of 5. Open a port to see the rest.")
		expect(restText(fixSoftware({ vulnerabilities: rated({ low: 1200 }) }))).toContain("1 of 1,200.")
		expect(restText(fixSoftware({ vulnerabilities: rated({ high: 1 }), listed: [vulnerability()] }))).toBe("")
		// None of its ports has those of all parts of Windows.
		expect(restText(fixSoftware({ names: ["HTTP.sys", "IIS"], packages: null }))).toBe(
			"1 of 5. Open a port to see those of the part that answers there."
		)
	})
})

describe("the list", () => {
	const noted = (open_ports: number, over: Partial<ReturnType<typeof fixList>> = {}) =>
		notes(fixList([], { open_ports, ...over }))

	it("says of how many ports it can't tell", () => {
		const unknown = (open: number, unknown_ports: number) => noted(open, { unknown_ports })[0]
		const rest =
			"is vulnerable: no agent is confirmed there, it isn't known what answers, or Wazuh lists nothing at all for its agent."
		expect(noted(11)).toEqual([])
		expect(unknown(11, 5)).toBe(`CoPilot can't tell whether the software behind 5 of the 11 open ports ${rest}`)
		expect(unknown(11, 11)).toBe(`CoPilot can't tell whether the software behind any of the 11 open ports ${rest}`)
		expect(unknown(1, 1)).toBe(`CoPilot can't tell whether the software behind the open port ${rest}`)
		expect(unknown(4500, 1200)).toContain("1,200 of the 4,500 open ports")
	})

	it("says which ports it leaves out, and that nothing has a score", () => {
		const rest = "for weeks, so what is there isn't in this list."
		expect(noted(11, { unscanned_ports: 1200 })).toEqual([`No scan has looked at 1,200 more open ports ${rest}`])
		expect(noted(11, { unscanned_ports: 1 })).toEqual([`No scan has looked at 1 more open port ${rest}`])
		expect(noted(0, { unscanned_ports: 3 })).toEqual([`No scan has looked at 3 open ports ${rest}`])
		expect(noted(11, { unknown_ports: 2, unscanned_ports: 3, has_epss: false })).toEqual([
			expect.stringContaining("2 of the 11"),
			expect.stringContaining("3 more"),
			"CoPilot has no EPSS scores for the vulnerable software here, so it is ranked by its severity alone, unless attackers are known to exploit it."
		])
	})

	it("says that it has no recent copy of CISA's list, which isn't that nothing here is on it", () => {
		const old =
			"CoPilot has no recent copy of CISA's list of known exploited vulnerabilities, so what is on it may not be marked here."
		expect(noted(11, { has_kev: false })).toEqual([old])
		expect(noted(11, { has_kev: false, has_epss: false })).toEqual([old, expect.stringContaining("EPSS")])
	})

	it("says why there is nothing in it, which isn't always that all is well", () => {
		const nothing = (open_ports: number, unscanned_ports: number) =>
			nothingText(fixList([], { open_ports, unscanned_ports }))
		expect(nothing(3, 4)).toBe("Nothing to fix that CoPilot knows of")
		expect(nothing(0, 4)).toBe("No open port has been scanned for weeks")
		expect(nothing(0, 0)).toBe("CoPilot knows of no open ports yet")
	})
})
