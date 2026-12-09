/**
 * The asset context's form and list helpers (#1410). The backend checks every value again
 * (`app/agents/asset_context/utils/text.py`); these say so before a save is refused, in its words.
 */
import type { AssetContext, AssetContextSummary } from "@/types/agents"
import { describe, expect, it } from "vitest"
import {
	allTagFilterOptions,
	draftFrom,
	draftProblems,
	hasContext,
	hasUnsafeCharacters,
	knowledgeRoleLabel,
	limitTagFilter,
	matchNote,
	oneLine,
	parseTag,
	payloadFrom,
	ROLE_SUGGESTIONS,
	suggestionsFor,
	summariesByAgent,
	summaryKey,
	tagFilterOptions,
	tagProblem,
	TAGS_MAX,
	tagText
} from "../assetContext"

const CONTEXT: AssetContext = {
	agent_id: "002",
	hostname: "dc01",
	customer_code: "ACME",
	criticality: "Critical",
	critical_asset: true,
	criticality_rule: null,
	role: "Domain controller",
	services: ["AD DS", "DNS"],
	owner: "IT Infrastructure",
	business_unit: "Corporate",
	notes: "Two DCs.\nThis one holds the FSMO roles.",
	tags: [{ id: 1, key: "env", value: "prod", created_at: null, created_by: "ana" }],
	version: 3,
	updated_at: "2026-12-01T10:00:00+00:00",
	updated_by: "ana",
	knowledge_roles: [],
	automatic_tags: [],
	inventory: "full",
	inventory_checked_at: "2026-12-08T10:00:00+00:00"
}

describe("tags", () => {
	it("reads a label, or key=value split at the first =", () => {
		expect(parseTag(" PCI ")).toEqual({ key: "PCI", value: "" })
		expect(parseTag("env = prod")).toEqual({ key: "env", value: "prod" })
		expect(parseTag("query=a=b")).toEqual({ key: "query", value: "a=b" })
		expect(parseTag("owner=Finance   team")).toEqual({ key: "owner", value: "Finance team" })
		expect(parseTag("")).toBeNull()
		expect(parseTag("=prod")).toBeNull()
		expect(tagText({ key: "env", value: "prod" })).toBe("env=prod")
		expect(tagText({ key: "PCI", value: "" })).toBe("PCI")
	})

	it("refuses what the backend would, before it is sent", () => {
		const existing = [{ key: "env", value: "prod" }]
		expect(tagProblem(null, existing)).toBe("Type a label, or key=value")
		expect(tagProblem({ key: "ENV", value: "Prod" }, existing)).toBe("This tag is already on the agent")
		expect(tagProblem({ key: "env", value: "dev" }, existing)).toBeNull()
		expect(tagProblem({ key: "a".repeat(65), value: "" }, [])).toContain("at most 64")
		expect(tagProblem({ key: "env", value: "v".repeat(129) }, [])).toContain("at most 128")
		expect(tagProblem({ key: "<script>", value: "" }, [])).toContain("angle brackets")
		expect(tagProblem({ key: "pci\u200B", value: "" }, [])).toContain("invisible")
		const full = Array.from({ length: TAGS_MAX }, (_, i) => ({ key: `t${i}`, value: "" }))
		expect(tagProblem({ key: "one-more", value: "" }, full)).toContain(`at most ${TAGS_MAX} tags`)
	})

	it("offers each key alone, then every key=value in use", () => {
		expect(
			tagFilterOptions([
				{ key: "env", values: ["dev", "prod"] },
				{ key: "PCI", values: [] }
			]).map(o => o.value)
		).toEqual(["env", "env=dev", "env=prod", "PCI"])
	})

	it("offers people's tags and automatic ones together, each once whatever its case (#1434)", () => {
		const options = {
			roles: [],
			services: [],
			owners: [],
			business_units: [],
			tags: [
				{ key: "Database", values: ["postgresql", "Redis"] },
				{ key: "PCI", values: [] }
			],
			automatic_tags: [
				{ key: "database", values: ["MySQL", "PostgreSQL"] },
				{ key: "domain-controller", values: [] }
			]
		}
		expect(allTagFilterOptions(options).map(o => o.value)).toEqual([
			"Database",
			"database=MySQL",
			"Database=postgresql",
			"Database=Redis",
			"domain-controller",
			"PCI"
		])
		expect(allTagFilterOptions(null)).toEqual([])
	})

	it("takes no more than ten tags in a filter, as the API, and always lets one go", () => {
		const options = Array.from({ length: 12 }, (_, n) => ({ label: `t${n}`, value: `t${n}` }))
		const nine = options.slice(0, 9).map(o => o.value)
		expect(limitTagFilter(options, nine)).toBe(options)
		expect(limitTagFilter(options, null)).toBe(options)

		const limited = limitTagFilter(options, [...nine, "t9"])
		expect(limited.filter(o => o.disabled).map(o => o.value)).toEqual(["t10", "t11"])
		expect(limited.slice(0, 10).every(o => !o.disabled)).toBe(true)
	})
})

describe("the form", () => {
	it("starts from the stored context, or empty", () => {
		expect(draftFrom(CONTEXT)).toEqual({
			role: "Domain controller",
			services: ["AD DS", "DNS"],
			owner: "IT Infrastructure",
			businessUnit: "Corporate",
			notes: "Two DCs.\nThis one holds the FSMO roles."
		})
		expect(draftFrom(null)).toEqual({ role: "", services: [], owner: "", businessUnit: "", notes: "" })
	})

	it("sends one clean line per field, blanks as null, services once each, notes with their lines", () => {
		const payload = payloadFrom(
			{
				role: "  Domain   controller ",
				services: ["DNS", " dns ", "", "AD  DS"],
				owner: "   ",
				businessUnit: "Corporate",
				notes: "  line one\nline two  "
			},
			3
		)
		expect(payload).toEqual({
			role: "Domain controller",
			services: ["DNS", "AD DS"],
			owner: null,
			business_unit: "Corporate",
			notes: "line one\nline two",
			expected_version: 3
		})
	})

	it("names each field the backend would refuse, and only those", () => {
		expect(draftProblems(draftFrom(CONTEXT))).toEqual({})
		const problems = draftProblems({
			role: "r".repeat(65),
			services: ["<b>"],
			owner: "o".repeat(129),
			businessUnit: "bu\u202E",
			notes: "n".repeat(4001)
		})
		expect(problems.role).toBe("Can be at most 64 characters")
		expect(problems.owner).toBe("Can be at most 128 characters")
		expect(problems.businessUnit).toContain("invisible")
		expect(problems.services).toContain("angle brackets")
		expect(problems.notes).toBe("Can be at most 4000 characters")
		// The length counts what is stored: a run of spaces is one.
		expect(draftProblems({ ...draftFrom(null), role: `${"r".repeat(32)}${" ".repeat(40)}${"r".repeat(31)}` })).toEqual(
			{}
		)
		expect(draftProblems({ ...draftFrom(null), services: Array.from({ length: 33 }, (_, i) => `s${i}`) })).toEqual({
			services: "At most 32 services"
		})
	})

	it("keeps tabs and line breaks out of the unsafe characters", () => {
		expect(hasUnsafeCharacters("a\tb\r\nc")).toBe(false)
		expect(hasUnsafeCharacters("a\u0007b")).toBe(true)
		expect(hasUnsafeCharacters("a\u2028b")).toBe(true)
		expect(oneLine("  a \t b\n c ")).toBe("a b c")
	})

	it("suggests Customer Knowledge's roles and what is in use, matching what was typed", () => {
		expect(ROLE_SUGGESTIONS).toContain("Domain controller")
		expect(ROLE_SUGGESTIONS).not.toContain("Other")
		expect(suggestionsFor("dom", [...ROLE_SUGGESTIONS, "Domain controller"])).toEqual(["Domain controller"])
		expect(suggestionsFor("Domain controller", ROLE_SUGGESTIONS)).toEqual([])
		expect(suggestionsFor("", ["a", "b", "A"])).toEqual(["a", "b"])
		expect(suggestionsFor("", Array.from({ length: 20 }, (_, i) => `x${i}`))).toHaveLength(10)
	})

	it("reads Customer Knowledge's role values as words", () => {
		expect(knowledgeRoleLabel("domain_controller")).toBe("Domain controller")
		expect(knowledgeRoleLabel({ id: 1, role: "something_new", crown_jewel: false, owner: null, note: null })).toBe(
			"something_new"
		)
	})
})

describe("lists", () => {
	it("tells an agent with nothing recorded from one with something", () => {
		expect(hasContext(null)).toBe(false)
		const empty = { role: null, services: [], owner: null, business_unit: null, notes: null, tags: [] }
		expect(hasContext(empty)).toBe(false)
		expect(hasContext({ ...empty, tags: CONTEXT.tags })).toBe(true)
		expect(hasContext({ ...empty, notes: "x" })).toBe(true)
	})

	it("pairs a summary with its agent by customer, id and host name", () => {
		const summary = { agent_id: "001", hostname: "WEB-01", customer_code: "GLOBEX" } as AssetContextSummary
		const map = summariesByAgent([summary])
		expect(map.get(summaryKey({ agent_id: "001", hostname: "web-01", customer_code: "GLOBEX" }))).toBe(summary)
		expect(map.get(summaryKey({ agent_id: "001", hostname: "web-01", customer_code: "ACME" }))).toBeUndefined()
	})

	it("says why an alert's asset has no context", () => {
		expect(matchNote("none")).toContain("No agent")
		expect(matchNote("ambiguous")).toContain("Several")
		expect(matchNote("hostname")).toBeNull()
	})
})
