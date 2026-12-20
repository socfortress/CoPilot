import { describe, expect, it } from "vitest"
import { AgentStatus } from "@/types/agents"
import {
	activeFilters,
	criticalitySummary,
	criticalOrder,
	isStale,
	lastContact,
	listSummary,
	onlineOrder,
	roleTagsSummary,
	toggleCriticality
} from "../toolbar"

const NOW = Date.parse("2026-12-18T12:00:00Z")
const ago = (minutes: number) => new Date(NOW - minutes * 60_000).toISOString()
function agent(host: string, online: boolean, minutes: number) {
  return {
	hostname: host,
	wazuh_agent_status: online ? AgentStatus.Active : AgentStatus.Disconnected,
	wazuh_last_seen: ago(minutes)
}
}

describe("the agents panel's helpers", () => {
	it("sums up criticality in the bar's order, and toggles a segment", () => {
		expect(criticalitySummary([])).toBe("any")
		expect(criticalitySummary(["not_set", "High", "Critical"])).toBe("C·H·NS")
		expect(toggleCriticality(["Low"], "Critical")).toEqual(["Critical", "Low"])
		expect(toggleCriticality(["Critical", "Low"], "Critical")).toEqual(["Low"])
	})

	it("reads several values as the first two and how many more", () => {
		expect(listSummary(["acme"])).toEqual({ text: "acme", more: 0 })
		expect(listSummary(["acme", "globex", "initech"])).toEqual({ text: "acme, globex", more: 1 })
	})

	it("reads role and tags on one line", () => {
		expect(roleTagsSummary(null, [])).toBe("any · any")
		expect(roleTagsSummary("Web server", ["env=prod"])).toBe("Web server · env=prod")
		expect(roleTagsSummary(null, ["a", "b"])).toBe("any · 2 tags")
	})

	it("counts the filters Reset would turn off, the search included", () => {
		const none = { search: " ", customerCodes: [], criticality: [], role: null, tags: [], incompleteOnly: false }
		expect(activeFilters(none)).toBe(0)
		expect(activeFilters({ ...none, search: "web", role: "x", tags: ["a", "b"], incompleteOnly: true })).toBe(4)
	})

	it("says how long ago an agent was heard from, and when that is stale", () => {
		expect(lastContact(agent("a", true, 2), NOW)).toBe("2m")
		expect(lastContact(agent("a", true, 5 * 60), NOW)).toBe("5h")
		expect(lastContact(agent("a", true, 3 * 24 * 60), NOW)).toBe("3d")
		expect(lastContact({ wazuh_last_seen: "never" }, NOW)).toBe("—")
		expect(isStale(agent("a", false, 61), NOW)).toBe(true)
		expect(isStale(agent("a", false, 30), NOW)).toBe(false)
		expect(isStale(agent("a", true, 600), NOW)).toBe(false)
	})

	it("orders critical assets offline first, and online agents newest first", () => {
		const list = [agent("on-old", true, 50), agent("off", false, 900), agent("on-new", true, 1)]
		expect(criticalOrder(list).map(a => a.hostname)).toEqual(["off", "on-new", "on-old"])
		expect(onlineOrder(list).map(a => a.hostname)).toEqual(["on-new", "on-old", "off"])
	})
})
