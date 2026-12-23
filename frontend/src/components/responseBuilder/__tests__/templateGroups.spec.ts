/**
 * PB-1: templateGroups.ts: the scenario a template's tags name, how tags read on a chip, the word-by-word search over
 * names, descriptions, tags and their readable names, and which templates fit the alert (libraryNav.spec.ts has the
 * sections built from them).
 */
import type { PlaybookSummary } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import {
	detectionOnly,
	rankedSuggestions,
	SCENARIO_GROUPS,
	scenarioOf,
	SUGGESTED_LIMIT,
	tagLabel,
	templateMatches
} from "../templateGroups"

function tpl(slug: string, tags: string[], over: Partial<PlaybookSummary> = {}): PlaybookSummary {
	return {
		id: `template:${slug}`,
		name: slug.replace(/-/g, " "),
		description: `Description of ${slug}.`,
		tags,
		customer_code: null,
		enabled: true,
		is_template: true,
		node_count: 3,
		suggested: false,
		...over
	}
}

/** 16 templates over every scenario, two of them suggested. */
function pack(): PlaybookSummary[] {
	return [
		tpl("ioc-triage", ["enrichment", "scenario:general"], { suggested: true }),
		tpl("hash-triage", ["enrichment", "scenario:general"]),
		tpl("host-deep-dive", ["endpoint", "scenario:general"]),
		tpl("windows-suspicious-powershell", ["endpoint", "scenario:windows"], { suggested: true }),
		tpl("windows-persistence-review", ["hunt", "scenario:windows"]),
		tpl("linux-host-triage", ["endpoint", "scenario:linux"]),
		tpl("crowdstrike-detection-triage", ["response", "scenario:edr", "vendor:crowdstrike"], { description: "Isolate the host on the EDR." }),
		tpl("crowdstrike-critical-containment", ["response", "scenario:edr", "vendor:crowdstrike"]),
		tpl("defender-block-file-hash", ["response", "scenario:edr", "vendor:defender"]),
		tpl("o365-suspicious-sign-in", ["identity", "scenario:email-identity", "vendor:office365"]),
		tpl("duo-mfa-fatigue", ["identity", "scenario:email-identity", "vendor:duo"]),
		tpl("firewall-c2-block", ["response", "scenario:network", "vendor:sonicwall", "vendor:fortinet"]),
		tpl("suricata-ids-triage", ["triage", "scenario:network", "vendor:suricata"]),
		tpl("branch-and-rejoin", ["logic", "scenario:other"]),
		tpl("untagged", ["logic"]),
		tpl("unknown-scenario", ["SCENARIO:Mainframe"])
	]
}

describe("scenarioOf / tagLabel (PB-1)", () => {
	it("reads the scenario tag case-insensitively, and falls back to Other", () => {
		expect(scenarioOf(["triage", "scenario:windows"])).toBe("windows")
		expect(scenarioOf(["SCENARIO:Email-Identity"])).toBe("email-identity")
		expect(scenarioOf(["scenario:mainframe"])).toBe("other")
		expect(scenarioOf([])).toBe("other")
		expect(scenarioOf(undefined)).toBe("other")
	})

	it("names scenario and vendor tags, and leaves every other tag as it is", () => {
		expect(tagLabel("scenario:email-identity")).toBe("Email & identity")
		expect(tagLabel("vendor:crowdstrike")).toBe("CrowdStrike")
		expect(tagLabel("vendor:office365")).toBe("Office 365")
		expect(tagLabel("vendor:bitdefender")).toBe("Bitdefender")
		expect(tagLabel("vendor:nope")).toBe("vendor:nope")
		expect(tagLabel("enrichment")).toBe("enrichment")
		expect(SCENARIO_GROUPS.map(g => g.key)).toEqual(["general", "windows", "linux", "edr", "email-identity", "network", "other"])
	})
})

describe("templateMatches (PB-1)", () => {
	const cs = tpl("crowdstrike-detection-triage", ["response", "scenario:edr", "vendor:crowdstrike"], { description: "Isolate the host on the EDR." })

	it("needs every word, each found in the name, description, a tag or a tag's readable name", () => {
		expect(templateMatches(cs, "")).toBe(true)
		expect(templateMatches(cs, "   ")).toBe(true)
		expect(templateMatches(cs, "crowdstrike isolate")).toBe(true)
		expect(templateMatches(cs, "CROWDSTRIKE   Isolate")).toBe(true)
		expect(templateMatches(cs, "crowdstrike phishing")).toBe(false)
		expect(templateMatches(cs, "EDR vendors")).toBe(true) // the group's name
		const o365 = tpl("sign-in", ["identity", "vendor:office365", "scenario:email-identity"])
		expect(templateMatches(o365, "office 365")).toBe(true) // the vendor's name, not its key
		expect(templateMatches(o365, "email")).toBe(true)
		expect(templateMatches(o365, "linux")).toBe(false)
	})

	it("still finds what a whole-phrase search found", () => {
		expect(templateMatches(cs, "detection triage")).toBe(true)
		expect(templateMatches(cs, "on the edr")).toBe(true)
	})
})

describe("what fits the alert (PB-1, PB-11)", () => {
	it("ranks the suggested templates by the server's fit and keeps ties in order; one without a score comes last", () => {
		const fits = Array.from({ length: SUGGESTED_LIMIT + 3 }, (_v, i) =>
			tpl(`fit-${String(i).padStart(2, "0")}`, ["enrichment", "scenario:general"], { suggested: true, suggest_score: i === 5 ? 104 : i === 9 ? 51 : 1 }))
		const all = [...pack().map(t => ({ ...t, suggested: false })), ...fits]
		expect(rankedSuggestions(all)).toHaveLength(SUGGESTED_LIMIT + 3)
		expect(rankedSuggestions(all).slice(0, 3).map(t => t.id)).toEqual(["template:fit-05", "template:fit-09", "template:fit-00"])
		expect(rankedSuggestions([tpl("a", [], { suggested: true }), tpl("b", [], { suggested: true, suggest_score: 2 })]).map(t => t.id)).toEqual([
			"template:b",
			"template:a"
		])
	})

	it("detectionOnly keeps the detection's own templates that aren't suggested (PB-11)", () => {
		const all = pack().map(t => {
			if (t.id === "template:crowdstrike-detection-triage") return { ...t, suggested: false, suggest_score: null, detection_match: true }
			// a suggested template the detection names too can launch: Suggested lists it
			return t.id === "template:ioc-triage" ? { ...t, detection_match: true } : t
		})
		expect(detectionOnly(all).map(t => t.id)).toEqual(["template:crowdstrike-detection-triage"])
	})
})
