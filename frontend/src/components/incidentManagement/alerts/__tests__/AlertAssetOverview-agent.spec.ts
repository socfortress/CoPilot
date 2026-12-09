/**
 * An asset's pop-up works on one agent: the one the backend matched among the alert's own customer's
 * agents. It shows what the SOC recorded about it, and every tab that acts on it names it fully. Without
 * one, nothing is collected by the asset's name: another customer's host can have it.
 */
import type { AlertAssetContext } from "@/types/agents"
import type { AlertAsset } from "@/types/incidentManagement/alerts"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import CriticalityTag from "@/components/agents/assetContext/CriticalityTag.vue"
import AlertAssetOverview from "../AlertAssetOverview.vue"

const api = vi.hoisted(() => ({ getAlertAssetContext: vi.fn(), getAlertContext: vi.fn(), getAlert: vi.fn() }))

vi.mock("@/api", () => ({ default: { incidentManagement: { alerts: api } } }))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => ({ error: vi.fn(), warning: vi.fn() })
}))
vi.mock("@/composables/useNavigation", () => ({
	useNavigation: () => ({ routeAgent: (id: string) => ({ href: () => `/agents/${id}`, navigate: vi.fn() }) })
}))

/** Each child as an element that carries the props it was given. */
const child = vi.hoisted(() => (name: string, ...props: string[]) => ({
	__esModule: true,
	default: {
		name,
		props,
		template: `<div data-child="${name}">{{ JSON.stringify($props) }}</div>`
	}
}))
vi.mock("@/components/license/LicenseFeatureCheck.vue", () => child("LicenseFeatureCheck"))
vi.mock("@/components/threatIntel/AIAnalystButton.vue", () => child("AIAnalystButton"))
vi.mock("@/components/threatIntel/AIWazuhExclusionRuleButton.vue", () => child("AIWazuhExclusionRuleButton"))
vi.mock("@/components/threatIntel/AIVelociraptorArtifactRecommendationButton.vue", () => child("Recommendation", "agentId"))
vi.mock("@/components/artifacts/ArtifactsCollect.vue", () =>
	child("ArtifactsCollect", "agent", "hostname", "artifactsFilter")
)
vi.mock("@/components/agents/fileCollection/FileCollectionForm.vue", () => child("FileCollectionForm", "agent"))
vi.mock("@/components/agents/dataStore/AgentDataStore.vue", () => child("AgentDataStore", "agent"))
vi.mock("@/components/common/CodeSource.vue", () => child("CodeSource"))
vi.mock("../AlertAssetInfo.vue", () => child("AlertAssetInfo"))

enableAutoUnmount(afterEach)

// Matched by its Velociraptor client: the source's name for the host isn't the agent's.
const ASSET: AlertAsset = {
	id: 5,
	alert_linked: 42,
	alert_context_id: 7,
	asset_name: "dc01.acme.example",
	agent_id: "001",
	customer_code: "ACME",
	index_id: "evt-1",
	index_name: "wazuh-acme_0",
	velociraptor_id: "C.0011223344556677"
}

const MATCHED: AlertAssetContext = {
	asset_id: 5,
	asset_name: "dc01.acme.example",
	match: "velociraptor_id",
	agent_id: "001",
	hostname: "DC01",
	customer_code: "ACME",
	criticality: "Critical",
	role: "Domain controller",
	services: ["AD DS"],
	owner: "IT Infrastructure",
	business_unit: null,
	notes: null,
	tags: [{ key: "env", value: "prod" }],
	automatic_tags: [],
	knowledge_roles: [],
	decides_priority: true
}
const AGENT = { agent_id: "001", customer_code: "ACME", hostname: "DC01" }
/** Another asset of the same alert: never this pop-up's agent. */
const OTHER: AlertAssetContext = { ...MATCHED, asset_id: 6, agent_id: "009", hostname: "WEB01", criticality: "Low" }

function unmatched(match: "none" | "ambiguous"): AlertAssetContext {
	return { ...MATCHED, match, agent_id: null, hostname: null, customer_code: null, criticality: null, tags: [] }
}

async function render(asset: Partial<AlertAsset> = {}) {
	const wrapper = mount(AlertAssetOverview, { props: { asset: { ...ASSET, ...asset } } })
	await flushPromises()
	await vi.dynamicImportSettled()
	await flushPromises()

	const props = (name: string) => {
		const found = wrapper.find(`[data-child="${name}"]`)
		return found.exists() ? JSON.parse(found.text()) : null
	}
	async function open(tab: string) {
		await wrapper.get(`.n-tabs-tab[data-name="${tab}"]`).trigger("click")
		await vi.dynamicImportSettled()
		await flushPromises()
	}
	return { wrapper, props, open, strip: () => wrapper.get('[data-testid="asset-agent"]') }
}

const AGENT_TABS = [
	["Artifact Collection", "ArtifactsCollect"],
	["File Collection", "FileCollectionForm"],
	["Data Store", "AgentDataStore"]
] as const

beforeEach(() => {
	api.getAlertAssetContext.mockReset().mockResolvedValue({ data: { success: true, assets: [OTHER, MATCHED] } })
	api.getAlertContext.mockReset().mockResolvedValue({
		data: { success: true, alert_context: { id: 7, source: "wazuh", context: {} } }
	})
})

describe("the asset's agent in its pop-up", () => {
	it("shows the agent and what the SOC recorded about it", async () => {
		const { wrapper, strip } = await render()

		expect(api.getAlertAssetContext).toHaveBeenCalledExactlyOnceWith(42, expect.any(AbortSignal))
		expect(strip().get("a").attributes("href")).toBe("/agents/001")
		expect(strip().get("a").text()).toBe("DC01")
		expect(wrapper.getComponent(CriticalityTag).props("criticality")).toBe("Critical")
		expect(strip().get('[data-testid="alert-asset-role"]').text()).toBe("Domain controller")
		expect(strip().get('[data-testid="alert-asset-tag"]').text()).toBe("env=prod")
		expect(strip().text()).toContain("Owner: IT Infrastructure · Services: AD DS")
		// The alert's priority is the alert's page's to explain.
		expect(strip().find('[data-testid="alert-asset-decides-priority"]').exists()).toBe(false)
	})

	it("names that agent fully wherever it is acted on", async () => {
		const { props, open } = await render()

		expect(props("Recommendation")).toEqual({ agentId: "001" })
		await open("Artifact Collection")
		expect(props("ArtifactsCollect")).toEqual({
			agent: AGENT,
			hostname: "DC01",
			artifactsFilter: { hostname: "DC01" }
		})
		await open("File Collection")
		expect(props("FileCollectionForm")).toEqual({ agent: AGENT })
		await open("Data Store")
		expect(props("AgentDataStore")).toEqual({ agent: AGENT })
	})

	it.each([
		["none", "No agent of this customer matches this asset"],
		["ambiguous", "Several of this customer's agents answer to this name"]
	] as const)("collects nothing without one (%s), and says why", async (match, why) => {
		api.getAlertAssetContext.mockResolvedValue({ data: { success: true, assets: [OTHER, unmatched(match)] } })
		const { wrapper, props, open, strip } = await render({ agent_id: null, velociraptor_id: null })

		expect(strip().text()).toContain("dc01.acme.example")
		expect(strip().text()).toContain(why)
		expect(strip().find("a").exists()).toBe(false)
		expect(props("Recommendation")).toBeNull()
		expect(props("AIAnalystButton")).not.toBeNull()
		for (const [tab, component] of AGENT_TABS) {
			await open(tab)
			expect(props(component)).toBeNull()
			expect(wrapper.get(".n-tab-pane:not([style*='none']) .n-empty").text()).toContain(why)
		}
	})

	it("says when the agent couldn't be looked up, and tries again", async () => {
		api.getAlertAssetContext.mockRejectedValueOnce({ response: { status: 500, data: { detail: "Failed" } } })
		const { wrapper, props, open, strip } = await render()

		expect(strip().text()).toContain("Failed")
		await open("File Collection")
		expect(props("FileCollectionForm")).toBeNull()
		expect(wrapper.text()).toContain("Couldn't look up this asset's agent")

		await strip().get("button").trigger("click")
		await flushPromises()
		expect(strip().get("a").text()).toBe("DC01")
		expect(props("FileCollectionForm")).toEqual({ agent: AGENT })
	})
})
