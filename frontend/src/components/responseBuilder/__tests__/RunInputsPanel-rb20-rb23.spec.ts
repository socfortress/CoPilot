/**
 * RB-20 + RB-23 in the Run inputs. RB-23: when not locked to an alert, the run's customer is picked from a filterable,
 * list-only select (WIDE_SELECT) over useBuilder's runCustomerOptions (the caller's customers plus the code in play,
 * never Shared); clearing it empties the customer; locked to an alert it is disabled. RB-20: every label names its
 * control (for/id, unique per panel) and the candidate chips are buttons that say which value is chosen (aria-pressed).
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { flushPromises, mount } from "@vue/test-utils"
import { NSelect } from "naive-ui"
import { describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, reactive, ref } from "vue"
import { BuilderKey, ENTITY_TYPES } from "@/views/responseBuilder/useBuilder"
import RunInputsPanel from "../RunInputsPanel.vue"
import { scopeOptions, SHARED_SCOPE_LABEL } from "../saveScope"
import { WIDE_SELECT } from "../selectMenu"

const CUSTOMERS = [
	{ label: "Acme Corporation of the Very Long Name Holdings International", value: "acme" },
	{ label: "Globex", value: "globex" }
]

function ctx(
	opts: {
		locked?: boolean
		code?: string
		candidates?: { value: string; source: string }[]
		customers?: { label: string; value: string }[]
		loading?: boolean
		loaded?: boolean
	} = {}
) {
	const customerCode = ref(opts.code ?? "")
	return {
		alertSummary: ref(opts.locked ? { alert_id: 12, alert_name: "Suspicious logon", source: "wazuh", customer_code: "acme", status: "OPEN" } : null),
		customerCode,
		customerLocked: ref(!!opts.locked),
		ENTITY_TYPES,
		entities: reactive<Record<string, string>>(Object.fromEntries(ENTITY_TYPES.map(e => [e.key, ""]))),
		candidatesFor: (key: string) => (key === "ip" ? (opts.candidates ?? []) : []),
		clearAlert: vi.fn(),
		// as useBuilder builds it
		runCustomerOptions: computed(() => scopeOptions({ isAdmin: false, customers: opts.customers ?? CUSTOMERS, extraCodes: [customerCode.value] })),
		loadScopeCustomers: vi.fn(),
		reloadScopeCustomers: vi.fn(),
		scopeCustomersLoading: ref(!!opts.loading),
		scopeCustomersLoaded: ref(opts.loaded ?? true)
	}
}

async function render(c: object) {
	const w = mount(RunInputsPanel, { global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
	await flushPromises()
	return w
}

describe("runInputsPanel customer (RB-23)", () => {
	it("is a filterable, list-only, wide select over runCustomerOptions, and loads the customers once mounted", async () => {
		const c = ctx()
		const w = await render(c)
		expect(c.loadScopeCustomers).toHaveBeenCalledTimes(1)
		const sel = w.findComponent(NSelect)
		expect(sel.exists()).toBe(true)
		expect(sel.attributes("data-test")).toBe("ri-customer")
		expect(sel.props("filterable")).toBe(true)
		expect(sel.props("tag")).toBe(false)
		expect(sel.props("clearable")).toBe(true)
		expect(sel.props("consistentMenuWidth")).toBe(WIDE_SELECT.consistentMenuWidth)
		expect(sel.props("virtualScroll")).toBe(WIDE_SELECT.virtualScroll)
		expect(sel.props("menuProps")).toEqual(WIDE_SELECT.menuProps)
		expect(sel.props("options")).toEqual(CUSTOMERS)
		expect(sel.props("disabled")).toBe(false)
		expect(sel.props("value")).toBeNull()
		w.unmount()
	})

	it("sets the run's customer, and clearing it empties the customer", async () => {
		const c = ctx()
		const w = await render(c)
		const sel = w.findComponent(NSelect)
		sel.vm.$emit("update:value", "globex")
		await flushPromises()
		expect(c.customerCode.value).toBe("globex")
		expect(sel.props("value")).toBe("globex")
		sel.vm.$emit("update:value", null)
		await flushPromises()
		expect(c.customerCode.value).toBe("")
		w.unmount()
	})

	it("locked to the alert: disabled, showing the alert's customer", async () => {
		const w = await render(ctx({ locked: true, code: "acme" }))
		const sel = w.findComponent(NSelect)
		expect(sel.props("disabled")).toBe(true)
		expect(sel.props("value")).toBe("acme")
		expect(w.text()).toContain("locked to the alert's customer")
		w.unmount()
	})

	it("a code in play the list lacks stays selectable", async () => {
		const w = await render(ctx({ code: "initech" }))
		const opts = w.findComponent(NSelect).props("options") as { value: string }[]
		expect(opts.map(o => o.value)).toEqual(["acme", "globex", "initech"])
		w.unmount()
	})

	it("works with a partial context (no runCustomerOptions or loadScopeCustomers)", async () => {
		const full = ctx()
		const partial = {
			alertSummary: full.alertSummary,
			customerCode: full.customerCode,
			customerLocked: full.customerLocked,
			ENTITY_TYPES,
			entities: full.entities,
			candidatesFor: full.candidatesFor
		}
		const w = await render(partial)
		expect(w.findComponent(NSelect).props("options")).toEqual([])
		w.unmount()
	})
})

describe("runCustomerOptions (RB-23)", () => {
	it("never offers Shared", () => {
		const opts = scopeOptions({ isAdmin: false, customers: CUSTOMERS, extraCodes: ["acme", ""] })
		expect(opts.map(o => o.label)).not.toContain(SHARED_SCOPE_LABEL)
		expect(opts.every(o => o.value !== "")).toBe(true)
	})

	it("useBuilder builds it from the scope helper with isAdmin false and the code in play, and exposes it", () => {
		const src = readFileSync(join(__dirname, "../../../views/responseBuilder/useBuilder.ts"), "utf8")
		const at = src.indexOf("const runCustomerOptions = computed(")
		expect(at).toBeGreaterThan(-1)
		const body = src.slice(at, at + 300)
		expect(body).toContain("isAdmin: false")
		expect(body).toContain("extraCodes: [customerCode.value]")
		expect(src).toMatch(/\n\t\trunCustomerOptions,\r?\n/)
	})
})

describe("runInputsPanel customer list states (RB-23)", () => {
	it("while the customers are read: the select is loading and says so", async () => {
		const w = await render(ctx({ customers: [], loading: true, loaded: false }))
		expect(w.findComponent(NSelect).props("loading")).toBe(true)
		expect(w.find("[data-test=\"ri-customer-loading\"]").text()).toBe("Loading your customers")
		expect(w.find("[data-test=\"ri-customer-none\"]").exists()).toBe(false)
		w.unmount()
	})

	it("an empty answer says why there is nothing to pick, and Retry asks again", async () => {
		const c = ctx({ customers: [], loaded: true })
		const w = await render(c)
		const none = w.find("[data-test=\"ri-customer-none\"]")
		expect(none.text()).toContain("No customer to pick")
		expect(none.attributes("role")).toBe("status")
		await w.find("[data-test=\"ri-customer-retry\"]").trigger("click")
		expect(c.reloadScopeCustomers).toHaveBeenCalledTimes(1)
		w.unmount()
	})

	it("says nothing before the list was asked for, nor when it holds customers, nor when locked", async () => {
		for (const c of [ctx({ customers: [], loaded: false }), ctx(), ctx({ locked: true, code: "acme" })]) {
			const w = await render(c)
			expect(w.find("[data-test=\"ri-customer-none\"]").exists()).toBe(false)
			expect(w.find("[data-test=\"ri-customer-loading\"]").exists()).toBe(false)
			w.unmount()
		}
	})

	it("a code in play keeps the list non-empty: no 'nothing to pick' note", async () => {
		const w = await render(ctx({ customers: [], code: "acme" }))
		expect(w.find("[data-test=\"ri-customer-none\"]").exists()).toBe(false)
		w.unmount()
	})

	it("opening the menu sets aria-expanded on the focusable element", async () => {
		const w = await render(ctx())
		w.findComponent(NSelect).vm.$emit("update:show", true)
		await flushPromises()
		expect(w.find("[data-test=\"ri-customer\"] .n-base-selection-label").attributes("aria-expanded")).toBe("true")
		w.unmount()
	})

	it("openRunInputs' focus (useBuilder focusRunInputsField's selector) lands on the real select's named filter input", async () => {
		const src = readFileSync(join(__dirname, "../../../views/responseBuilder/useBuilder.ts"), "utf8")
		const selector = '[data-run-input="customer"] input:not([disabled])'
		expect(src).toContain(`document.querySelector<HTMLElement>('${selector}')`)
		const w = await render(ctx())
		const field = document.querySelector<HTMLElement>(selector)
		expect(field).not.toBeNull()
		field?.focus()
		await flushPromises()
		expect(document.activeElement).toBe(field)
		const labelId = w.find("[data-run-input=\"customer\"] label").attributes("id")
		expect(document.activeElement?.getAttribute("aria-labelledby")).toBe(labelId)
		expect(document.activeElement?.getAttribute("id")).toBe(w.find("[data-run-input=\"customer\"] label").attributes("for"))
		w.unmount()
	})

	it("locked: the select's input is disabled, so that focus skips it", async () => {
		const w = await render(ctx({ locked: true, code: "acme" }))
		expect(document.querySelector('[data-run-input="customer"] input:not([disabled])')).toBeNull()
		w.unmount()
	})

	it("the chosen value's trigger wraps (rb-wrap-trigger), never cut", async () => {
		const w = await render(ctx({ code: "acme" }))
		expect(w.find("[data-test=\"ri-customer\"]").classes()).toContain("rb-wrap-trigger")
		w.unmount()
	})
})

describe("runInputsPanel labels and chips (RB-20)", () => {
	it("each entity label names its input, and the customer label names the select", async () => {
		const w = await render(ctx())
		for (const ent of ENTITY_TYPES) {
			const field = w.findAll(".rb-field").find(f => f.find("label").text() === ent.label)
			expect(field, ent.key).toBeTruthy()
			const forId = field?.find("label").attributes("for")
			expect(forId).toBeTruthy()
			expect(field?.find("input, textarea").attributes("id")).toBe(forId)
		}
		const custLabel = w.find("[data-run-input=\"customer\"] label")
		const labelId = custLabel.attributes("id")
		// the element Tab lands on (tabindex 0 inside the select) carries the name and a role, not the select's root
		const focusable = w.find("[data-test=\"ri-customer\"] [tabindex=\"0\"]")
		expect(focusable.exists()).toBe(true)
		expect(focusable.attributes("aria-labelledby")).toBe(labelId)
		expect(focusable.attributes("role")).toBe("combobox")
		expect(focusable.attributes("aria-expanded")).toBe("false")
		expect(w.find("[data-test=\"ri-customer\"]").attributes("aria-labelledby")).toBeUndefined()
		const forId = String(custLabel.attributes("for"))
		const input = w.findAll("[data-run-input=\"customer\"] input").find(i => i.attributes("id") === forId)
		expect(input).toBeTruthy()
		// the filter input it moves to once focused is named too
		expect(input?.attributes("aria-labelledby")).toBe(labelId)
		w.unmount()
	})

	it("ids are unique per panel", async () => {
		const Two = defineComponent({ setup: () => () => h("div", [h(RunInputsPanel), h(RunInputsPanel)]) })
		const w = mount(Two, { global: { provide: { [BuilderKey]: ctx() } }, attachTo: document.body })
		await flushPromises()
		const ids = w.findAll("label[for]").map(l => String(l.attributes("for")))
		expect(ids.length).toBe(2 * (ENTITY_TYPES.length + 1))
		expect(new Set(ids).size).toBe(ids.length)
		for (const id of ids) expect(w.element.querySelectorAll(`[id="${id}"]`)).toHaveLength(1)
		w.unmount()
	})

	it("the candidate chips are buttons saying which value is chosen", async () => {
		const c = ctx({
			candidates: [
				{ value: "10.0.0.1", source: "alert" },
				{ value: "10.0.0.2", source: "correlation" }
			]
		})
		const w = await render(c)
		const chips = w.findAll(".rb-chip")
		expect(chips).toHaveLength(2)
		for (const chip of chips) expect(chip.attributes("type")).toBe("button")
		expect(chips.map(x => x.attributes("aria-pressed"))).toEqual(["false", "false"])
		await chips[1].trigger("click")
		expect(c.entities.ip).toBe("10.0.0.2")
		expect(w.findAll(".rb-chip").map(x => x.attributes("aria-pressed"))).toEqual(["false", "true"])
		w.unmount()
	})
})
