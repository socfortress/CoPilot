/**
 * The install folder above a customer's Sysmon config (#1444): which folder __INSTALLDIRNAME__ stands for, where it
 * comes from, and changing the customer's own.
 */
import type { SysmonInstallDir } from "@/types/sysmon-config"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import SysmonInstallDirLine from "../SysmonInstallDir.vue"

const sysmonConfig = vi.hoisted(() => ({ getInstallDir: vi.fn(), setInstallDir: vi.fn() }))
const message = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() }))

vi.mock("@/api", () => ({ default: { sysmonConfig } }))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => message
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))

enableAutoUnmount(afterEach)

function folder(overrides: Partial<SysmonInstallDir> = {}): SysmonInstallDir {
	return {
		customer_code: "acme",
		install_dir: "msp-edr",
		source: "deployment",
		customer_value: null,
		deployment_value: "msp-edr",
		warnings: [],
		...overrides
	}
}

function answer(value: SysmonInstallDir, extra: object = {}) {
	return { data: { success: true, message: "", install_dir: value, ...extra } }
}

async function open(customerCode = "acme") {
	const wrapper = mount(SysmonInstallDirLine, { props: { customerCode } })
	await flushPromises()
	return wrapper
}

describe("a customer's install folder", () => {
	beforeEach(() => {
		vi.clearAllMocks()
		sysmonConfig.getInstallDir.mockResolvedValue(answer(folder()))
	})

	it("shows the folder and where it comes from", async () => {
		const wrapper = await open()
		expect(sysmonConfig.getInstallDir).toHaveBeenCalledWith("acme", expect.any(AbortSignal))
		expect(wrapper.get("[data-testid=install-dir-name]").text()).toBe("msp-edr")
		expect(wrapper.get("[data-testid=install-dir-source]").text()).toBe("(this CoPilot's, SYSMON_INSTALL_DIR_NAME)")
		expect(wrapper.find("[data-testid=install-dir-form]").exists()).toBe(false)
	})

	it("says when none is usable, and shows why a folder that is set was ignored", async () => {
		sysmonConfig.getInstallDir.mockResolvedValue(
			answer(
				folder({
					customer_code: "acme corp",
					install_dir: null,
					source: null,
					deployment_value: null,
					warnings: [
						"SYSMON_INSTALL_DIR_NAME is set, but is not a folder name the Windows installer accepts."
					]
				})
			)
		)
		const wrapper = await open("acme corp")
		expect(wrapper.get("[data-testid=install-dir-name]").text()).toBe(
			"none, so the __INSTALLDIRNAME__ placeholder stays in"
		)
		expect(wrapper.find("[data-testid=install-dir-source]").exists()).toBe(false)
		expect(wrapper.get("[data-testid=install-dir-warning]").text()).toContain("SYSMON_INSTALL_DIR_NAME is set, but")
	})

	it("says when it could not be read, and still offers Change", async () => {
		sysmonConfig.getInstallDir.mockRejectedValue(new Error("network"))
		const wrapper = await open()
		expect(wrapper.get("[data-testid=install-dir-name]").text()).toBe("could not be read")
		expect(wrapper.find("[data-testid=install-dir-change]").exists()).toBe(true)
	})

	it("keeps only the answer for the customer now shown", async () => {
		let first: (value: unknown) => void = () => {}
		sysmonConfig.getInstallDir.mockReturnValueOnce(new Promise(resolve => (first = resolve)))
		sysmonConfig.getInstallDir.mockResolvedValueOnce(answer(folder({ customer_code: "beta", install_dir: "beta" })))
		const wrapper = mount(SysmonInstallDirLine, { props: { customerCode: "acme" } })
		await wrapper.setProps({ customerCode: "beta" })
		await flushPromises()
		first(answer(folder({ install_dir: "acme-late" })))
		await flushPromises()
		expect(wrapper.get("[data-testid=install-dir-name]").text()).toBe("beta")
		const [[, signal]] = sysmonConfig.getInstallDir.mock.calls
		expect((signal as AbortSignal).aborted).toBe(true)
	})

	it("sets the customer's own, trimmed, and says what changed", async () => {
		const wrapper = await open()
		await wrapper.get("[data-testid=install-dir-change]").trigger("click")
		expect(wrapper.get("[data-testid=install-dir-empty]").text()).toBe(
			`Empty: this CoPilot's install folder, "msp-edr" (SYSMON_INSTALL_DIR_NAME).`
		)
		const set = folder({ install_dir: "zeta-edr", source: "customer", customer_value: "zeta-edr" })
		sysmonConfig.setInstallDir.mockResolvedValue(answer(set, { changed: true, message: "Saved." }))
		await wrapper.get("[data-testid=install-dir-input] input").setValue("  zeta-edr ")
		await wrapper.get("[data-testid=install-dir-save]").trigger("click")
		await flushPromises()
		expect(sysmonConfig.setInstallDir).toHaveBeenCalledWith("acme", "zeta-edr")
		expect(wrapper.emitted("changed")).toEqual([[set]])
		expect(message.success).toHaveBeenCalledWith("Saved.", expect.anything())
		expect(wrapper.get("[data-testid=install-dir-name]").text()).toBe("zeta-edr")
		expect(wrapper.get("[data-testid=install-dir-source]").text()).toBe("(this customer's own)")
		expect(wrapper.find("[data-testid=install-dir-form]").exists()).toBe(false)
	})

	it("starts from the customer's own, and clears it with an empty value", async () => {
		sysmonConfig.getInstallDir.mockResolvedValue(
			answer(folder({ install_dir: "zeta-edr", source: "customer", customer_value: "zeta-edr" }))
		)
		const wrapper = await open()
		await wrapper.get("[data-testid=install-dir-change]").trigger("click")
		const input = wrapper.get("[data-testid=install-dir-input] input")
		expect((input.element as HTMLInputElement).value).toBe("zeta-edr")
		sysmonConfig.setInstallDir.mockResolvedValue(answer(folder(), { changed: true, message: "Cleared." }))
		await input.setValue("")
		await wrapper.get("[data-testid=install-dir-save]").trigger("click")
		await flushPromises()
		expect(sysmonConfig.setInstallDir).toHaveBeenCalledWith("acme", null)
		expect(wrapper.get("[data-testid=install-dir-name]").text()).toBe("msp-edr")
	})

	it("refuses a name the installer would refuse before asking", async () => {
		const wrapper = await open()
		await wrapper.get("[data-testid=install-dir-change]").trigger("click")
		await wrapper.get("[data-testid=install-dir-input] input").setValue("msp edr")
		expect(wrapper.get("[data-testid=install-dir-problem]").text()).toContain("The installer takes letters, digits")
		expect(wrapper.get("[data-testid=install-dir-save]").attributes("disabled")).toBeDefined()
		await wrapper.get("[data-testid=install-dir-input] input").trigger("keyup", { key: "Enter" })
		await flushPromises()
		expect(sysmonConfig.setInstallDir).not.toHaveBeenCalled()
	})

	it("emits nothing when the save changed nothing", async () => {
		const wrapper = await open()
		await wrapper.get("[data-testid=install-dir-change]").trigger("click")
		sysmonConfig.setInstallDir.mockResolvedValue(answer(folder(), { changed: false, message: "Nothing changed." }))
		await wrapper.get("[data-testid=install-dir-save]").trigger("click")
		await flushPromises()
		expect(wrapper.emitted("changed")).toBeUndefined()
		expect(message.info).toHaveBeenCalledWith("Nothing changed.", expect.anything())
	})

	it("shows CoPilot's refusal and keeps the form open", async () => {
		const wrapper = await open()
		await wrapper.get("[data-testid=install-dir-change]").trigger("click")
		sysmonConfig.setInstallDir.mockRejectedValue({
			response: {
				status: 400,
				data: {
					success: false,
					message: "install_dir_name must be a folder name the Windows installer accepts."
				}
			}
		})
		await wrapper.get("[data-testid=install-dir-input] input").setValue("zeta-edr")
		await wrapper.get("[data-testid=install-dir-save]").trigger("click")
		await flushPromises()
		expect(message.error).toHaveBeenCalled()
		expect(wrapper.find("[data-testid=install-dir-form]").exists()).toBe(true)
		expect(wrapper.emitted("changed")).toBeUndefined()
	})
})
