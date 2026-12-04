/** An agent's tags (#1410): added as a label or key=value, removed one at a time, refused before sending. */
import type { AssetContext, AssetTagOut } from "@/types/agents"
import { flushPromises, mount } from "@vue/test-utils"
import { NSelect, NTag } from "naive-ui"
import { beforeEach, describe, expect, it, vi } from "vitest"
import AssetTagsEditor from "../AssetTagsEditor.vue"

const addAssetTag = vi.hoisted(() => vi.fn())
const removeAssetTag = vi.hoisted(() => vi.fn())
const message = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn() }))

vi.mock("@/api", () => ({ default: { agents: { addAssetTag, removeAssetTag } } }))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => message
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))

const TAGS: AssetTagOut[] = [
	{ id: 1, key: "env", value: "prod", created_at: null, created_by: "ana" },
	{ id: 2, key: "PCI", value: "", created_at: null, created_by: "ana" }
]
const SAVED = { tags: TAGS } as AssetContext

function render(editable = true, tags = TAGS) {
	return mount(AssetTagsEditor, {
		props: { agentId: "002", tags, editable, suggestions: ["env=prod", "env=dev", "PCI", "owner"] }
	})
}

async function openInput(wrapper: ReturnType<typeof render>) {
	await wrapper.get('[data-testid="asset-tag-add"]').trigger("click")
	await flushPromises()
	return wrapper.getComponent(NSelect)
}

beforeEach(() => {
	addAssetTag.mockReset()
	removeAssetTag.mockReset()
	for (const fn of Object.values(message)) fn.mockReset()
})

describe("assetTagsEditor", () => {
	it("shows labels and key=value tags", () => {
		const wrapper = render()
		expect(wrapper.findAll('[data-testid="asset-tag"]').map(tag => tag.text().replace(/\s+/g, ""))).toEqual([
			"env=prod",
			"PCI"
		])
	})

	it("suggests only the tags the agent doesn't have yet", async () => {
		const select = await openInput(render())
		expect((select.props("options") ?? []).map(option => option.value)).toEqual(["env=dev", "owner"])
	})

	it("adds key=value as a key and a value", async () => {
		addAssetTag.mockResolvedValue({ data: { success: true, message: "", asset_context: SAVED } })
		const wrapper = render()
		const select = await openInput(wrapper)
		select.vm.$emit("update:value", "env = dev")
		await flushPromises()

		expect(addAssetTag).toHaveBeenCalledWith("002", { key: "env", value: "dev" })
		expect(wrapper.emitted("changed")).toEqual([[SAVED]])
		expect(wrapper.findComponent(NSelect).exists()).toBe(false)
	})

	it("refuses a tag the agent already has without asking the backend", async () => {
		const wrapper = render()
		const select = await openInput(wrapper)
		select.vm.$emit("update:value", "ENV=Prod")
		await flushPromises()

		expect(addAssetTag).not.toHaveBeenCalled()
		expect(message.warning).toHaveBeenCalledWith("This tag is already on the agent")
	})

	it("removes a tag by its id", async () => {
		removeAssetTag.mockResolvedValue({ data: { success: true, message: "", asset_context: SAVED } })
		const wrapper = render()
		wrapper.findAllComponents(NTag)[1]?.vm.$emit("close")
		await flushPromises()

		expect(removeAssetTag).toHaveBeenCalledWith("002", 2)
		expect(wrapper.emitted("changed")).toEqual([[SAVED]])
	})

	it("shows the tags without controls to someone who may only read", () => {
		const wrapper = render(false)
		expect(wrapper.find('[data-testid="asset-tag-add"]').exists()).toBe(false)
		expect(wrapper.findAllComponents(NTag).every(tag => tag.props("closable") === false)).toBe(true)
		expect(render(false, []).text()).toBe("-")
	})
})
