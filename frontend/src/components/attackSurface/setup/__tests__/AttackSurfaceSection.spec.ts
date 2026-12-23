import type { VueWrapper } from "@vue/test-utils"
/**
 * The customer's Attack Surface section (#1468): setup only. An admin switches scanning on only after ticking
 * that the end customer approved it (the approval text's version sent with the save), and adds seeds and
 * exclusions; an analyst reads it all and changes nothing; a CoPilot without a runner says what it needs.
 */
import type { AttackSurfaceSettingsResponse } from "@/types/attack-surface"
import { flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { createMemoryHistory, createRouter } from "vue-router"
import { routes } from "@/router/routes"
import { useAuthStore } from "@/stores/auth"
import { AuthUserRole } from "@/types/auth"
import { APPROVAL_TEXT, exclusion, seed, settings, settingsResponse, unsavedResponse } from "../../__tests__/fixtures"
import AttackSurfaceSection from "../AttackSurfaceSection.vue"

const api = vi.hoisted(() => ({
	getSettings: vi.fn(),
	saveSettings: vi.fn(),
	getSeeds: vi.fn(),
	addSeed: vi.fn(),
	getSuggestions: vi.fn(),
	importSeeds: vi.fn(),
	checkSeed: vi.fn(),
	deleteSeed: vi.fn(),
	getExclusions: vi.fn(),
	addExclusion: vi.fn(),
	deleteExclusion: vi.fn()
}))
vi.mock("@/api", () => ({ default: { attackSurface: api } }))

// The section's modals, rendered in place while shown.
const ModalStub = defineComponent({
	props: { show: Boolean },
	setup(props, { slots }) {
		return () => (props.show ? h("div", { "data-testid": "modal" }, [slots.default?.(), slots.footer?.()]) : null)
	}
})

let wrapper: VueWrapper | null = null

function current(): VueWrapper {
	if (!wrapper) throw new Error("render() first")
	return wrapper
}

async function render() {
	const router = createRouter({ history: createMemoryHistory(), routes })
	await router.push("/")
	await router.isReady()
	wrapper = mount(
		defineComponent({ setup: () => () => h(NMessageProvider, null, () => h(AttackSurfaceSection, { customerCode: "ACME" })) }),
		{ global: { plugins: [router], stubs: { NModal: ModalStub, Modal: ModalStub } }, attachTo: document.body }
	)
	await flushPromises()
	return router
}

function signInAs(role: AuthUserRole) {
	useAuthStore().user = { access_token: "t", username: "someone", email: "", role }
}

function answered(response: AttackSurfaceSettingsResponse) {
	api.getSettings.mockResolvedValue({ data: response })
}

async function type(testid: string, value: string) {
	await current().find(`[data-testid=${testid}] input, [data-testid=${testid}] textarea`).setValue(value)
}

beforeEach(() => {
	Element.prototype.scrollTo ??= () => {}
	window.matchMedia ??= (query: string) =>
		({
			matches: false,
			media: query,
			onchange: null,
			addListener: () => {},
			removeListener: () => {},
			addEventListener: () => {},
			removeEventListener: () => {},
			dispatchEvent: () => false
		}) as MediaQueryList
	setActivePinia(createPinia())
	signInAs(AuthUserRole.Admin)
	for (const fn of Object.values(api)) fn.mockReset()
	answered(unsavedResponse())
	api.getSeeds.mockResolvedValue({
		data: { success: true, message: "", seeds: [seed(), seed({ id: 2, kind: "range", value: "192.0.2.0/28" })], limit: 500, lookups_enabled: false }
	})
	api.getExclusions.mockResolvedValue({ data: { success: true, message: "", exclusions: [exclusion()], limit: 500 } })
})

afterEach(() => {
	wrapper?.unmount()
	wrapper = null
	document.body.innerHTML = ""
})

describe("the Attack Surface section", () => {
	it("switches scanning on only once the end customer's approval is ticked, and sends that text's version", async () => {
		const saved = settingsResponse({ settings: settings({ version: 1, extra_ports: [] }) })
		api.saveSettings.mockResolvedValue({ data: { ...saved, message: "Scan settings saved" } })
		await render()
		expect(api.getSettings).toHaveBeenCalledWith("ACME")
		expect(current().find("[data-testid=attack-surface-settings-state]").text()).toBe("Not set up")

		await current().find("[data-testid=attack-surface-switch-on]").trigger("click")
		await flushPromises()
		expect(current().find("[data-testid=attack-surface-approval-text]").text()).toBe(APPROVAL_TEXT)
		expect(current().find("[data-testid=attack-surface-approval]").text()).toContain("Daily: every day from 01:00 for 6 hours")
		const submit = current().find("[data-testid=attack-surface-approval-submit]")
		expect(submit.attributes("disabled")).toBeDefined()
		await submit.trigger("click")
		expect(api.saveSettings).not.toHaveBeenCalled()

		await current().find("[data-testid=attack-surface-approval-confirm]").trigger("click")
		expect(current().find("[data-testid=attack-surface-approval-submit]").attributes("disabled")).toBeUndefined()
		await current().find("[data-testid=attack-surface-approval-submit]").trigger("click")
		await flushPromises()
		expect(api.saveSettings).toHaveBeenCalledWith(
			"ACME",
			expect.objectContaining({ expected_version: 0, enabled: true, acknowledge_text_version: 1, extra_ports: [] })
		)
		expect(current().find("[data-testid=attack-surface-approval]").exists()).toBe(false)
		expect(current().find("[data-testid=attack-surface-settings-state]").text()).toBe("On")
		// The date in the browser's time zone.
		expect(current().find("[data-testid=attack-surface-acknowledged]").text()).toMatch(
			/^The end customer's approval was confirmed by admin on \d{2}\/\d{2}\/2026\.$/
		)
	})

	it("says that switching off stops a scan under way, and switches off once confirmed", async () => {
		answered(settingsResponse())
		api.saveSettings.mockResolvedValue({
			data: settingsResponse({ settings: settings({ enabled: false }), blocked_by: ["customer_off"] })
		})
		await render()
		await current().find("[data-testid=attack-surface-switch-off]").trigger("click")
		await flushPromises()
		const confirm = document.body.querySelector(".n-popconfirm")
		expect(confirm?.textContent?.replace(/\s+/g, " ")).toContain(
			"No new scan of this customer starts, and one under way stops within a minute."
		)
		confirm?.querySelector<HTMLButtonElement>(".n-button--primary-type")?.click()
		await flushPromises()
		expect(api.saveSettings).toHaveBeenCalledWith(
			"ACME",
			expect.objectContaining({ expected_version: 3, enabled: false })
		)
		expect(current().find("[data-testid=attack-surface-settings-state]").text()).toBe("Off")
	})

	it("adds a seed and an exclusion, an exclusion only with a reason", async () => {
		answered(settingsResponse())
		api.addSeed.mockResolvedValue({ data: { success: true, message: "Seed added", seed: seed({ id: 3 }) } })
		api.addExclusion.mockResolvedValue({ data: { success: true, message: "Excluded", exclusion: exclusion({ id: 2 }) } })
		await render()

		await type("attack-surface-seed-value", "  shop.example.org ")
		await current().find("[data-testid=attack-surface-seeds] form").trigger("submit")
		await flushPromises()
		expect(api.addSeed).toHaveBeenCalledTimes(1)
		expect(api.addSeed).toHaveBeenCalledWith("ACME", { kind: "domain", value: "shop.example.org", note: null })

		await type("attack-surface-exclusion-target", "192.0.2.14")
		expect(current().find("[data-testid=attack-surface-exclusion-add]").attributes("disabled")).toBeDefined()
		await type("attack-surface-exclusion-reason", "A printer")
		expect(current().find("[data-testid=attack-surface-exclusion-add]").attributes("disabled")).toBeUndefined()
		await current().find("[data-testid=attack-surface-exclusions] form").trigger("submit")
		await flushPromises()
		expect(api.addExclusion).toHaveBeenCalledWith("ACME", { kind: "range", target: "192.0.2.14", reason: "A printer", expires_at: null })
	})

	it("lets an analyst read the setup and change nothing", async () => {
		signInAs(AuthUserRole.Analyst)
		answered(settingsResponse())
		await render()
		expect(current().text()).toContain("Only administrators can change this setup.")
		for (const testid of [
			"attack-surface-switch-on",
			"attack-surface-switch-off",
			"attack-surface-settings-save",
			"attack-surface-seed-add",
			"attack-surface-seeds-import",
			"attack-surface-exclusion-add"
		]) {
			expect(current().find(`[data-testid=${testid}]`).exists(), testid).toBe(false)
		}
		expect(current().find("[data-testid=attack-surface-seed-1]").text()).toContain("example.com")
		expect(current().find("[data-testid=attack-surface-settings-saved]").text()).toMatch(
			/^Last saved by admin on \d{2}\/\d{2}\/2026 \d{2}:\d{2}$/
		)
		expect(api.getSuggestions).not.toHaveBeenCalled()
	})

	it("says what a CoPilot without a runner needs", async () => {
		answered(settingsResponse({ runner_configured: false }))
		await render()
		const alert = current().find("[data-testid=attack-surface-runner-missing]")
		expect(alert.text().replace(/\s+/g, " ")).toContain("Scans need EASM_RUNNER_URL and EASM_RUNNER_TOKEN")
	})
})
