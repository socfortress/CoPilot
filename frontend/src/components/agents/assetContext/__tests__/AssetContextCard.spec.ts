/**
 * The agent page's asset context (#1410): what the SOC records about the asset, edited by admins and
 * analysts, with the roles Customer Knowledge records for the host beside it, read-only.
 */
import type { AssetContext } from "@/types/agents"
import { enableAutoUnmount, flushPromises, mount, RouterLinkStub } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import AssetContextCard from "../AssetContextCard.vue"
import AssetContextForm from "../AssetContextForm.vue"
import AssetTagsEditor from "../AssetTagsEditor.vue"

const getAssetContext = vi.hoisted(() => vi.fn())
const getAssetContextOptions = vi.hoisted(() => vi.fn())
const saveAssetContext = vi.hoisted(() => vi.fn())
const clearAssetContext = vi.hoisted(() => vi.fn())
const message = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() }))
const dialog = vi.hoisted(() => ({ warning: vi.fn() }))
const auth = vi.hoisted(() => ({ granted: true, isRoleGranted: vi.fn(), isAdmin: false }))

vi.mock("@/api", () => ({
	default: { agents: { getAssetContext, getAssetContextOptions, saveAssetContext, clearAssetContext } }
}))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => message,
	useDialog: () => dialog
}))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => auth }))
vi.mock("@/stores/settings", () => ({ useSettingsStore: () => ({ dateFormat: { datetime: "YYYY-MM-DD HH:mm" } }) }))
vi.mock("@/composables/useNavigation", () => ({
	useNavigation: () => ({
		routeCustomer: (params: { code: string; tab: string }) => ({
			href: () => `/customers/${params.code}?tab=${params.tab}`,
			navigate: vi.fn()
		})
	})
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))

enableAutoUnmount(afterEach)

const AGENT = { agent_id: "002", customer_code: "ACME", hostname: "dc01" }

const EMPTY: AssetContext = {
	agent_id: "002",
	hostname: "dc01",
	customer_code: "ACME",
	criticality: null,
	critical_asset: false,
	criticality_rule: null,
	role: null,
	services: [],
	owner: null,
	business_unit: null,
	notes: null,
	tags: [],
	version: 0,
	updated_at: null,
	updated_by: null,
	knowledge_roles: [],
	automatic_tags: [],
	inventory: "full",
	inventory_checked_at: "2026-12-08T10:00:00+00:00"
}

const RECORDED: AssetContext = {
	...EMPTY,
	criticality: "Critical",
	critical_asset: true,
	role: "Domain controller",
	services: ["AD DS", "DNS"],
	owner: "IT Infrastructure",
	business_unit: "Corporate",
	notes: "Holds the FSMO roles.\nPatch on Sundays only.",
	tags: [{ id: 7, key: "env", value: "prod", created_at: null, created_by: "ana" }],
	version: 2,
	updated_at: "2026-12-01T10:00:00+00:00",
	updated_by: "ana",
	knowledge_roles: [{ id: 3, role: "domain_controller", crown_jewel: true, owner: "IT", note: null }]
}

async function render(context: AssetContext = RECORDED, props: { rule?: string } = {}) {
	getAssetContext.mockResolvedValue({ data: { success: true, message: "", asset_context: context } })
	const wrapper = mount(AssetContextCard, {
		props: { agent: { ...AGENT, criticality: context.criticality }, ...props },
		global: { stubs: { RouterLink: RouterLinkStub } }
	})
	await flushPromises()
	return wrapper
}

beforeEach(() => {
	for (const fn of [getAssetContext, getAssetContextOptions, saveAssetContext, clearAssetContext]) fn.mockReset()
	for (const fn of Object.values(message)) fn.mockReset()
	dialog.warning.mockReset()
	auth.isRoleGranted.mockReset().mockImplementation(() => auth.granted)
	auth.granted = true
	auth.isAdmin = false
	getAssetContextOptions.mockResolvedValue({
		data: {
			success: true,
			message: "",
			roles: ["Jump host"],
			services: [],
			owners: [],
			business_units: [],
			tags: [],
			automatic_tags: []
		}
	})
})

describe("assetContextCard", () => {
	it("shows what is recorded, notes with their line breaks, and who changed it", async () => {
		const wrapper = await render()

		expect(getAssetContext).toHaveBeenCalledWith("002", expect.any(AbortSignal))
		expect(wrapper.get('[data-testid="asset-context-role-value"]').text()).toBe("Domain controller")
		expect(wrapper.text()).toContain("AD DS")
		expect(wrapper.text()).toContain("IT Infrastructure")
		expect(wrapper.text()).toContain("Corporate")
		expect(wrapper.get('[data-testid="asset-context-notes-value"]').text()).toBe(
			"Holds the FSMO roles.\nPatch on Sundays only."
		)
		expect(wrapper.get('[data-testid="asset-context-updated"]').text()).toContain("by ana")
		expect(wrapper.getComponent(AssetTagsEditor).props("tags")).toEqual(RECORDED.tags)
	})

	it("shows Customer Knowledge's roles for the host, read-only, with a link to them", async () => {
		const wrapper = await render()
		const knowledge = wrapper.get('[data-testid="asset-context-knowledge"]')

		expect(knowledge.text()).toContain("Domain controller (crown jewel) · IT")
		expect(knowledge.get("a").attributes("href")).toBe("/customers/ACME?tab=Knowledge")
	})

	it("says nothing is recorded yet, and offers to add it", async () => {
		const wrapper = await render(EMPTY)

		expect(wrapper.find('[data-testid="asset-context-empty"]').exists()).toBe(true)
		expect(wrapper.get('[data-testid="asset-context-edit"]').text()).toBe("Add context")
		expect(wrapper.find('[data-testid="asset-context-clear"]').exists()).toBe(false)
	})

	it("saves an edit and shows what the backend stored", async () => {
		const wrapper = await render()
		await wrapper.get('[data-testid="asset-context-edit"]').trigger("click")
		await flushPromises()

		const form = wrapper.getComponent(AssetContextForm)
		expect(form.props("options")?.roles).toEqual(["Jump host"])
		const saved = { ...RECORDED, owner: "Directory team", version: 3 }
		form.vm.$emit("saved", saved)
		await flushPromises()

		expect(wrapper.findComponent(AssetContextForm).exists()).toBe(false)
		expect(wrapper.text()).toContain("Directory team")
	})

	it("reads the latest again when someone else saved first", async () => {
		const wrapper = await render()
		await wrapper.get('[data-testid="asset-context-edit"]').trigger("click")
		await flushPromises()

		getAssetContext.mockResolvedValue({
			data: { success: true, message: "", asset_context: { ...RECORDED, role: "Jump host", version: 3 } }
		})
		wrapper.getComponent(AssetContextForm).vm.$emit("stale")
		await flushPromises()

		expect(getAssetContext).toHaveBeenCalledTimes(2)
		expect(wrapper.get('[data-testid="asset-context-role-value"]').text()).toBe("Jump host")
	})

	it("clears only once confirmed, and keeps the criticality", async () => {
		const wrapper = await render()
		await wrapper.get('[data-testid="asset-context-clear"]').trigger("click")

		const [[confirm]] = dialog.warning.mock.calls
		expect(confirm.content).toContain("Its criticality and automatic tags stay")
		expect(clearAssetContext).not.toHaveBeenCalled()

		clearAssetContext.mockResolvedValue({
			data: { success: true, message: "", asset_context: { ...EMPTY, criticality: "Critical", version: 3 } }
		})
		confirm.onPositiveClick()
		await flushPromises()

		expect(clearAssetContext).toHaveBeenCalledWith("002")
		expect(wrapper.find('[data-testid="asset-context-empty"]').exists()).toBe(true)
	})

	it("names the rule that set the criticality, with a link to the rules for admins (#1434)", async () => {
		expect((await render()).find('[data-testid="asset-context-rule"]').exists()).toBe(false)

		const analyst = (await render(RECORDED, { rule: "Domain controllers" })).get(
			'[data-testid="asset-context-rule"]'
		)
		expect(analyst.text()).toBe(
			"The rule “Domain controllers” sets this agent to Critical because of its tags. A level you pick yourself stays."
		)
		expect(analyst.findComponent(RouterLinkStub).exists()).toBe(false)

		auth.isAdmin = true
		const wrapper = await render(RECORDED, { rule: "Domain controllers" })
		const link = wrapper.getComponent(RouterLinkStub)
		expect(link.text()).toBe("“Domain controllers”")
		expect(link.props("to")).toEqual({ name: "CriticalityRules" })

		// Clearing the tags can change what the rule went by.
		await wrapper.get('[data-testid="asset-context-clear"]').trigger("click")
		expect(dialog.warning.mock.calls[0]?.[0].content).toContain("can change without these tags")
	})

	it("tells the page the criticality each time it reads it: a tag can change it (#1434)", async () => {
		const wrapper = await render(EMPTY)
		const tagged: AssetContext = {
			...EMPTY,
			criticality: "Critical",
			critical_asset: true,
			criticality_rule: "PCI",
			tags: [{ id: 8, key: "pci", value: "", created_at: null, created_by: "ana" }]
		}
		wrapper.getComponent(AssetTagsEditor).vm.$emit("changed", tagged)
		await flushPromises()

		expect(wrapper.emitted("criticality")).toEqual([[EMPTY], [tagged]])
	})

	it("offers no edit to someone who may only read", async () => {
		auth.granted = false
		const wrapper = await render()

		expect(wrapper.find('[data-testid="asset-context-edit"]').exists()).toBe(false)
		expect(wrapper.find('[data-testid="asset-context-clear"]').exists()).toBe(false)
		expect(wrapper.getComponent(AssetTagsEditor).props("editable")).toBe(false)
		expect(getAssetContextOptions).not.toHaveBeenCalled()
	})

	it("shows the automatic tags with what each is based on, also while nothing is recorded (#1434)", async () => {
		const evidence = "PostgreSQL 17.12: postgresql-x64-17<b> is running and listens on port 5432"
		const wrapper = await render({
			...EMPTY,
			automatic_tags: [
				{ key: "database", value: "PostgreSQL", evidence, found_at: null, missing_days: 0 },
				{ key: "web-server", value: "IIS", evidence: "IIS: W3SVC was running", found_at: null, missing_days: 2 }
			]
		})

		expect(wrapper.find('[data-testid="asset-context-empty"]').exists()).toBe(true)
		expect(wrapper.findAll('[data-testid="automatic-tag"]').map(tag => tag.text())).toEqual([
			"database=PostgreSQL",
			"web-server=IIS · not found now"
		])
		expect(wrapper.get('[data-testid="automatic-tag"] i').attributes("aria-label")).toBe("Automatic tag")
		expect(wrapper.get('[data-testid="automatic-tag-evidence"]').text()).toBe(evidence)
		expect(wrapper.get('[data-testid="asset-context-inventory"]').text()).toMatch(/^Last checked 2026-12-08/)
		// Nobody edits them: the tags editor only has the tags people added.
		expect(wrapper.getComponent(AssetTagsEditor).props("tags")).toEqual([])
	})

	it("says none was found only once the agent was fully checked", async () => {
		const note = async (context: Partial<AssetContext>) => {
			const wrapper = await render({ ...EMPTY, ...context })
			const found = wrapper.find('[data-testid="asset-context-inventory"]')
			return found.exists() ? found.text() : null
		}

		expect(await note({ inventory: "full" })).toContain("None of the software CoPilot looks for is running here.")
		expect(await note({ inventory: "no_services" })).toMatch(/^No services reported\..*Wazuh 4\.14/)
		expect(await note({ inventory: "none" })).toMatch(/^No inventory\./)
		expect(await note({ inventory: "ambiguous" })).toMatch(/^Ambiguous inventory\./)
		expect(await note({ inventory: "unchecked", inventory_checked_at: null })).toMatch(/^Not checked\..*minutes\.$/)
		// An agent without a customer gets no automatic tags.
		expect(await note({ inventory: null })).toBeNull()
	})

	it("says why it couldn't read the context, and tries again", async () => {
		getAssetContext.mockRejectedValueOnce({ response: { status: 500, data: { detail: "Failed" } } })
		const wrapper = mount(AssetContextCard, { props: { agent: AGENT } })
		await flushPromises()

		expect(wrapper.get('[data-testid="asset-context-failure"]').text()).toContain("Failed")
		getAssetContext.mockResolvedValue({ data: { success: true, message: "", asset_context: RECORDED } })
		await wrapper.get('[data-testid="asset-context-failure"] button').trigger("click")
		await flushPromises()

		expect(wrapper.find('[data-testid="asset-context-failure"]').exists()).toBe(false)
		expect(wrapper.get('[data-testid="asset-context-role-value"]').text()).toBe("Domain controller")
	})
})
