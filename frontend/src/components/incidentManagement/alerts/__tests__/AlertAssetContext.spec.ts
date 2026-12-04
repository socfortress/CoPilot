/**
 * An alert shows the criticality, role and tags of the agents behind its assets (#1410). The backend
 * matches each asset among the alert's own customer's agents; the view only shows what it answered.
 */
import type { AlertAssetContext as AssetRow } from "@/types/agents"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import CriticalityTag from "@/components/agents/assetContext/CriticalityTag.vue"
import AlertAssetContext from "../AlertAssetContext.vue"

const getAlertAssetContext = vi.hoisted(() => vi.fn())
const navigate = vi.hoisted(() => vi.fn())

vi.mock("@/api", () => ({ default: { incidentManagement: { alerts: { getAlertAssetContext } } } }))
vi.mock("@/composables/useNavigation", () => ({
	useNavigation: () => ({
		routeAgent: (id: string) => ({ href: () => `/agents/${id}`, navigate: () => navigate(id) })
	})
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))

enableAutoUnmount(afterEach)

function row(overrides: Partial<AssetRow>): AssetRow {
	return {
		asset_id: 1,
		asset_name: "dc01",
		match: "hostname",
		agent_id: "002",
		hostname: "dc01",
		criticality: null,
		role: null,
		services: [],
		owner: null,
		business_unit: null,
		notes: null,
		tags: [],
		knowledge_roles: [],
		...overrides
	}
}

const DC = row({
	criticality: "Critical",
	role: "Domain controller",
	owner: "IT Infrastructure",
	business_unit: "Corporate",
	services: ["AD DS"],
	notes: "Holds the FSMO roles.",
	tags: [
		{ key: "env", value: "prod" },
		{ key: "PCI", value: "" }
	],
	knowledge_roles: [{ id: 3, role: "domain_controller", crown_jewel: true, owner: null, note: null }]
})

async function render(assets: AssetRow[], alert = { id: 42, assets: [{}, {}] }) {
	getAlertAssetContext.mockResolvedValue({ data: { success: true, message: "", assets } })
	const wrapper = mount(AlertAssetContext, { props: { alert: alert as never } })
	await flushPromises()
	return wrapper
}

beforeEach(() => {
	getAlertAssetContext.mockReset()
	navigate.mockReset()
})

describe("alertAssetContext", () => {
	it("shows each matched agent's criticality, role, tags and details", async () => {
		const wrapper = await render([DC])

		expect(getAlertAssetContext).toHaveBeenCalledWith(42, expect.any(AbortSignal))
		expect(wrapper.getComponent(CriticalityTag).props("criticality")).toBe("Critical")
		expect(wrapper.get('[data-testid="alert-asset-role"]').text()).toBe("Domain controller")
		expect(wrapper.findAll('[data-testid="alert-asset-tag"]').map(tag => tag.text())).toEqual(["env=prod", "PCI"])
		expect(wrapper.text()).toContain("Owner: IT Infrastructure · Business unit: Corporate · Services: AD DS")
		expect(wrapper.text()).toContain("Customer Knowledge: Domain controller (crown jewel)")
		expect(wrapper.get("a").attributes("href")).toBe("/agents/002")
	})

	it("says Not set for a matched agent nobody assessed, and why an asset has no context", async () => {
		const wrapper = await render([
			row({ asset_id: 1 }),
			row({ asset_id: 2, asset_name: "web-99", match: "none", agent_id: null, hostname: null }),
			row({ asset_id: 3, asset_name: "dup", match: "ambiguous", agent_id: null, hostname: null })
		])

		expect(wrapper.getComponent(CriticalityTag).text()).toBe("Not set")
		expect(wrapper.text()).toContain("No agent of this customer matches this asset")
		expect(wrapper.text()).toContain("Several of this customer's agents answer to this name")
	})

	it("shows nothing for an alert none of whose assets is an agent", async () => {
		const wrapper = await render([row({ match: "none", agent_id: null, hostname: null })])
		expect(wrapper.find('[data-testid="alert-asset-context"]').exists()).toBe(false)
	})

	it("lists five assets, then the rest on request", async () => {
		const assets = Array.from({ length: 7 }, (_, i) => row({ asset_id: i + 1, agent_id: `00${i}`, hostname: `h${i}` }))
		const wrapper = await render(assets)

		expect(wrapper.findAll('[data-testid="alert-asset-context-row"]')).toHaveLength(5)
		await wrapper.get("button").trigger("click")
		expect(wrapper.findAll('[data-testid="alert-asset-context-row"]')).toHaveLength(7)
	})

	it("opens the agent in the app on a plain click, and leaves a modified click to the browser", async () => {
		const wrapper = await render([DC])
		await wrapper.get("a").trigger("click", { button: 0 })
		expect(navigate).toHaveBeenCalledWith("002")

		navigate.mockReset()
		await wrapper.get("a").trigger("click", { button: 0, metaKey: true })
		expect(navigate).not.toHaveBeenCalled()
	})

	it("says when it couldn't read the context", async () => {
		getAlertAssetContext.mockRejectedValue({ response: { status: 500, data: { detail: "Failed" } } })
		const wrapper = mount(AlertAssetContext, { props: { alert: { id: 42, assets: [] } as never } })
		await flushPromises()

		expect(wrapper.get('[data-testid="alert-asset-context"]').text()).toContain("Failed")
	})
})
