import type { AxiosAdapter, InternalAxiosRequestConfig } from "axios"
import { flushPromises, mount } from "@vue/test-utils"
import axios from "axios"
import { NMessageProvider, NSelect } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { createMemoryHistory, createRouter } from "vue-router"

/**
 * The alerts list by priority (#1412): a Priority filter (any of P1 to P5, sent as a repeated
 * `priority` param, kept in the URL) and a Priority sort (P1 first, newest first within each),
 * both answered by /alerts/filter over the whole dataset.
 */

vi.mock("@/stores/auth", () => ({
	useAuthStore: () => ({ userToken: null, refreshToken: vi.fn() })
}))
vi.mock("@/composables/useGlobalCustomerFilter", async () => {
	const { ref: vueRef } = await import("vue")
	return {
		useGlobalCustomerFilter: () => ({ globalCustomerCodes: vueRef([]), onGlobalCustomerFilterChange: vi.fn() })
	}
})

const { HttpClient } = await import("@/api/http-client")
const alerts = (await import("@/api/endpoints/incidentManagement/alerts")).default
const AlertsFilters = (await import("../AlertsFilters.vue")).default

function recordingAdapter(seen: string[]): AxiosAdapter {
	return (config: InternalAxiosRequestConfig) => {
		seen.push(axios.getUri(config))
		// Never settles: the option lists the filter bar loads are not under test.
		return new Promise(() => {})
	}
}

const seen: string[] = []

beforeEach(() => {
	setActivePinia(createPinia())
	seen.length = 0
	HttpClient.defaults.adapter = recordingAdapter(seen)
})

async function sent(query: Parameters<typeof alerts.getAlertsList>[0]) {
	seen.length = 0
	void alerts.getAlertsList(query)
	await vi.waitFor(() => expect(seen).toHaveLength(1))
	return new URL(seen[0], "http://x")
}

describe("the alerts endpoint", () => {
	it("sends the selected priorities as a repeated param, with the other filters", async () => {
		const url = await sent({
			filters: [
				{ type: "priority", value: ["P1", "P2"] },
				{ type: "status", value: "OPEN" }
			]
		})

		expect(url.pathname).toMatch(/\/incidents\/db_operations\/alerts\/filter$/)
		expect(url.searchParams.getAll("priority")).toEqual(["P1", "P2"])
		expect(url.searchParams.get("status")).toBe("OPEN")
		expect(url.searchParams.has("sort_by")).toBe(false)
	})

	it("sorts by priority through the filter route, with or without filters", async () => {
		const bare = await sent({ sort: "priority", customerCodes: ["ACME"] })
		expect(bare.pathname).toMatch(/\/incidents\/db_operations\/alerts\/filter$/)
		expect(bare.searchParams.get("sort_by")).toBe("priority")
		expect(bare.searchParams.get("order")).toBe("desc")
		expect(bare.searchParams.getAll("customer_codes")).toEqual(["ACME"])

		const filtered = await sent({ sort: "priority", filters: [{ type: "severity", value: ["High"] }] })
		expect(filtered.searchParams.get("sort_by")).toBe("priority")
		expect(filtered.searchParams.getAll("severity")).toEqual(["High"])
	})

	it("keeps newest first, and the plain route, by default", async () => {
		const url = await sent({ sort: "asc" })
		expect(url.pathname).toMatch(/\/incidents\/db_operations\/alerts$/)
		expect(url.searchParams.get("order")).toBe("asc")
		expect(url.searchParams.has("sort_by")).toBe(false)
	})
})

async function mountFilters(props: Record<string, unknown>, query: Record<string, string | string[]> = {}) {
	const router = createRouter({
		history: createMemoryHistory(),
		routes: [{ path: "/", component: { render: () => null } }]
	})
	await router.push({ path: "/", query })
	const wrapper = mount(
		defineComponent({
			setup: () => () => h(NMessageProvider, null, { default: () => h(AlertsFilters, props) })
		}),
		{ global: { plugins: [router] } }
	)
	await flushPromises()
	return { wrapper, filters: wrapper.findComponent(AlertsFilters), router }
}

describe("alertsFilters", () => {
	it("offers the five priorities, P1 first, in a multi-select", async () => {
		const { wrapper, filters } = await mountFilters({ preset: [{ type: "priority", value: ["P2", "P1"] }] })

		const select = wrapper.findComponent(NSelect)
		expect(select.props("multiple")).toBe(true)
		expect((select.props("options") as { value: string }[]).map(o => o.value)).toEqual(["P1", "P2", "P3", "P4", "P5"])
		// Kept in P1-first order, whatever order it was given in.
		expect(filters.emitted("submit")?.[0]).toEqual([[{ type: "priority", value: ["P1", "P2"] }]])
	})

	it("restores the filter from the URL, a single priority as a list and unknown ones dropped", async () => {
		const { filters } = await mountFilters({ useQueryString: true }, { priority: ["P3", "P9", "high"] })
		expect(filters.emitted("submit")?.[0]).toEqual([[{ type: "priority", label: "Priority", value: ["P3"] }]])

		const single = await mountFilters({ useQueryString: true }, { priority: "P1" })
		expect(single.filters.emitted("submit")?.[0]).toEqual([[{ type: "priority", label: "Priority", value: ["P1"] }]])

		const none = await mountFilters({ useQueryString: true }, { priority: "P0" })
		expect(none.filters.emitted("submit")).toBeUndefined()
	})

	it("writes the filter to the URL", async () => {
		const { router } = await mountFilters({ useQueryString: true }, { priority: ["P1", "P2"] })
		expect(router.currentRoute.value.query.priority).toEqual(["P1", "P2"])
	})
})
