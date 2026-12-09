/**
 * RB-40: the top bar's plain banners are announced through two always-mounted live regions next to the folded line's:
 * a change that may have run live as an alert, the rest (CoPilot Actions unavailable included) politely, folded or not.
 * A poll that rebuilds the same banners changes nothing in either region, so nothing is said again; the visible banner
 * carries no role of its own.
 */
import { mount } from "@vue/test-utils"
import { afterEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import TopBar from "../TopBar.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("naive-ui", () => ({
	NButton: defineComponent({
		name: "NButton",
		props: { disabled: Boolean, loading: Boolean, type: String, size: String },
		emits: ["click"],
		setup: (p, { slots, emit }) => () => h("button", { class: "n-button-stub", disabled: p.disabled, onClick: () => emit("click") }, slots.default?.())
	}),
	NButtonGroup: defineComponent({ name: "NButtonGroup", setup: (_p, { slots }) => () => h("div", { class: "n-bgroup" }, slots.default?.()) }),
	NDropdown: defineComponent({
		name: "NDropdown",
		props: { options: { type: Array, default: () => [] } },
		emits: ["select"],
		setup: (p, { slots, emit }) => () =>
			h("div", { class: "n-dropdown-stub" }, [
				slots.default?.(),
				...(p.options as { label: string; key: string }[]).map(o =>
					h("button", { class: "dd-opt", "data-key": o.key, onClick: () => emit("select", o.key) }, o.label)
				)
			])
	}),
	NInput: defineComponent({
		name: "NInput",
		props: { value: String, maxlength: Number, type: String, size: String, placeholder: String, bordered: Boolean, autosize: [Boolean, Object] },
		emits: ["update:value"],
		setup: (p, { emit }) => () =>
			h("input", { class: "n-input-stub", maxlength: p.maxlength, value: p.value, onInput: (e: Event) => emit("update:value", (e.target as HTMLInputElement).value) })
	}),
	NModal: defineComponent({
		name: "NModal",
		props: { show: Boolean },
		setup: (p, { slots }) => () => (p.show ? h("div", { class: "n-modal-stub" }, [slots.default?.(), slots.footer?.()]) : null)
	}),
	NPopover: defineComponent({
		name: "NPopover",
		setup: (_p, { slots }) => () => h("div", { class: "n-popover-stub" }, [slots.trigger?.(), slots.default?.()])
	}),
	NSelect: defineComponent({
		name: "NSelect",
		props: { value: { type: String, default: null }, options: { type: Array, default: () => [] }, placeholder: String },
		emits: ["update:value"],
		setup: (p, { emit }) => () =>
			h("div", { class: "n-select-stub", "data-value": p.value ?? "<null>", "data-placeholder": p.placeholder ?? "" }, [
				...(p.options as { label: string; value: string }[]).map(o =>
					h("button", { class: "sel-opt", "data-value": o.value, onClick: () => emit("update:value", o.value) }, o.label)
				)
			])
	})
}))

function ctx(over: Record<string, unknown> = {}) {
	return {
		alertSummary: ref(null),
		chips: ref([]),
		appsView: ref(false),
		approvalsView: ref(false),
		editorCovered: ref(false),
		approvalsQueue: { badge: ref(0), badgeMore: ref(false) },
		apps: { showEditor: vi.fn(), enterApps: vi.fn(), enterApprovals: vi.fn() },
		showRunInputs: vi.fn(),
		openLibrary: vi.fn(),
		nodes: ref([{ id: "a" }]),
		running: ref(false),
		launch: vi.fn(),
		summaryButton: ref("hidden"),
		summaryButtonLabel: ref("Post summary"),
		summaryPostedHint: ref(""),
		postingSummary: ref(false),
		runAlertId: ref<number | null>(null),
		postSummary: vi.fn(),
		clearAll: vi.fn(),
		banners: ref([]),
		loadedKind: ref("saved"),
		sourceLabelText: ref("Saved"),
		pbName: ref("My playbook"),
		pbScope: ref<string | null>(null),
		isDirty: ref(false),
		issues: ref<{ nodeId: string; name: string; kind: string; detail: string }[]>([]),
		issueCount: ref(0),
		selectIssueBlock: vi.fn(),
		settingsOpen: ref(false),
		saving: ref(false),
		saveOrSaveAs: vi.fn(),
		openSaveAs: vi.fn(),
		saveAsCopy: vi.fn(),
		exportJson: vi.fn(),
		saveAsOpen: ref(false),
		saveName: ref(""),
		launchGuarded: vi.fn(),
		customerCode: ref(""),
		// D36
		isSavedPlaybook: ref(true),
		isAdmin: ref(true),
		canUpdateInPlace: ref(true),
		scopeOptions: ref([{ label: "Shared (all customers)", value: "" }]),
		saveAsScope: ref<string | null>(null),
		pbStoredScope: ref<string | null>("acme"),
		pbCreatedBy: ref<string | null>("alice"),
		// D22
		issuesOpen: ref(false),
		validating: ref(false),
		validateNow: vi.fn(),
		issueCheckedClean: ref(false),
		issueCheckPartial: ref(false),
		runOrderIds: ref<string[]>([]),
		...over
	}
}

function render(c: Record<string, unknown>) {
	return mount(TopBar, { global: { provide: { [BuilderKey]: c } } })
}

const LIVE = "Simulated run: a change action ran without saying it was simulated, so an endpoint may have been changed"
const SIM_RUN = "Simulated run: no endpoint was changed by this run, every change action said it was simulated"
const SIM_MODE = "Simulation mode: Velociraptor actions are simulated"

const innerHeight = window.innerHeight
function setHeight(px: number) {
	Object.defineProperty(window, "innerHeight", { configurable: true, value: px })
	window.dispatchEvent(new Event("resize"))
}
afterEach(() => setHeight(innerHeight))

describe("topBar banner live regions (RB-40)", () => {
	it("are mounted, empty, with no banner", () => {
		const w = render(ctx())
		const alert = w.find("[data-testid=rb-notices-alert]")
		const status = w.find("[data-testid=rb-notices-banners]")
		expect(alert.attributes("role")).toBe("alert")
		expect(status.attributes("role")).toBe("status")
		expect(alert.text()).toBe("")
		expect(status.text()).toBe("")
	})

	it("says a change that may have run live as an alert, and the simulation notices politely", async () => {
		const banners = ref<{ kind: string; text: string }[]>([])
		const w = render(ctx({ banners }))
		banners.value = [
			{ kind: "simulate", text: SIM_MODE },
			{ kind: "simulated-run-live", text: LIVE }
		]
		await nextTick()
		expect(w.find("[data-testid=rb-notices-alert]").text()).toBe(LIVE)
		expect(w.find("[data-testid=rb-notices-banners]").text()).toBe(SIM_MODE)
		banners.value = [{ kind: "simulated-run", text: SIM_RUN }]
		await nextTick()
		expect(w.find("[data-testid=rb-notices-alert]").text()).toBe("")
		expect(w.find("[data-testid=rb-notices-banners]").text()).toBe(SIM_RUN)
	})

	it("a poll with the same banners changes nothing in the regions", async () => {
		const banners = ref<{ kind: string; text: string }[]>([
			{ kind: "simulate", text: SIM_MODE },
			{ kind: "simulated-run-live", text: LIVE }
		])
		const w = render(ctx({ banners }))
		await nextTick()
		const records: MutationRecord[] = []
		const obs = new MutationObserver(r => records.push(...r))
		for (const sel of ["[data-testid=rb-notices-alert]", "[data-testid=rb-notices-banners]"]) {
			obs.observe(w.find(sel).element, { childList: true, characterData: true, subtree: true, attributes: true })
		}
		banners.value = [
			{ kind: "simulate", text: SIM_MODE },
			{ kind: "simulated-run-live", text: LIVE }
		]
		await nextTick()
		await nextTick()
		records.push(...obs.takeRecords())
		obs.disconnect()
		expect(records).toHaveLength(0)
	})

	it("says a folded banner too, and the visible banner has no role", async () => {
		setHeight(700)
		const w = render(
			ctx({
				banners: ref([
					{ kind: "simulated-run-live", text: LIVE },
					{ kind: "simulated-run", text: SIM_RUN },
					{ kind: "simulate", text: SIM_MODE }
				])
			})
		)
		await nextTick()
		expect(w.findAll("[data-rb-folded]").length).toBeGreaterThan(0)
		expect(w.find("[data-testid=rb-notices-banners]").text()).toBe(`${SIM_RUN} ${SIM_MODE}`)
		expect(w.find("[data-testid=rb-notices-alert]").text()).toBe(LIVE)
		for (const b of w.findAll(".rb-banner")) expect(b.attributes("role")).toBeUndefined()
	})

	it("keeps RunUnavailableNotice's live region the first child", () => {
		const w = render(ctx())
		expect(w.find("[data-testid=rb-notices]").element.firstElementChild?.getAttribute("data-testid")).toBe("rb-run-unavailable-live")
	})
})

describe("coPilot Actions unavailable is said politely (RB-40)", () => {
	it("goes to the status region, and changing its text never re-says the may-have-run-live alert", async () => {
		const banners = ref<{ kind: string; text: string }[]>([
			{ kind: "simulated-run-live", text: LIVE },
			{ kind: "actions", text: "CoPilot Actions: COPILOT_API_KEY is not set" }
		])
		const w = render(ctx({ banners }))
		await nextTick()
		const alert = w.find("[data-testid=rb-notices-alert]")
		expect(alert.text()).toBe(LIVE)
		expect(w.find("[data-testid=rb-notices-banners]").text()).toBe("CoPilot Actions: COPILOT_API_KEY is not set")
		const records: MutationRecord[] = []
		const obs = new MutationObserver(r => records.push(...r))
		obs.observe(alert.element, { childList: true, characterData: true, subtree: true })
		banners.value = [
			{ kind: "simulated-run-live", text: LIVE },
			{ kind: "actions", text: "CoPilot Actions: the catalogue failed to load" }
		]
		await nextTick()
		await nextTick()
		records.push(...obs.takeRecords())
		obs.disconnect()
		expect(records).toHaveLength(0)
		expect(w.find("[data-testid=rb-notices-banners]").text()).toBe("CoPilot Actions: the catalogue failed to load")
	})
})
