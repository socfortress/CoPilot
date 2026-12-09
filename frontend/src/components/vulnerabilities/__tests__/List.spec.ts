/**
 * The Vulnerabilities page's list (#1424): one card per CVE in EPSS order, the findings and the other orders
 * a click away, a word about what the filters or missing scores leave out, and the tag filter (#1434).
 */
import type { VueWrapper } from "@vue/test-utils"
import type { NSelect } from "naive-ui"
import { flushPromises } from "@vue/test-utils"
import { NDropdown, NPagination, NRadioGroup } from "naive-ui"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { mountWithRouter } from "@/components/common/__tests__/modal-page-harness"
import List from "../List.vue"
import ListFilters from "../ListFilters.vue"
import VulnerabilityCard from "../VulnerabilityCard.vue"
import VulnerabilityCveCard from "../VulnerabilityCveCard.vue"
import { answer, CVE, FINDING } from "./fixtures"

const search = vi.hoisted(() => vi.fn())
const summarize = vi.hoisted(() => vi.fn())
const assetOptions = vi.hoisted(() => vi.fn())
const globalCodes = vi.hoisted(() => ({ value: [] as string[] }))

vi.mock("@/api", async () => {
	const { pendingApi } = await import("@/components/common/__tests__/modal-page-stubs")
	const vulnerabilities = { searchVulnerabilities: search, summarizeVulnerabilities: summarize }
	const agents = { getAssetContextOptions: assetOptions, getAgents: () => new Promise(() => {}) }
	return { default: pendingApi({ vulnerabilities, agents }) }
})
vi.mock("naive-ui", async importOriginal => {
	const { stubOverlays } = await import("@/components/common/__tests__/modal-page-stubs")
	return stubOverlays(await importOriginal<Record<string, unknown>>())
})
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({ globalCustomerCodes: globalCodes, onGlobalCustomerFilterChange: vi.fn() })
}))

/** Past the debounce: what the page asked since. */
async function asked() {
	search.mockClear()
	await vi.advanceTimersByTimeAsync(300)
	await flushPromises()
	return search.mock.calls.map(([query]) => query)
}

async function open() {
	const { wrapper } = await mountWithRouter(List, {}, ["VulnerabilityCveDetails"])
	const first = await asked()
	return { wrapper, first }
}

function notice(wrapper: VueWrapper, name: string) {
	return wrapper.find(`[data-testid=vulnerabilities-${name}]`)
}

beforeEach(() => {
	vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] })
	localStorage.clear()
	globalCodes.value = []
	search.mockReset().mockResolvedValue(answer([CVE]))
	summarize.mockReset().mockReturnValue(new Promise(() => {}))
	assetOptions.mockReset().mockResolvedValue({
		data: {
			success: true,
			tags: [{ key: "pci", values: [] }],
			automatic_tags: [{ key: "database", values: ["PostgreSQL"] }]
		}
	})
})

afterEach(() => {
	vi.useRealTimers()
})

describe("the list", () => {
	it("opens with one card per CVE, the highest EPSS score first", async () => {
		const { wrapper, first } = await open()

		expect(first).toEqual([{ sort_by: "epss", group_by: "cve", page: 1, page_size: 25 }])
		expect(wrapper.findAllComponents(VulnerabilityCveCard)).toHaveLength(1)
		expect(wrapper.findComponent(VulnerabilityCard).exists()).toBe(false)
	})

	it("starts another view or order from its first page, in one request", async () => {
		const { wrapper } = await open()
		wrapper.getComponent(NPagination).vm.$emit("update:page", 2)
		expect(await asked()).toEqual([{ sort_by: "epss", group_by: "cve", page: 2, page_size: 25 }])

		search.mockResolvedValue(answer([FINDING]))
		wrapper.getComponent(NRadioGroup).vm.$emit("update:value", "findings")
		expect(await asked()).toEqual([{ sort_by: "epss", group_by: undefined, page: 1, page_size: 25 }])
		expect(wrapper.findAllComponents(VulnerabilityCard)).toHaveLength(1)
		expect(wrapper.findComponent(VulnerabilityCveCard).exists()).toBe(false)

		const sort = wrapper.getComponent("[data-testid=vulnerabilities-sort]") as VueWrapper
		sort.vm.$emit("update:value", "criticality")
		expect(await asked()).toEqual([{ sort_by: "criticality", group_by: undefined, page: 1, page_size: 25 }])
	})

	it("asks for the sidebar's customers from the first request on", async () => {
		globalCodes.value = ["ACME"]
		const { first } = await open()

		expect(first).toEqual([expect.objectContaining({ customer_codes: ["ACME"] })])
		expect(summarize.mock.calls.map(([filters]) => filters)).toEqual([{ customer_codes: ["ACME"] }])
	})
})

describe("what the list leaves out", () => {
	it("says how many agents have no criticality, and includes them", async () => {
		const { wrapper } = await open()
		expect(notice(wrapper, "unassessed").exists()).toBe(false)

		search.mockResolvedValue(answer([CVE], { agents_without_criticality: 12 }))
		wrapper.getComponent(ListFilters).vm.setFilter([{ type: "criticality", value: ["Critical"] }])
		expect(await asked()).toEqual([expect.objectContaining({ criticality: ["Critical"] })])
		expect(notice(wrapper, "unassessed").text()).toContain("12 agents have no criticality set")

		await notice(wrapper, "unassessed").get("button").trigger("click")
		expect(await asked()).toEqual([expect.objectContaining({ criticality: ["Critical", "not_set"] })])
	})

	it("says so when CoPilot has no EPSS scores, and offers no EPSS filter", async () => {
		const offered = (wrapper: VueWrapper) =>
			wrapper
				.getComponent(NDropdown)
				.props("options")
				?.map(({ key }) => key)

		const { wrapper: scored } = await open()
		expect(notice(scored, "no-epss").exists()).toBe(false)
		expect(offered(scored)).toContain("epss_min")

		search.mockResolvedValue(answer([{ ...CVE, epss_score: null, epss_percentile: null }], { epss_date: null }))
		const { wrapper } = await open()
		expect(notice(wrapper, "no-epss").text()).toContain("CoPilot has no EPSS scores yet")
		expect(offered(wrapper)).not.toContain("epss_min")
		expect(wrapper.get("[data-testid=vulnerability-epss]").text()).toBe("EPSS—")
	})

	it("shows a failed read as a problem, never as an empty list", async () => {
		search.mockResolvedValue(answer([], { total_count: 0 }))
		search.mockResolvedValueOnce({
			data: { ...answer([]).data, success: false, message: "No answer from the indexer" }
		})
		const { wrapper } = await open()
		expect(notice(wrapper, "problem").text()).toBe("No answer from the indexer")
		expect(wrapper.text()).not.toContain("No vulnerabilities found")

		search.mockRejectedValueOnce({ response: { data: { detail: "criticality must be one of …" } } })
		wrapper.getComponent(NRadioGroup).vm.$emit("update:value", "findings")
		await asked()
		expect(notice(wrapper, "problem").exists()).toBe(true)

		wrapper.getComponent(NRadioGroup).vm.$emit("update:value", "cve")
		await asked()
		expect(notice(wrapper, "problem").exists()).toBe(false)
		expect(wrapper.text()).toContain("No vulnerabilities found")
	})
})

describe("by tag", () => {
	it("offers the tags people added and the automatic ones, and asks for the agents with every one picked", async () => {
		const { wrapper } = await open()
		const addFilter = wrapper.findAll("button").find(button => button.text() === "Add filter")
		await addFilter?.trigger("click")
		wrapper.getComponent(NDropdown).vm.$emit("select", "tags")
		await flushPromises()

		const tags = wrapper.getComponent<typeof NSelect>("[data-testid=vulnerabilities-filter-tags]")
		expect(tags.props("options")).toEqual([
			{ label: "database", value: "database" },
			{ label: "database=PostgreSQL", value: "database=PostgreSQL" },
			{ label: "pci", value: "pci" }
		])
		tags.vm.$emit("update:value", ["pci", "database=PostgreSQL"])
		await flushPromises()
		await wrapper
			.findAll("button")
			.find(button => button.text() === "Submit")
			?.trigger("click")

		expect(await asked()).toEqual([expect.objectContaining({ tags: ["pci", "database=PostgreSQL"], page: 1 })])
		expect(summarize).toHaveBeenLastCalledWith({ tags: ["pci", "database=PostgreSQL"] }, expect.anything())
	})
})
