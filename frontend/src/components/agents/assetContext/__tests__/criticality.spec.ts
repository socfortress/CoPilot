/** An agent's criticality (#1410): Not set is apart from Low, and the order puts the most critical first. */
import { describe, expect, it } from "vitest"
import {
	compareByCriticality,
	CRITICALITY_FILTER_OPTIONS,
	CRITICALITY_OPTIONS,
	criticalityLabel,
	criticalityRank,
	criticalityTone,
	normalizeCriticality,
	NOT_SET,
	sortAgents
} from "../criticality"

describe("criticality", () => {
	it("reads the four levels in any case and nothing else", () => {
		expect(["low", " MEDIUM ", "High", "critical"].map(normalizeCriticality)).toEqual([
			"Low",
			"Medium",
			"High",
			"Critical"
		])
		expect([null, undefined, "", "none", NOT_SET, 3, true].map(normalizeCriticality)).toEqual([
			null,
			null,
			null,
			null,
			null,
			null,
			null
		])
	})

	it("ranks Not set under Low, never as Low", () => {
		expect([null, "Low", "Medium", "High", "Critical"].map(criticalityRank)).toEqual([0, 1, 2, 3, 4])
		expect(criticalityLabel(null)).toBe("Not set")
		expect(criticalityLabel("low")).toBe("Low")
	})

	it("colours the levels as alert severities do, and Not set not at all", () => {
		expect(criticalityTone("Critical")).toBe("var(--error-color)")
		expect(criticalityTone("High")).toBe("var(--error-color)")
		expect(criticalityTone("Medium")).toBe("var(--warning-color)")
		expect(criticalityTone("Low")).toBe("var(--success-color)")
		expect(criticalityTone(null)).toBeNull()
	})

	it("lists the most critical first, Not set last", () => {
		expect(CRITICALITY_OPTIONS.map(o => o.value)).toEqual(["Critical", "High", "Medium", "Low", null])
		expect(CRITICALITY_FILTER_OPTIONS.map(o => o.value)).toEqual(["Critical", "High", "Medium", "Low", NOT_SET])
	})

	it("sorts by criticality, then by agent id as a number", () => {
		const agents = [
			{ agent_id: "010", criticality: null },
			{ agent_id: "002", criticality: "Low" },
			{ agent_id: "009", criticality: "Critical" },
			{ agent_id: "003", criticality: "Critical" },
			{ agent_id: "001", criticality: null }
		] as const
		const byCriticality = sortAgents([...agents], "criticality").map(a => a.agent_id)
		expect(byCriticality).toEqual(["003", "009", "002", "001", "010"])
		expect(sortAgents([...agents], "agent_id").map(a => a.agent_id)).toEqual(["001", "002", "003", "009", "010"])
		expect([...agents].sort(compareByCriticality)[0]?.criticality).toBe("Critical")
	})

	it("returns a new array and survives ids that aren't numbers", () => {
		const agents = [{ agent_id: "b" }, { agent_id: "002" }, { agent_id: "a" }]
		const sorted = sortAgents(agents, "agent_id")
		expect(sorted).not.toBe(agents)
		expect(sorted.map(a => a.agent_id)).toEqual(["b", "a", "002"])
	})
})
