/**
 * SB-27D: the library's "Shuffle use-cases" section. Read once opened (one GET of the server's route) and kept per
 * customer for the builder's session; each template with its use-cases (Shuffle's text inside <bdi>, never markup, never
 * cut here, a note where CoPilot cut a field, the description in full behind a toggle); a template copying a starter opens
 * that starter; the case recipe goes to the canvas from its inline graph (never /library); the not-offered list with its
 * reasons and starter links; a shared org blocks the section; a rate limit's Try again waits.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import ShuffleUsecases from "../ShuffleUsecases.vue"
import SOURCE from "../ShuffleUsecases.vue?raw"

const api = vi.hoisted(() => ({ shuffleUsecases: vi.fn(), libraryItem: vi.fn() }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const LONG = `${"Shuffle's own description, said in full. ".repeat(12)}end`.slice(0, 500)

function caseTemplate() {
	return {
		id: "shuffle-usecase:case",
		name: "Open a case from the alert",
		description: "Escalate the alert into a CoPilot case and add a comment on the alert.",
		tags: ["shuffle", "usecase"],
		customer_code: null,
		enabled: true,
		is_template: true,
		node_count: 2,
		requires_shuffle_apps: [],
		requires_shuffle_categories: [],
		graph: { nodes: [{ id: "case", type: "case_from_alert", inputs: {} }, { id: "cm", type: "alert_comment", inputs: {} }], edges: [{ source: "case", target: "cm" }] },
		source: "shuffle_usecase",
		based_on: null,
		usecases: [
			{ name: "SIEM alert to case ‮gnp.exe", group: "Cases", description: LONG, type: "siem", last: "cases", name_cut: true, group_cut: false, description_cut: true, type_cut: false, last_cut: false }
		]
	}
}
function notifyTemplate() {
	return {
		...caseTemplate(),
		id: "shuffle-usecase:notify",
		name: "Notify on the customer's communication tool",
		description: "Copy of the starter.",
		requires_shuffle_categories: ["Communication"],
		shuffle_missing_categories: ["Communication"],
		based_on: "template:shuffle-any-communication-notify",
		usecases: [{ name: "Alert to chat", group: "Notify", description: "", type: "siem", last: "communication" }]
	}
}
function answer(over: Record<string, unknown> = {}) {
	return {
		success: true,
		message: "",
		templates: [caseTemplate(), notifyTemplate()],
		not_offered: [
			{ name: "Isolate on EDR", group: "Respond", type: "siem", last: "edr", code: "usecase_action_unspecified", reason: "The use-case names the EDR tool, not the action", suggested_template: "template:shuffle-any-edr-isolate-host" },
			{ name: "Ticket from assets", group: "Misc", type: "assets", last: "cases", code: "usecase_source_unsupported", reason: "Starts from another kind of tool", suggested_template: null }
		],
		listed: 5,
		dropped: 1,
		duplicates: 2,
		truncated: false,
		cached: true,
		note: "Shuffle serves one use-case list to every organization.",
		checked_at: "2026-12-01T10:00:00Z",
		text_limits: { name: 100, group: 60, description: 500, type: 40, last: 40 },
		...over
	}
}
function refusal(status: number, data: Record<string, unknown>) {
	return Object.assign(new Error("x"), { response: { status, data, headers: {} } })
}

const LIBRARY = [
	{ id: "template:shuffle-any-communication-notify", name: "Notify on the customer's communication tool" },
	{ id: "template:shuffle-any-edr-isolate-host", name: "Isolate a host with the customer's EDR" }
]

function context(customer: string | null = "acme") {
	const cust = ref<string | null>(customer)
	return {
		cust,
		cat: { shuffleCustomer: computed(() => cust.value) },
		templates: ref(LIBRARY),
		loadPlaybook: vi.fn(),
		loadUsecaseTemplate: vi.fn(async () => {})
	}
}
function mountWith(ctx: ReturnType<typeof context>) {
	return mount(ShuffleUsecases, { global: { provide: { [BuilderKey]: ctx } } })
}
async function opened(ctx: ReturnType<typeof context>) {
	const w = mountWith(ctx)
	await w.find("[data-test='uc-toggle']").trigger("click")
	await flushPromises()
	return w
}

beforeEach(() => {
	api.shuffleUsecases.mockReset()
	api.libraryItem.mockReset()
	api.shuffleUsecases.mockResolvedValue({ data: answer() })
})
afterEach(() => {
	vi.useRealTimers()
})

describe("shuffleUsecases: loading and the session cache (SB-27D)", () => {
	it("asks nothing until opened, then once; reopening and remounting ask nothing more", async () => {
		const ctx = context()
		const w = mountWith(ctx)
		expect(w.find("[data-test='uc-toggle']").attributes("aria-expanded")).toBe("false")
		expect(api.shuffleUsecases).not.toHaveBeenCalled()
		await w.find("[data-test='uc-toggle']").trigger("click")
		await flushPromises()
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(1)
		expect(api.shuffleUsecases.mock.calls[0][0]).toBe("acme")
		expect(api.shuffleUsecases.mock.calls[0][1]).toMatchObject({ keepOnNavigation: true })
		await w.find("[data-test='uc-toggle']").trigger("click")
		await w.find("[data-test='uc-toggle']").trigger("click")
		await flushPromises()
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(1)
		w.unmount()
		const again = await opened(ctx)
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(1)
		expect(again.findAll("[data-test='uc-template']")).toHaveLength(2)
	})

	it("another customer is read for itself; going back is served from the cache", async () => {
		const ctx = context()
		const w = await opened(ctx)
		ctx.cust.value = "globex"
		await flushPromises()
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(2)
		expect(api.shuffleUsecases.mock.calls[1][0]).toBe("globex")
		ctx.cust.value = "acme"
		await flushPromises()
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(2)
		expect(w.findAll("[data-test='uc-template']")).toHaveLength(2)
	})

	it("without a customer: only SH11's line, no toggle, nothing asked", () => {
		const w = mountWith(context(null))
		expect(w.find("[data-test='uc-no-customer']").text()).toContain("Pick a customer to see Shuffle's use-cases")
		expect(w.find("[data-test='uc-toggle']").exists()).toBe(false)
		expect(api.shuffleUsecases).not.toHaveBeenCalled()
	})
})

describe("shuffleUsecases: what a template shows (SB-27D)", () => {
	it("shuffle's text in <bdi> as text, the kinds, the source tag, the cut notes and the description in full", async () => {
		const w = await opened(context())
		const row = w.findAll("[data-test='uc-template']")[0]
		expect(row.find("[data-test='uc-template-name']").text()).toBe("Open a case from the alert")
		expect(row.find("[data-test='uc-source-tag']").text()).toBe("From Shuffle's use-cases")
		const name = row.find("[data-test='uc-usecase-name']")
		expect(name.element.tagName).toBe("BDI")
		// a hidden character is shown as a marker, never obeyed
		expect(name.text()).toBe("SIEM alert to case ⟨U+202E⟩gnp.exe")
		expect(row.find("[data-test='uc-usecase-group']").element.tagName).toBe("BDI")
		expect(row.find("[data-test='uc-kinds']").text()).toBe("SIEM → Cases")
		expect(row.find("[data-test='uc-kinds']").findAll("bdi")).toHaveLength(2)
		const cuts = row.findAll("[data-test='uc-cut']")
		expect(cuts.map(c => [c.attributes("data-field"), c.text()])).toEqual([
			["name", "Cut by CoPilot at 100 characters"],
			["description", "Cut by CoPilot at 500 characters"]
		])
		expect(row.find("[data-test='uc-usecase-desc']").exists()).toBe(false)
		const more = row.find("[data-test='uc-desc-toggle']")
		expect(more.text()).toBe("Show Shuffle's description")
		expect(more.attributes("aria-expanded")).toBe("false")
		await more.trigger("click")
		const desc = row.find("[data-test='uc-usecase-desc']")
		expect(desc.element.textContent?.trim()).toBe(LONG)
		expect(desc.find("bdi").exists()).toBe(true)
		expect(row.find("[data-test='uc-desc-toggle']").text()).toBe("Hide Shuffle's description")
		expect(w.html()).not.toContain("…")
	})

	it("the source has no raw HTML and nothing that cuts text", () => {
		expect(SOURCE).not.toMatch(/v-html|innerHTML/)
		expect(SOURCE).not.toMatch(/line-?clamp|text-overflow|ellipsis|…/i)
	})

	it("a template copying a starter opens that starter (never a second copy), its missing category marked", async () => {
		const ctx = context()
		const w = await opened(ctx)
		const row = w.findAll("[data-test='uc-template']")[1]
		expect(row.find("[data-test='uc-use']").exists()).toBe(false)
		expect(row.find("[data-test='uc-based-on']").text()).toBe("Based on the starter template Notify on the customer's communication tool")
		expect(row.find("[data-test='uc-kinds']").text()).toBe("SIEM → Communication")
		const chip = row.find("[data-test='uc-category']")
		expect(chip.attributes("data-missing")).toBe("true")
		expect(chip.find("[data-icon='carbon:warning-alt']").exists()).toBe(true)
		expect(row.findAll("[data-test='uc-missing-tool']")).toHaveLength(1)
		const open = row.find("[data-test='uc-open-starter']")
		expect(open.text()).toBe("Open starter Notify on the customer's communication tool")
		await open.trigger("click")
		expect(ctx.loadPlaybook).toHaveBeenCalledWith("template:shuffle-any-communication-notify")
		expect(ctx.loadUsecaseTemplate).not.toHaveBeenCalled()
	})

	it("the case recipe's Use template hands its inline template over, never a /library read", async () => {
		const ctx = context()
		const w = await opened(ctx)
		const row = w.findAll("[data-test='uc-template']")[0]
		expect(row.find("[data-test='uc-open-starter']").exists()).toBe(false)
		await row.find("[data-test='uc-use']").trigger("click")
		expect(ctx.loadUsecaseTemplate).toHaveBeenCalledTimes(1)
		const [t, customer] = ctx.loadUsecaseTemplate.mock.calls[0] as unknown[]
		expect(customer).toBe("acme")
		expect(t).toMatchObject({ id: "shuffle-usecase:case", graph: { edges: [{ source: "case", target: "cm" }] } })
		expect(api.libraryItem).not.toHaveBeenCalled()
		expect(ctx.loadPlaybook).not.toHaveBeenCalled()
	})

	it("not offered (N) is collapsed; opened, it lists the reasons and links a suggested starter by id", async () => {
		const ctx = context()
		const w = await opened(ctx)
		const toggle = w.find("[data-test='uc-not-offered-toggle']")
		expect(toggle.text()).toBe("Not offered (2)")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		expect(w.find("[data-test='uc-not-offered']").exists()).toBe(false)
		await toggle.trigger("click")
		const rows = w.findAll("[data-test='uc-not-offered']")
		expect(rows).toHaveLength(2)
		expect(rows[0].find("[data-test='uc-not-offered-name']").element.tagName).toBe("BDI")
		expect(rows[0].find("[data-test='uc-kinds']").text()).toBe("SIEM → EDR")
		expect(rows.map(r => r.find("[data-test='uc-reason']").text())).toEqual(["The use-case names the EDR tool, not the action", "Starts from another kind of tool"])
		expect(rows[1].find("[data-test='uc-suggested']").exists()).toBe(false)
		const link = rows[0].find("[data-test='uc-suggested']")
		expect(link.text()).toBe("Open starter Isolate a host with the customer's EDR")
		await link.trigger("click")
		expect(ctx.loadPlaybook).toHaveBeenCalledWith("template:shuffle-any-edr-isolate-host")
	})

	it("the footer counts, the cached line and the note verbatim, once", async () => {
		const w = await opened(context())
		const lines = w.findAll("[data-test='uc-footer']").map(l => l.text())
		const d = new Date("2026-12-01T10:00:00Z")
		const at = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`
		expect(lines).toEqual([
			"Shuffle listed 5 use-cases",
			"2 repeated use-cases counted once",
			"1 malformed use-case skipped",
			`Read at ${at} from CoPilot's copy of Shuffle's list (kept 5 minutes)`
		])
		expect(w.findAll("[data-test='uc-note']").map(n => n.text())).toEqual(["Shuffle serves one use-case list to every organization."])
		expect(w.text().split("Shuffle serves one use-case list to every organization.").length).toBe(2)
	})

	it("an empty list says so", async () => {
		api.shuffleUsecases.mockResolvedValue({ data: answer({ templates: [], not_offered: [], cached: false }) })
		const w = await opened(context())
		expect(w.find("[data-test='uc-empty']").text()).toBe("Shuffle's use-cases map to none of CoPilot's templates")
		expect(w.find("[data-test='uc-not-offered-toggle']").exists()).toBe(false)
	})
})

describe("shuffleUsecases: refusals (SB-27D)", () => {
	it("a shared org: its message, no rows, no retry, and reopening asks nothing", async () => {
		api.shuffleUsecases.mockRejectedValue(refusal(409, { success: false, message: "This org is shared, said the server", code: "shuffle_org_shared" }))
		const ctx = context()
		const w = await opened(ctx)
		const blocked = w.find("[data-test='uc-blocked']")
		expect(blocked.text()).toBe("This org is shared, said the server")
		expect(blocked.attributes("data-kind")).toBe("shared")
		expect(w.find("[data-test='uc-retry']").exists()).toBe(false)
		expect(w.find("[data-test='uc-template']").exists()).toBe(false)
		await w.find("[data-test='uc-toggle']").trigger("click")
		await w.find("[data-test='uc-toggle']").trigger("click")
		await flushPromises()
		w.unmount()
		const again = await opened(ctx)
		expect(again.find("[data-test='uc-blocked']").exists()).toBe(true)
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(1)
	})

	it("a rate limit: Try again waits retry_after_seconds (a click before then asks nothing), then asks once", async () => {
		vi.useFakeTimers()
		api.shuffleUsecases.mockRejectedValueOnce(refusal(503, { success: false, message: "Rate-limited, said the server", code: "shuffle_rate_limited", retry_after_seconds: 5 }))
		const w = await opened(context())
		expect(w.find("[data-test='uc-failure-text']").text()).toBe("Rate-limited, said the server")
		const retry = w.find("[data-test='uc-retry']")
		expect(retry.attributes("aria-disabled")).toBe("true")
		expect(w.find("[data-test='uc-retry-wait']").text()).toBe("in 5 s")
		expect(w.find("[data-test='uc-remembered']").exists()).toBe(false)
		await retry.trigger("click")
		await flushPromises()
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(1)
		vi.advanceTimersByTime(5000)
		await nextTick()
		expect(w.find("[data-test='uc-retry']").attributes("aria-disabled")).toBeUndefined()
		expect(w.find("[data-test='uc-wait-over']").exists()).toBe(true)
		await w.find("[data-test='uc-retry']").trigger("click")
		await flushPromises()
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(2)
		expect(w.findAll("[data-test='uc-template']")).toHaveLength(2)
	})

	it("shuffle_failed: its message, Try again after the server's 30 s, said", async () => {
		vi.useFakeTimers()
		api.shuffleUsecases.mockRejectedValueOnce(refusal(502, { success: false, message: "Shuffle failed, said the server", code: "shuffle_failed" }))
		const w = await opened(context())
		expect(w.find("[data-test='uc-failure-text']").text()).toBe("Shuffle failed, said the server")
		expect(w.find("[data-test='uc-remembered']").text()).toBe("CoPilot doesn't ask Shuffle again for 30 s; a retry before then gets the same answer")
		expect(w.find("[data-test='uc-retry']").attributes("aria-disabled")).toBe("true")
		vi.advanceTimersByTime(30000)
		await nextTick()
		await w.find("[data-test='uc-retry']").trigger("click")
		await flushPromises()
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(2)
	})

	it("an unconfirmed org can be tried again at once", async () => {
		api.shuffleUsecases.mockRejectedValueOnce(refusal(502, { success: false, message: "Can't tell, said the server", code: "shuffle_org_unconfirmed" }))
		const w = await opened(context())
		expect(w.find("[data-test='uc-failure-text']").text()).toBe("Can't tell, said the server")
		expect(w.find("[data-test='uc-retry']").attributes("aria-disabled")).toBeUndefined()
		await w.find("[data-test='uc-retry']").trigger("click")
		await flushPromises()
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(2)
	})

	it("no use-case list: the fixed text when the server says nothing more", async () => {
		api.shuffleUsecases.mockRejectedValueOnce(refusal(502, { success: false, code: "shuffle_usecases_unsupported" }))
		const w = await opened(context())
		expect(w.find("[data-test='uc-failure-text']").text()).toBe("This Shuffle has no use-case list")
		expect(w.find("[data-test='uc-failure']").attributes("data-kind")).toBe("unsupported")
	})

	it("a 2xx saying success: false is a retryable failure with its message", async () => {
		api.shuffleUsecases.mockResolvedValueOnce({ data: { success: false, message: "Not today" } })
		const w = await opened(context())
		expect(w.find("[data-test='uc-failure-text']").text()).toBe("Not today")
		expect(w.find("[data-test='uc-template']").exists()).toBe(false)
	})
})

// --- review fixes (SB-27D) --------------------------------------------------------------------------------------------

function deferred<T>() {
	let resolve: (v: T) => void = () => {}
	const promise = new Promise<T>(r => {
		resolve = r
	})
	return { promise, resolve }
}

function sharedSources(customer: string) {
	return ref({
		shuffle: {
			customer,
			requested: true,
			loading: false,
			error: null,
			data: { customer, status: { shared: true, available: false, shared_reason: "Shared, said the status", reason: "Shared, said the status" } }
		}
	})
}

describe("shuffleUsecases: more refusals, rendered (SB-27D)", () => {
	it("no Shuffle for this customer: its text, blocked, no Try again, and reopening asks nothing", async () => {
		api.shuffleUsecases.mockRejectedValue(refusal(409, { success: false, message: "No Shuffle, said the server", code: "no_shuffle" }))
		const ctx = context()
		const w = await opened(ctx)
		const blocked = w.find("[data-test='uc-blocked']")
		expect(blocked.text()).toBe("No Shuffle, said the server")
		expect(blocked.attributes("data-kind")).toBe("no_shuffle")
		expect(w.find("[data-test='uc-retry']").exists()).toBe(false)
		await w.find("[data-test='uc-toggle']").trigger("click")
		await w.find("[data-test='uc-toggle']").trigger("click")
		await flushPromises()
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(1)
	})

	it("a list too large: its fixed text, Try again held 30 s with the remembered line, which goes when the wait ends", async () => {
		vi.useFakeTimers()
		api.shuffleUsecases.mockRejectedValueOnce(refusal(502, { success: false, code: "shuffle_usecases_too_large" }))
		const w = await opened(context())
		expect(w.find("[data-test='uc-failure-text']").text()).toBe("Shuffle's use-case list is too large for CoPilot to read")
		expect(w.find("[data-test='uc-failure']").attributes("data-kind")).toBe("too_large")
		expect(w.find("[data-test='uc-retry']").attributes("aria-disabled")).toBe("true")
		expect(w.find("[data-test='uc-remembered']").exists()).toBe(true)
		vi.advanceTimersByTime(30000)
		await nextTick()
		expect(w.find("[data-test='uc-retry']").attributes("aria-disabled")).toBeUndefined()
		expect(w.find("[data-test='uc-remembered']").exists()).toBe(false)
	})

	it("a customer refusal: its message and no Try again", async () => {
		api.shuffleUsecases.mockRejectedValueOnce(refusal(403, { success: false, message: "Not your customer", code: "customer_refused" }))
		const w = await opened(context())
		expect(w.find("[data-test='uc-failure-text']").text()).toBe("Not your customer")
		expect(w.find("[data-test='uc-retry']").exists()).toBe(false)
		expect(w.find("[data-test='uc-remembered']").exists()).toBe(false)
	})

	it("a held failure kept for the session: a remount within the hold still waits; after it, no remembered line", async () => {
		vi.useFakeTimers()
		api.shuffleUsecases.mockRejectedValueOnce(refusal(502, { success: false, message: "Shuffle failed, said the server", code: "shuffle_failed" }))
		const ctx = context()
		const w = await opened(ctx)
		w.unmount()
		vi.advanceTimersByTime(10000)
		const again = await opened(ctx)
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(1)
		expect(again.find("[data-test='uc-failure-text']").text()).toBe("Shuffle failed, said the server")
		expect(again.find("[data-test='uc-retry']").attributes("aria-disabled")).toBe("true")
		expect(again.find("[data-test='uc-retry-wait']").text()).toBe("in 20 s")
		expect(again.find("[data-test='uc-remembered']").exists()).toBe(true)
		await again.find("[data-test='uc-retry']").trigger("click")
		await flushPromises()
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(1)
		again.unmount()
		vi.advanceTimersByTime(25000)
		const later = await opened(ctx)
		expect(later.find("[data-test='uc-failure-text']").exists()).toBe(true)
		expect(later.find("[data-test='uc-retry']").attributes("aria-disabled")).toBeUndefined()
		expect(later.find("[data-test='uc-remembered']").exists()).toBe(false)
	})

	it("the catalogue already says the org is shared: its text, and nothing is asked", async () => {
		const ctx = context()
		const cat = { shuffleCustomer: ctx.cat.shuffleCustomer, sources: sharedSources("acme") }
		const w = await opened({ ...ctx, cat })
		const blocked = w.find("[data-test='uc-blocked']")
		expect(blocked.text()).toBe("Shared, said the status")
		expect(blocked.attributes("data-kind")).toBe("shared")
		expect(w.find("[data-test='uc-retry']").exists()).toBe(false)
		expect(api.shuffleUsecases).not.toHaveBeenCalled()
	})

	it("a shared status for another customer than the section's is not used", async () => {
		const ctx = context()
		const cat = { shuffleCustomer: ctx.cat.shuffleCustomer, sources: sharedSources("globex") }
		const w = await opened({ ...ctx, cat })
		expect(w.find("[data-test='uc-blocked']").exists()).toBe(false)
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(1)
	})
})

describe("shuffleUsecases: a superseded answer (SB-27D)", () => {
	it("switching customer while a read runs: the first answer is never shown nor kept for the first customer", async () => {
		const first = deferred<{ data: unknown }>()
		api.shuffleUsecases.mockReset()
		api.shuffleUsecases.mockImplementationOnce(() => first.promise)
		api.shuffleUsecases.mockResolvedValueOnce({ data: answer({ templates: [{ ...caseTemplate(), name: "Globex's case" }], not_offered: [] }) })
		const ctx = context()
		const w = mountWith(ctx)
		await w.find("[data-test='uc-toggle']").trigger("click")
		await nextTick()
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(1)
		const signal = (api.shuffleUsecases.mock.calls[0][1] as { signal: AbortSignal }).signal
		ctx.cust.value = "globex"
		await flushPromises()
		expect(signal.aborted).toBe(true)
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(2)
		first.resolve({ data: answer() })
		await flushPromises()
		const names = w.findAll("[data-test='uc-template-name']").map(n => n.text())
		expect(names).toEqual(["Globex's case"])
		api.shuffleUsecases.mockResolvedValueOnce({ data: answer() })
		ctx.cust.value = "acme"
		await flushPromises()
		// nothing was kept for acme: it is read again, for itself
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(3)
		expect(api.shuffleUsecases.mock.calls[2][0]).toBe("acme")
		expect(w.findAll("[data-test='uc-template']")).toHaveLength(2)
	})
})

describe("shuffleUsecases: what the review asked for (SB-27D)", () => {
	it("says how many use-cases a template covers, singular and plural", async () => {
		api.shuffleUsecases.mockResolvedValue({
			data: answer({
				templates: [caseTemplate(), { ...notifyTemplate(), usecases: [...notifyTemplate().usecases, { name: "Alert to mail", group: "Notify", description: "", type: "siem", last: "communication" }] }]
			})
		})
		const w = await opened(context())
		expect(w.findAll("[data-test='uc-covers']").map(c => c.text())).toEqual(["Covers 1 Shuffle use-case", "Covers 2 Shuffle use-cases"])
	})

	it("a use-case without a group says so", async () => {
		api.shuffleUsecases.mockResolvedValue({ data: answer({ templates: [{ ...caseTemplate(), usecases: [{ name: "No group", group: "", description: "", type: null, last: null }] }] }) })
		const w = await opened(context())
		expect(w.find("[data-test='uc-usecase-group-none']").text()).toBe("Group not given")
		expect(w.find("[data-test='uc-kinds']").text()).toBe("not given → not given")
	})

	it("an inherited name sent as a kind is shown as sent", async () => {
		api.shuffleUsecases.mockResolvedValue({
			data: answer({ templates: [{ ...caseTemplate(), usecases: [{ name: "Odd", group: "G", description: "", type: "constructor", last: "__proto__" }] }] })
		})
		const w = await opened(context())
		expect(w.find("[data-test='uc-kinds']").text()).toBe("constructor → __proto__")
		expect(w.html()).not.toContain("native code")
	})

	it("the missing category comes from the live catalogue when the server sends no list", async () => {
		api.shuffleUsecases.mockResolvedValue({ data: answer({ templates: [{ ...notifyTemplate(), shuffle_missing_categories: null }] }) })
		const live = [{ category: "EDR", key: "edr", app_id: null, app_name: null, app_installed: false }]
		const w = mount(ShuffleUsecases, { props: { live }, global: { provide: { [BuilderKey]: context() } } })
		await w.find("[data-test='uc-toggle']").trigger("click")
		await flushPromises()
		expect(w.find("[data-test='uc-category']").attributes("data-missing")).toBe("true")
	})

	it("without a customer: Open Start · run inputs, as the other Shuffle surfaces offer it", async () => {
		const openRunInputs = vi.fn()
		const w = mountWith({ ...context(null), openRunInputs } as ReturnType<typeof context>)
		const btn = w.find("[data-test='uc-open-run-inputs']")
		expect(btn.text()).toBe("Open Start · run inputs")
		await btn.trigger("click")
		expect(openRunInputs).toHaveBeenCalledTimes(1)
		expect(api.shuffleUsecases).not.toHaveBeenCalled()
	})

	it("only the status lines are live: the list is not inside a live region", async () => {
		const pending = deferred<{ data: unknown }>()
		api.shuffleUsecases.mockImplementationOnce(() => pending.promise)
		const w = mountWith(context())
		await w.find("[data-test='uc-toggle']").trigger("click")
		await nextTick()
		expect(w.find("[data-test='uc-loading']").attributes("role")).toBe("status")
		pending.resolve({ data: answer() })
		await flushPromises()
		expect(w.find("[aria-live]").exists()).toBe(false)
		expect(w.find("[data-test='uc-templates']").element.closest("[role='status'],[role='alert']")).toBeNull()
	})

	it("read again: one GET, then the list read anew (its read time shown, no stale relative claim)", async () => {
		const w = await opened(context())
		expect(w.text()).not.toContain("in the last 5 minutes")
		api.shuffleUsecases.mockResolvedValueOnce({ data: answer({ cached: false, checked_at: "2026-12-01T11:30:00Z", templates: [caseTemplate()] }) })
		await w.find("[data-test='uc-reload']").trigger("click")
		await flushPromises()
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(2)
		expect(w.findAll("[data-test='uc-template']")).toHaveLength(1)
		const d = new Date("2026-12-01T11:30:00Z")
		const at = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`
		expect(w.findAll("[data-test='uc-footer']").map(l => l.text())).toContain(`Read from Shuffle at ${at}`)
	})

	it("read again that fails keeps the list shown with the failure beside it", async () => {
		const w = await opened(context())
		api.shuffleUsecases.mockRejectedValueOnce(refusal(502, { success: false, message: "Can't tell, said the server", code: "shuffle_org_unconfirmed" }))
		await w.find("[data-test='uc-reload']").trigger("click")
		await flushPromises()
		expect(w.find("[data-test='uc-failure-text']").text()).toBe("Can't tell, said the server")
		expect(w.findAll("[data-test='uc-template']")).toHaveLength(2)
		expect(w.find("[data-test='uc-reload']").exists()).toBe(false)
	})

	it("the library search narrows the templates and the not-offered list, and says what it hides", async () => {
		const ctx = context()
		const w = mount(ShuffleUsecases, { props: { search: "chat" }, global: { provide: { [BuilderKey]: ctx } } })
		await w.find("[data-test='uc-toggle']").trigger("click")
		await flushPromises()
		expect(w.findAll("[data-test='uc-template-name']").map(n => n.text())).toEqual(["Notify on the customer's communication tool"])
		expect(w.find("[data-test='uc-not-offered-toggle']").exists()).toBe(false)
		expect(w.find("[data-test='uc-search-note']").text()).toBe("The search hides 1 of 2 templates and 2 of 2 not-offered use-cases")
		await w.setProps({ search: "EDR" })
		expect(w.find("[data-test='uc-template']").exists()).toBe(false)
		expect(w.find("[data-test='uc-empty']").exists()).toBe(false)
		expect(w.find("[data-test='uc-not-offered-toggle']").text()).toBe("Not offered (1)")
		await w.setProps({ search: "" })
		expect(w.findAll("[data-test='uc-template']")).toHaveLength(2)
		expect(w.find("[data-test='uc-search-note']").exists()).toBe(false)
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(1)
	})
})
