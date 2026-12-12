/**
 * The dialog that imports an asset list (#1430): nothing is written before the review, what is imported is
 * the file and review on screen, a 409 brings a new review, and the template downloads under its name.
 */
import type { AssetImportReview } from "@/types/agents"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { NSelect, NSwitch, NUpload } from "naive-ui"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ref } from "vue"
import AssetImportModal from "../AssetImportModal.vue"

const api = vi.hoisted(() => ({
	downloadAssetListTemplate: vi.fn(),
	previewAssetImport: vi.fn(),
	importAssetList: vi.fn()
}))
const message = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))
const saveAs = vi.hoisted(() => vi.fn())
const globalCodes = vi.hoisted(() => ({ value: [] as string[] }))

vi.mock("@/api", () => ({ default: { agents: api } }))
vi.mock("file-saver", () => ({ saveAs }))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => message
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))
vi.mock("@/composables/useCustomerOptions", () => ({
	useCustomerOptions: () => ({
		options: ref([
			{ label: "Acme (ACME)", value: "ACME" },
			{ label: "Globex (GLOBEX)", value: "GLOBEX" }
		]),
		loading: ref(false),
		load: vi.fn()
	})
}))
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({
		applyGlobalCustomerPrefill: (key: string, filters: Record<string, unknown>) => {
			if (!filters[key]) filters[key] = globalCodes.value[0]
			return filters
		}
	})
}))

enableAutoUnmount(afterEach)

const ModalStub = { template: '<div><slot name="header" /><slot /><slot name="footer" /></div>' }
const FILE = new File(["hostname,criticality\r\nweb-01,High\r\n"], "assets.csv", { type: "text/csv" })

function review(changes: Partial<AssetImportReview> = {}) {
	return {
		data: {
			success: true,
			message: "",
			review: {
				customer_code: "ACME",
				rows: 3,
				empty_rows: 0,
				agents: 2,
				changing: 2,
				columns: ["hostname", "criticality"],
				ignored_columns: [],
				fields: [
					{
						field: "criticality",
						filled: 2,
						replaced: 0,
						unchanged: 0,
						kept: 0,
						from_rule: 0,
						values: [{ value: "High", agents: 2 }],
						replaced_values: []
					}
				],
				items: [],
				items_total: 0,
				lowered: [],
				lowered_total: 0,
				rules: [],
				problems: [
					{
						line: 4,
						hostname: "nowhere",
						reason: "not_found",
						message: "No agent of this customer has this host name"
					}
				],
				problems_total: 1,
				review: "token-1",
				...changes
			}
		}
	}
}

async function open(customer: string | null = "ACME") {
	const w = mount(AssetImportModal, {
		props: { customer, show: false },
		global: { stubs: { NModal: ModalStub, Modal: ModalStub } }
	})
	await w.setProps({ show: true })
	await flushPromises()
	return w
}

type Wrapper = Awaited<ReturnType<typeof open>>

const byId = (w: Wrapper, id: string) => w.find(`[data-testid="asset-import-${id}"]`)

async function click(w: Wrapper, id: string) {
	await byId(w, id).trigger("click")
	await flushPromises()
}

async function choose(w: Wrapper, file: File = FILE) {
	w.findComponent(NUpload).vm.$emit("update:file-list", [{ id: "1", name: file.name, status: "pending", file }])
	await flushPromises()
}

beforeEach(() => {
	for (const fn of [...Object.values(api), ...Object.values(message), saveAs]) fn.mockReset()
	globalCodes.value = []
	api.previewAssetImport.mockResolvedValue(review())
	api.importAssetList.mockResolvedValue({
		data: { success: true, message: "", updated: 2, problems: [], problems_total: 1, edit_id: "e1" }
	})
})

describe("assetImportModal (#1430)", () => {
	it("imports the file and review on screen, and nothing before the review", async () => {
		const w = await open()
		expect(byId(w, "next").attributes("disabled")).toBeDefined()
		await choose(w)
		await click(w, "next")

		expect(api.previewAssetImport).toHaveBeenCalledExactlyOnceWith("ACME", FILE, false, expect.any(AbortSignal))
		expect(api.importAssetList).not.toHaveBeenCalled()
		expect(byId(w, "summary").text()).toBe("2 of 2 agents will change. 1 row is left out.")
		expect(w.findAll('[data-testid="asset-import-row"]').map(row => row.text())).toEqual([
			"Criticality2 HighSet on 2"
		])
		expect(byId(w, "problem").text()).toBe("Line 4nowhereNo agent of this customer has this host name")

		await click(w, "apply")
		expect(api.importAssetList).toHaveBeenCalledExactlyOnceWith("ACME", FILE, false, "token-1")
		expect(message.success).toHaveBeenCalledWith("2 agents updated")
		expect(w.emitted("updated")).toHaveLength(1)
		expect(w.emitted("update:show")?.at(-1)).toEqual([false])
	})

	it("names every column a list can have, with no punctuation cut off from its word", async () => {
		const intro = byId(await open(), "columns")
		expect(intro.findAll("code").map(code => code.text())).toEqual([
			"hostname",
			"agent_id",
			"criticality",
			"role",
			"services",
			"owner",
			"business_unit",
			"tags"
		])
		expect(intro.text()).not.toMatch(/\s[,.:;]/)
	})

	it("starts from the page's customer, else the global filter's, else none", async () => {
		expect((await open("GLOBEX")).findComponent(NSelect).props("value")).toBe("GLOBEX")
		globalCodes.value = ["ACME"]
		expect((await open(null)).findComponent(NSelect).props("value")).toBe("ACME")
		globalCodes.value = []
		const w = await open(null)
		expect(w.findComponent(NSelect).props("value")).toBeNull()
		await choose(w)
		expect(byId(w, "next").attributes("disabled")).toBeDefined()
	})

	it("keeps an empty file from being sent", async () => {
		const w = await open()
		await choose(w, new File([], "empty.csv"))
		expect(w.text()).toContain("The file is empty")
		expect(byId(w, "next").attributes("disabled")).toBeDefined()
	})

	it("shows a new review when an agent changed since, and imports nothing meanwhile", async () => {
		api.importAssetList.mockRejectedValueOnce({ response: { status: 409, data: { detail: "changed" } } })
		api.previewAssetImport
			.mockResolvedValueOnce(review())
			.mockResolvedValueOnce(review({ changing: 1, review: "token-2" }))
		const w = await open()
		await choose(w)
		await click(w, "next")
		await click(w, "apply")

		expect(message.error).toHaveBeenCalledOnce()
		expect(api.previewAssetImport).toHaveBeenCalledTimes(2)
		expect(byId(w, "summary").text()).toContain("1 of 2 agents will change")
		await click(w, "apply")
		expect(api.importAssetList).toHaveBeenLastCalledWith("ACME", FILE, false, "token-2")
	})

	it("stays on the file when it can't be read", async () => {
		api.previewAssetImport.mockRejectedValueOnce({ response: { status: 400, data: { detail: "unreadable" } } })
		const w = await open()
		await choose(w)
		await click(w, "next")
		expect(message.error).toHaveBeenCalledOnce()
		expect(byId(w, "choose").exists()).toBe(true)
		expect(byId(w, "review").exists()).toBe(false)
	})

	it("asks again when only what's missing is to be filled in", async () => {
		const w = await open()
		await choose(w)
		await click(w, "next")
		const toggle = w
			.findAllComponents(NSwitch)
			.find(s => s.attributes("data-testid") === "asset-import-only-missing-review")
		toggle?.vm.$emit("update:value", true)
		await flushPromises()
		expect(api.previewAssetImport).toHaveBeenLastCalledWith("ACME", FILE, true, expect.any(AbortSignal))
		await click(w, "apply")
		expect(api.importAssetList).toHaveBeenLastCalledWith("ACME", FILE, true, "token-1")
	})

	it("downloads the template under the name the answer gives", async () => {
		const blob = new Blob(["hostname\r\n"])
		api.downloadAssetListTemplate.mockResolvedValue({
			data: blob,
			headers: { "content-disposition": 'attachment; filename="asset-list-ACME.csv"' }
		})
		const w = await open()
		await click(w, "template")
		expect(api.downloadAssetListTemplate).toHaveBeenCalledExactlyOnceWith("ACME")
		expect(saveAs).toHaveBeenCalledExactlyOnceWith(blob, "asset-list-ACME.csv")
	})

	it("can't import a list that changes nothing", async () => {
		api.previewAssetImport.mockResolvedValue(review({ changing: 0, fields: [], problems: [], problems_total: 0 }))
		const w = await open()
		await choose(w)
		await click(w, "next")
		expect(byId(w, "summary").text()).toBe("The list names 2 agents, and none would change.")
		expect(byId(w, "apply").attributes("disabled")).toBeDefined()
	})
})
