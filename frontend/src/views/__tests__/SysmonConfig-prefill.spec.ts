import type { VueWrapper } from "@vue/test-utils"
import type { SysmonInstallDir } from "@/types/sysmon-config"
import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import SysmonInstallDirLine from "@/components/sysmon/SysmonInstallDir.vue"
import SysmonConfig from "../agents/SysmonConfig.vue"

const sysmonConfig = vi.hoisted(() => ({
	getAll: vi.fn(),
	getDefaultConfig: vi.fn(),
	getConfigContent: vi.fn(),
	uploadConfigFile: vi.fn(),
	deployConfig: vi.fn(),
	saveDefaultConfig: vi.fn(),
	getDefaultSyncStatus: vi.fn(),
	syncDefaultConfig: vi.fn(),
	getInstallDir: vi.fn(),
	setInstallDir: vi.fn()
}))
const customers = vi.hoisted(() => ({ getCustomers: vi.fn() }))
const message = vi.hoisted(() => ({ info: vi.fn(), warning: vi.fn(), error: vi.fn(), success: vi.fn() }))
const dialog = vi.hoisted(() => ({ warning: vi.fn() }))

vi.mock("@/api", () => ({ default: { sysmonConfig, customers } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ isAdmin: true }) }))
vi.mock("@/stores/settings", () => ({ useSettingsStore: () => ({ dateFormat: { datetime: "YYYY-MM-DD HH:mm" } }) }))
vi.mock("@/composables/useNavigation", () => ({
	useNavigation: () => ({ routeCustomer: () => ({ navigate: () => {} }) })
}))
vi.mock("naive-ui", async importOriginal => ({
	...(await importOriginal<typeof import("naive-ui")>()),
	useMessage: () => message,
	useDialog: () => dialog,
	// "Add new Configuration" picks the customer straight away.
	NDropdown: defineComponent({
		emits: ["select"],
		setup:
			(_, { emit, slots }) =>
			() =>
				h("div", { "data-testid": "new-config", onClick: () => emit("select", "Y") }, slots.default?.())
	})
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: defineComponent({ setup: () => () => h("i") }) }))
vi.mock("@/components/common/SegmentedPage.vue", () => ({
	default: defineComponent({
		setup:
			(_, { slots }) =>
			() =>
				h("div", [slots["sidebar-content"]?.(), slots["main-toolbar"]?.(), slots["main-content"]?.()])
	})
}))
vi.mock("@/components/common/XMLEditor.vue", () => ({
	default: defineComponent({
		props: { modelValue: { type: String, default: "" } },
		setup: (props, { expose }) => {
			expose({ canUndo: () => false, canRedo: () => false, undo: () => {}, redo: () => {} })
			return () => h("pre", { "data-testid": "editor" }, props.modelValue)
		}
	})
}))

const ACME_PATH = "C:\\Program Files\\acme\\chainsaw\\chainsaw.exe"
const chainsaw = (name: string) =>
	`"C:\\Program Files\\${name}\\chainsaw\\chainsaw.exe"  hunt C:\\Windows\\System32\\winevt`

function folder(name: string | null, source: SysmonInstallDir["source"]): SysmonInstallDir {
	return {
		customer_code: "Y",
		install_dir: name,
		source,
		customer_value: source === "customer" ? name : null,
		deployment_value: source === "deployment" ? name : null,
		warnings: []
	}
}

function rendered(name: string, source: SysmonInstallDir["source"]) {
	return {
		present: true,
		config_content: chainsaw(name),
		rendered_for: "Y",
		install_dir: name,
		install_dir_source: source,
		install_dir_warnings: [],
		placeholders: 2
	}
}

async function addNewConfiguration(defaultConfig: object) {
	sysmonConfig.getDefaultConfig.mockResolvedValue({ data: { success: true, message: "", ...defaultConfig } })
	const wrapper = mount(SysmonConfig)
	await flushPromises()
	await wrapper.get("[data-testid=new-config]").trigger("click")
	await flushPromises()
	return wrapper
}

/** "Add new Configuration" names an install folder only when the default's placeholder was filled in with it. */
describe("pre-filling a new Sysmon configuration", () => {
	beforeEach(() => {
		vi.clearAllMocks()
		for (const notice of [message.info, message.warning]) notice.mockReturnValue({ destroy: vi.fn() })
		sysmonConfig.getAll.mockResolvedValue({ data: { success: true, customer_codes: [] } })
		sysmonConfig.getDefaultSyncStatus.mockRejectedValue(new Error("not under test"))
		customers.getCustomers.mockResolvedValue({
			data: { success: true, customers: [{ customer_code: "Y", customer_name: "Y Corp" }] }
		})
		sysmonConfig.getInstallDir.mockResolvedValue({
			data: { success: true, message: "", install_dir: folder("Y", "customer_code") }
		})
	})

	it("says which install folder the placeholder was filled in with", async () => {
		const wrapper = await addNewConfiguration({
			present: true,
			config_content: "C:\\Program Files\\Y\\chainsaw\\chainsaw.exe",
			rendered_for: "Y",
			placeholders: 2
		})
		expect(sysmonConfig.getDefaultConfig).toHaveBeenCalledWith("Y", expect.anything())
		expect(wrapper.get("[data-testid=editor]").text()).toBe("C:\\Program Files\\Y\\chainsaw\\chainsaw.exe")
		expect(message.info).toHaveBeenCalledWith(
			expect.stringContaining('Install-folder paths use "Y"'),
			expect.anything()
		)
		expect(message.warning).not.toHaveBeenCalled()
	})

	it("warns, and names no install folder, when the default has no placeholder", async () => {
		const wrapper = await addNewConfiguration({
			present: true,
			config_content: ACME_PATH,
			rendered_for: null,
			placeholders: 0
		})
		expect(wrapper.get("[data-testid=editor]").text()).toBe(ACME_PATH)
		expect(message.info).not.toHaveBeenCalled()
		const [[notice, options]] = message.warning.mock.calls
		expect(notice).toContain("has no __INSTALLDIRNAME__ placeholder")
		expect(notice).toContain("Check them before uploading")
		expect(notice).not.toContain("Install-folder paths use")
		expect(options).toMatchObject({ duration: 0, closable: true })
	})

	it("warns that the placeholder is still in when the code is no folder name", async () => {
		const template = "C:\\Program Files\\__INSTALLDIRNAME__\\chainsaw\\chainsaw.exe"
		const wrapper = await addNewConfiguration({
			present: true,
			config_content: template,
			rendered_for: null,
			placeholders: 1
		})
		expect(wrapper.get("[data-testid=editor]").text()).toBe(template)
		expect(message.info).not.toHaveBeenCalled()
		const [[notice]] = message.warning.mock.calls
		expect(notice).toContain("cannot be used as an install folder name")
		expect(notice).not.toContain("has no __INSTALLDIRNAME__ placeholder")
	})

	it("opens the empty skeleton when no default is set", async () => {
		const wrapper = await addNewConfiguration({
			present: false,
			config_content: null,
			rendered_for: null,
			placeholders: 0
		})
		expect(wrapper.get("[data-testid=editor]").text()).toContain("<EventFiltering>")
		expect(message.info).toHaveBeenCalledWith(
			expect.stringContaining("No default Sysmon config is set on this CoPilot"),
			expect.anything()
		)
		expect(message.warning).not.toHaveBeenCalled()
	})

	it("names the install folder it put in and where it comes from", async () => {
		await addNewConfiguration(rendered("msp-edr", "deployment"))
		expect(message.info).toHaveBeenCalledWith(
			expect.stringContaining(
				`Install-folder paths use "msp-edr", this CoPilot's install folder (SYSMON_INSTALL_DIR_NAME).`
			),
			expect.objectContaining({ duration: 0 })
		)
	})

	it("turns back the folder it was pre-filled with when saved as the default", async () => {
		const wrapper = await addNewConfiguration(rendered("zeta-edr", "customer"))
		await wrapper.get("[data-testid=save-as-default]").trigger("click")
		const [[options]] = dialog.warning.mock.calls
		expect(options.content).toContain(
			`Install-folder paths for "zeta-edr" are turned back into the __INSTALLDIRNAME__ placeholder.`
		)
		sysmonConfig.saveDefaultConfig.mockResolvedValue({
			data: { success: true, message: "Saved.", placeholders: 2, restored: 2 }
		})
		options.onPositiveClick()
		await flushPromises()
		expect(sysmonConfig.saveDefaultConfig).toHaveBeenCalledWith(chainsaw("zeta-edr"), "Y", "zeta-edr")
	})

	it("fills a new configuration in again when its install folder changes before it is edited", async () => {
		const wrapper = await addNewConfiguration(rendered("Y", "customer_code"))
		sysmonConfig.getDefaultConfig.mockResolvedValue({
			data: { success: true, message: "", ...rendered("zeta-edr", "customer") }
		})
		await wrapper.getComponent(SysmonInstallDirLine).vm.$emit("changed", folder("zeta-edr", "customer"))
		await flushPromises()
		expect(sysmonConfig.getDefaultConfig).toHaveBeenCalledTimes(2)
		expect(wrapper.get("[data-testid=editor]").text()).toBe(chainsaw("zeta-edr"))
		expect(message.info).toHaveBeenLastCalledWith(
			expect.stringContaining(`Install-folder paths use "zeta-edr", this customer's own install folder.`),
			expect.anything()
		)
	})

	it("keeps an edited configuration's paths when its install folder changes, and says so", async () => {
		const wrapper = await addNewConfiguration(rendered("Y", "customer_code"))
		await (wrapper.getComponent("[data-testid=editor]") as VueWrapper).vm.$emit(
			"update:modelValue",
			`${chainsaw("Y")}\n<!-- edited -->`
		)
		await wrapper.getComponent(SysmonInstallDirLine).vm.$emit("changed", folder("zeta-edr", "customer"))
		await flushPromises()
		expect(sysmonConfig.getDefaultConfig).toHaveBeenCalledTimes(1)
		expect(wrapper.get("[data-testid=editor]").text()).toContain("<!-- edited -->")
		expect(message.warning).toHaveBeenCalledWith(
			expect.stringContaining(`The editor's install-folder paths still use "Y"`),
			expect.anything()
		)
	})

	it("leaves a stored config alone when its customer's install folder changes", async () => {
		sysmonConfig.getAll.mockResolvedValue({ data: { success: true, customer_codes: ["Y"] } })
		sysmonConfig.getConfigContent.mockResolvedValue({
			data: { success: true, customer_code: "Y", config_content: chainsaw("Y") }
		})
		const wrapper = mount(SysmonConfig)
		await flushPromises()
		await wrapper.get(".font-mono").element.parentElement?.dispatchEvent(new Event("click"))
		await flushPromises()
		await wrapper.getComponent(SysmonInstallDirLine).vm.$emit("changed", folder("zeta-edr", "customer"))
		await flushPromises()
		expect(sysmonConfig.getDefaultConfig).not.toHaveBeenCalled()
		expect(wrapper.get("[data-testid=editor]").text()).toBe(chainsaw("Y"))
		expect(message.warning).not.toHaveBeenCalled()
	})
})
