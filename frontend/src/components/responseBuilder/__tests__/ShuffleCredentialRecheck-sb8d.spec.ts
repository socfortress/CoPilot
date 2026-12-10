/**
 * SB-8D: the "Re-check credentials" control, mounted on a real catalogue. Shown only where a credential is needed (or
 * the answer lists the app), hidden when the customer's Shuffle isn't available; a loading state; on success the
 * server's message and "Checked HH:MM" in a role=status region, the open graph validated again, a countdown that
 * keeps the button focusable (aria-disabled, never disabled) and named by aria-describedby; a 503's text and wait; SB-1's
 * 409 said with the button gone; each credential tagged Valid / Not valid / Not checked, and a warning when all failed.
 */
import type { ShuffleCatalogueResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { resetMemoryPrefs } from "../prefs"
import ShuffleCredentialRecheck from "../ShuffleCredentialRecheck.vue"
import { ALL_INVALID_TEXT, checkedAtText, CREDENTIALS_RATE_LIMITED_TEXT, RECHECK_READY_TEXT } from "../shuffleCredentials"
import ShuffleCredentialSetup from "../ShuffleCredentialSetup.vue"
import { credentialSetup } from "../shuffleLibrary"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueAnswer, environmentsAnswer, nodeTypesWithShuffle, SHARED, sharedRefusal, statusAnswer, workflowsAnswer } from "./fixtures/shuffle"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn(),
	shuffleStatus: vi.fn(),
	shuffleCatalogue: vi.fn(),
	shuffleWorkflows: vi.fn(),
	shuffleEnvironments: vi.fn(),
	recheckShuffleCredentials: vi.fn()
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "ana", $onAction: () => () => {} }) }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))
vi.mock("naive-ui", () => ({
	NTag: defineComponent({
		name: "NTag",
		props: { type: String, size: String, bordered: Boolean },
		setup: (p, { slots, attrs }) => () => h("span", { ...attrs, class: "n-tag", "data-type": p.type }, [slots.icon?.(), slots.default?.()])
	})
}))

function catalogue(): ShuffleCatalogueResponse {
	const cat = catalogueAnswer()
	cat.apps = cat.apps.map(a => (a.app_id === "app-thehive" ? { ...a, credentials: [], credential_setup_url: "https://shuffle.example/apps/authentication" } : a))
	return cat
}

function recheckAnswer(over: Record<string, unknown> = {}) {
	return {
		success: true,
		message: "Credentials re-checked in Shuffle",
		apps: [
			{
				app_id: "app-thehive",
				name: "TheHive 5",
				version: "1.2.0",
				credential_required: true,
				credentials: [{ id: "cred-9", label: "TheHive new", valid: true }],
				ready: true,
				credential_setup_url: null
			}
		],
		checked_at: "2026-11-26T14:05:00Z",
		cached: false,
		next_recheck_in_seconds: 30,
		catalogue_updated: true,
		shared: false,
		...over
	}
}

function httpError(status: number, data: unknown, headers: Record<string, string> = {}) {
	return Object.assign(new Error(`Request failed with status code ${status}`), { response: { status, data, headers } })
}

beforeEach(() => {
	vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] })
	vi.setSystemTime(new Date("2026-11-26T14:05:10Z"))
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesWithShuffle() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogue() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: environmentsAnswer() }))
	api.recheckShuffleCredentials.mockImplementation(async () => ({ data: recheckAnswer() }))
})
afterEach(() => {
	resetCatalog()
	vi.useRealTimers()
})

async function catalog() {
	const cat = useCatalog()
	cat.setShuffleCustomer(() => "acme")
	await cat.loadAll()
	await cat.load("shuffle")
	return cat
}

type Cat = Awaited<ReturnType<typeof catalog>>

function render(cat: Cat, props: Record<string, unknown> = { needed: true, appId: "app-thehive" }) {
	const revalidate = vi.fn(async () => {})
	const w = mount(ShuffleCredentialRecheck, { props, global: { provide: { [BuilderKey]: { cat, revalidate } } } })
	return { w, revalidate }
}

const button = (w: ReturnType<typeof render>["w"]) => w.find("[data-test='sh-recheck-button']")
const status = (w: ReturnType<typeof render>["w"]) => w.find("[data-test='sh-recheck-status']")

describe("shuffleCredentialRecheck (SB-8D)", () => {
	it("shows only where a credential is needed, and never when Shuffle isn't available", async () => {
		const cat = await catalog()
		expect(render(cat, { needed: false, appId: "app-thehive" }).w.find("[data-test='shuffle-credential-recheck']").exists()).toBe(false)
		const { w } = render(cat)
		expect(w.find("[data-test='shuffle-credential-recheck']").exists()).toBe(true)
		expect(button(w).text()).toBe("Re-check credentials")
		expect(w.find("[data-icon='carbon:renew']").exists()).toBe(true)
		expect(status(w).attributes("role")).toBe("status")
		expect(status(w).attributes("aria-live")).toBe("polite")

		resetCatalog()
		api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer(false, "Shuffle is not set up") }))
		const off = await catalog()
		expect(render(off).w.find("[data-test='shuffle-credential-recheck']").exists()).toBe(false)
	})

	it("renders nothing without a catalogue that can re-check (an older builder context)", () => {
		const w = mount(ShuffleCredentialRecheck, { props: { needed: true }, global: { provide: { [BuilderKey]: { cat: { sources: {} } } } } })
		expect(w.find("[data-test='shuffle-credential-recheck']").exists()).toBe(false)
	})

	it("shows a loading state while the re-check is asked", async () => {
		const cat = await catalog()
		let answer: (v: unknown) => void = () => {}
		api.recheckShuffleCredentials.mockImplementation(
			() =>
				new Promise(resolve => {
					answer = resolve
				})
		)
		const { w } = render(cat)
		await button(w).trigger("click")
		expect(button(w).attributes("aria-busy")).toBe("true")
		expect(button(w).attributes("aria-disabled")).toBe("true")
		expect(button(w).text()).toBe("Re-checking credentials")
		answer({ data: recheckAnswer() })
		await flushPromises()
		expect(button(w).attributes("aria-busy")).toBe("false")
		expect(button(w).text()).toBe("Re-check credentials")
	})

	it("on success says the server's message and when it checked, re-validates once, and the setup notice clears in its host", async () => {
		const cat = await catalog()
		const revalidate = vi.fn(async () => {})
		// a host as ActionDoc lays it out: the setup notice and the control side by side
		const Host = defineComponent({
			setup() {
				const entry = computed(() => cat.model.value.entries.find(e => e.meta.kind === "shuffle" && e.meta.shuffle?.appId === "app-thehive"))
				const needed = computed(() => !!entry.value?.meta.shuffle && credentialSetup(entry.value.meta.shuffle).needed)
				return () =>
					h("div", [
						needed.value ? h(ShuffleCredentialSetup, { appName: "TheHive 5", url: "https://shuffle.example/apps/authentication" }) : null,
						h(ShuffleCredentialRecheck, { needed: needed.value, appId: "app-thehive" })
					])
			}
		})
		const w = mount(Host, { global: { provide: { [BuilderKey]: { cat, revalidate } } } })
		expect(w.find("[data-test='shuffle-credential-setup']").exists()).toBe(true)
		await w.find("[data-test='sh-recheck-button']").trigger("click")
		await flushPromises()
		expect(w.find("[data-test='shuffle-credential-setup']").exists()).toBe(false)
		// the control stays, with what the re-check said
		const text = w.find("[data-test='sh-recheck-status']").text()
		expect(text).toContain("Credentials re-checked in Shuffle")
		expect(text).toContain(checkedAtText("2026-11-26T14:05:00Z"))
		expect(text).toMatch(/Checked \d{2}:\d{2}/)
		expect(revalidate).toHaveBeenCalledTimes(1)
	})

	it("counts down from next_recheck_in_seconds, staying focusable and named by the countdown, and a click while waiting sends nothing", async () => {
		const cat = await catalog()
		api.recheckShuffleCredentials.mockImplementation(async () => ({ data: recheckAnswer({ cached: true, message: "served again", next_recheck_in_seconds: 30 }) }))
		const { w, revalidate } = render(cat)
		await button(w).trigger("click")
		await flushPromises()
		const countdown = w.find("[data-test='sh-recheck-countdown']")
		expect(countdown.text()).toBe("Re-check again in 30 s")
		expect(status(w).text()).toContain("served again")
		expect(button(w).attributes("disabled")).toBeUndefined()
		expect(button(w).attributes("aria-disabled")).toBe("true")
		expect(button(w).attributes("aria-describedby")).toBe(countdown.attributes("id"))
		expect(countdown.attributes("id")).toBeTruthy()
		vi.advanceTimersByTime(1000)
		await flushPromises()
		expect(w.find("[data-test='sh-recheck-countdown']").text()).toBe("Re-check again in 29 s")
		await button(w).trigger("click")
		await flushPromises()
		expect(api.recheckShuffleCredentials).toHaveBeenCalledTimes(1)
		expect(revalidate).toHaveBeenCalledTimes(1)
		vi.advanceTimersByTime(30000)
		await flushPromises()
		expect(w.find("[data-test='sh-recheck-countdown']").text()).toBe("")
		expect(button(w).attributes("aria-disabled")).toBe("false")
		await button(w).trigger("click")
		await flushPromises()
		expect(api.recheckShuffleCredentials).toHaveBeenCalledTimes(2)
	})

	it("a 503 says the fixed text and waits retry_after_seconds", async () => {
		const cat = await catalog()
		api.recheckShuffleCredentials.mockImplementation(async () => {
			throw httpError(503, { success: false, message: CREDENTIALS_RATE_LIMITED_TEXT, code: "shuffle_rate_limited", retry_after_seconds: 12 }, { "retry-after": "40" })
		})
		const { w, revalidate } = render(cat)
		await button(w).trigger("click")
		await flushPromises()
		expect(status(w).text()).toContain(CREDENTIALS_RATE_LIMITED_TEXT)
		expect(w.find("[data-test='sh-recheck-countdown']").text()).toBe("Re-check again in 12 s")
		expect(button(w).attributes("aria-disabled")).toBe("true")
		expect(revalidate).not.toHaveBeenCalled()
	})

	it("sB-1's 409 says the shared text, removes the button and keeps the status region", async () => {
		const cat = await catalog()
		api.recheckShuffleCredentials.mockImplementation(async () => {
			throw sharedRefusal()
		})
		const { w, revalidate } = render(cat)
		await button(w).trigger("click")
		await flushPromises()
		expect(button(w).exists()).toBe(false)
		expect(status(w).exists()).toBe(true)
		expect(status(w).text()).toBe(SHARED)
		expect(revalidate).not.toHaveBeenCalled()
	})

	it("tags each credential as Shuffle reported it, and warns when every one failed", async () => {
		const cat = await catalog()
		api.recheckShuffleCredentials.mockImplementation(async () => ({
			data: recheckAnswer({
				apps: [
					{
						app_id: "app-thehive",
						name: "TheHive 5",
						credential_required: true,
						credentials: [
							{ id: "a", label: "Prod", valid: true },
							{ id: "b", label: "Old", valid: false },
							{ id: "c", label: "", valid: null }
						],
						ready: true,
						credential_setup_url: null
					}
				]
			})
		}))
		const { w } = render(cat)
		await button(w).trigger("click")
		await flushPromises()
		const tags = w.findAll("[data-test='sh-recheck-tag']").map(t => t.text())
		expect(tags).toEqual(["Valid", "Not valid", "Not checked"])
		// an unlabelled credential reads its id
		expect(w.find("[data-test='sh-recheck-creds']").text()).toContain("c")
		expect(w.find("[data-test='sh-recheck-all-invalid']").exists()).toBe(false)

		vi.advanceTimersByTime(31000)
		api.recheckShuffleCredentials.mockImplementation(async () => ({
			data: recheckAnswer({
				apps: [
					{
						app_id: "app-thehive",
						credentials: [
							{ id: "a", label: "Prod", valid: false },
							{ id: "b", label: "Old", valid: false }
						]
					}
				]
			})
		}))
		await button(w).trigger("click")
		await flushPromises()
		expect(w.findAll("[data-test='sh-recheck-tag']").map(t => t.text())).toEqual(["Not valid", "Not valid"])
		expect(w.find("[data-test='sh-recheck-all-invalid']").text()).toBe(ALL_INVALID_TEXT)
		expect(w.find("[data-test='sh-recheck-all-invalid']").attributes("role")).toBe("note")
	})

	it("credential labels are text, whole", async () => {
		const cat = await catalog()
		const long = "A very long credential label ".repeat(10).trim()
		api.recheckShuffleCredentials.mockImplementation(async () => ({
			data: recheckAnswer({ apps: [{ app_id: "app-thehive", credentials: [{ id: "x", label: "<img src=x onerror=alert(1)>", valid: true }, { id: "y", label: long, valid: null }] }] })
		}))
		const { w } = render(cat)
		await button(w).trigger("click")
		await flushPromises()
		expect(w.find("img").exists()).toBe(false)
		const creds = w.find("[data-test='sh-recheck-creds']").text()
		expect(creds).toContain("<img src=x onerror=alert(1)>")
		expect(creds).toContain(long)
	})

	it("the status region's text after success, a cached answer, a 503 and a 409", async () => {
		const cat = await catalog()
		const { w } = render(cat)
		await button(w).trigger("click")
		await flushPromises()
		expect(status(w).text()).toBe(`Credentials re-checked in Shuffle${checkedAtText("2026-11-26T14:05:00Z")}Re-check again in 30 s`)

		vi.advanceTimersByTime(31000)
		api.recheckShuffleCredentials.mockImplementation(async () => ({ data: recheckAnswer({ cached: true, message: "served again", next_recheck_in_seconds: 5 }) }))
		await button(w).trigger("click")
		await flushPromises()
		expect(status(w).text()).toBe(`served again${checkedAtText("2026-11-26T14:05:00Z")}Re-check again in 5 s`)

		vi.advanceTimersByTime(6000)
		api.recheckShuffleCredentials.mockImplementation(async () => {
			throw httpError(503, { success: false, message: CREDENTIALS_RATE_LIMITED_TEXT, code: "shuffle_rate_limited", retry_after_seconds: 7 })
		})
		await button(w).trigger("click")
		await flushPromises()
		expect(status(w).text()).toContain(CREDENTIALS_RATE_LIMITED_TEXT)
		expect(status(w).text()).toContain("Re-check again in 7 s")

		vi.advanceTimersByTime(8000)
		api.recheckShuffleCredentials.mockImplementation(async () => {
			throw sharedRefusal()
		})
		await button(w).trigger("click")
		await flushPromises()
		expect(status(w).text()).toContain(SHARED)
		expect(button(w).exists()).toBe(false)
	})

	it("the live region says the wait once as it starts and once as it ends, never each second", async () => {
		const cat = await catalog()
		const { w } = render(cat)
		await button(w).trigger("click")
		await flushPromises()
		const said = () => status(w).text()
		expect(said()).toContain("Re-check again in 30 s")
		// the visible countdown ticks outside the region
		expect(status(w).find("[data-test='sh-recheck-countdown']").exists()).toBe(false)
		vi.advanceTimersByTime(1000)
		await flushPromises()
		expect(w.find("[data-test='sh-recheck-countdown']").text()).toBe("Re-check again in 29 s")
		expect(said()).toContain("Re-check again in 30 s")
		expect(said()).not.toContain("29 s")
		vi.advanceTimersByTime(30000)
		await flushPromises()
		expect(said()).toContain(RECHECK_READY_TEXT)
		expect(said()).not.toContain("Re-check again in")
	})

	it("of two copies shown, only one has the live region: the one clicked", async () => {
		const cat = await catalog()
		const Two = defineComponent({
			setup: () => () => h("div", [h(ShuffleCredentialRecheck, { needed: true, class: "first" }), h(ShuffleCredentialRecheck, { needed: true, class: "second" })])
		})
		const w = mount(Two, { global: { provide: { [BuilderKey]: { cat, revalidate: vi.fn(async () => {}) } } } })
		expect(w.findAll("[data-test='sh-recheck-status']")).toHaveLength(1)
		expect(w.find(".first [data-test='sh-recheck-status']").exists()).toBe(true)
		await w.find(".second [data-test='sh-recheck-button']").trigger("click")
		await flushPromises()
		expect(w.findAll("[data-test='sh-recheck-status']")).toHaveLength(1)
		expect(w.find(".second [data-test='sh-recheck-status']").text()).toContain("Credentials re-checked in Shuffle")
		w.unmount()
	})
})
