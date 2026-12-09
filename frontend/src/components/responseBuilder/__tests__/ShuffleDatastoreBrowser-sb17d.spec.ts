/**
 * SB-17D: the Shuffle datastore browser (read only). Nothing is asked until it opens, and never without a customer;
 * categories show their counts (null: "not seen") and the counts note once; a category's keys load page by page with
 * the opaque cursor; previews stay text; a hidden value, a cut preview, a long name, an unreadable or undeletable key
 * each say so; the page notes are said once; every failure says the server's `message` with its one action (Retry, a
 * countdown, Start again, or none); another customer drops what was read; a write lists only writable categories.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { ShuffleDatastoreCategoriesResponse, ShuffleDatastoreKey, ShuffleDatastoreKeysResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { resetMemoryPrefs } from "../prefs"
import { ORG_FAMILY_UNKNOWN } from "../shuffle"
import { DATASTORE_VALUE_HIDDEN, hiddenReasonText } from "../shuffleDatastore"
import { COUNT_UNAVAILABLE_TEXT, countsCompleteText, listedByShuffleText, newestReadText, NOT_SEEN_TEXT, PREVIEW_CUT_TEXT, UNCATEGORISED_LABEL, WRITE_KEYS_HEADING } from "../shuffleDatastoreBrowse"
import ShuffleDatastoreBrowser from "../ShuffleDatastoreBrowser.vue"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueAnswer, nodeTypesWithShuffle, SHARED, sharedStatus, statusAnswer, workflowsAnswer } from "./fixtures/shuffle"
import { datastoreDefs } from "./fixtures/shuffleDatastore"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn(),
	shuffleStatus: vi.fn(),
	shuffleCatalogue: vi.fn(),
	shuffleWorkflows: vi.fn(),
	shuffleEnvironments: vi.fn(),
	shuffleDatastoreCategories: vi.fn(),
	shuffleDatastoreKeys: vi.fn()
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "ana", isAdmin: true, $onAction: () => () => {} }) }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterAll(() => vi.unstubAllGlobals())

const COUNTS_NOTE = "Key counts are from the newest keys Shuffle returned"
const ORDER_NOTE = "Keys are listed newest first; a key edited while you page can move to another page"

function categories(): { data: ShuffleDatastoreCategoriesResponse } {
	return {
		data: {
			success: true,
			message: "4 Shuffle datastore category(ies)",
			categories: [
				{ name: "copilot", keys_seen: 3, writable: true, deletable: true, values_hidden: false, uncategorised: false },
				{ name: "ops", keys_seen: null, writable: false, deletable: false, values_hidden: false, uncategorised: false },
				{ name: "copilot_old", keys_seen: 1, writable: false, deletable: true, values_hidden: false, uncategorised: false },
				{ name: "api_tokens", keys_seen: 2, writable: false, deletable: false, values_hidden: true, uncategorised: false }
			],
			scanned: 6,
			scan_full: false,
			counts_available: true,
			counts_note: COUNTS_NOTE,
			truncated: false,
			hidden_categories: 0,
			listed_by_shuffle: 4,
			default_category: "copilot",
			checked_at: "2026-11-30T10:00:00Z",
			shared: false
		}
	}
}

function keyRow(over: Partial<ShuffleDatastoreKey> = {}): ShuffleDatastoreKey {
	return {
		key: "seen:1",
		key_truncated: false,
		edited: 1_700_000_000,
		value_bytes: 12,
		preview: "{\"a\": 1}",
		preview_truncated: false,
		value_kind: "json_object",
		value_redacted: false,
		value_redacted_reason: null,
		readable: true,
		read_problem: null,
		deletable: true,
		delete_problem: null,
		...over
	}
}

function keys(over: Partial<ShuffleDatastoreKeysResponse> = {}): { data: ShuffleDatastoreKeysResponse } {
	return {
		data: {
			success: true,
			message: "keys",
			category: "copilot",
			keys: [keyRow()],
			count: 1,
			skipped: 0,
			next_cursor: null,
			more: false,
			depth_limited: false,
			depth_note: null,
			order_note: ORDER_NOTE,
			category_note: null,
			end_uncertain: false,
			end_note: null,
			page_shortened: false,
			page_note: null,
			shared: false,
			...over
		}
	}
}

function refusal(status: number, data: Record<string, unknown>): Error {
	return Object.assign(new Error(`Request failed with status code ${status}`), { response: { status, data, headers: {} } })
}

const who = ref<string | null>("acme")
/** Every browser mounted by a test, unmounted after it (a live one would follow the next test's catalogue). */
const mounted: VueWrapper[] = []

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	who.value = "acme"
	for (const f of Object.values(api)) f.mockReset()
	api.nodeTypes.mockImplementation(async () => {
		const nt = nodeTypesWithShuffle()
		nt.node_types = [...nt.node_types, ...datastoreDefs()]
		return { data: nt }
	})
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogueAnswer() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: { success: true, message: "ok", environments: [] } }))
	api.shuffleDatastoreCategories.mockImplementation(async () => categories())
	api.shuffleDatastoreKeys.mockImplementation(async () => keys())
})
afterEach(() => {
	for (const w of mounted.splice(0)) w.unmount()
	vi.useRealTimers()
	document.body.innerHTML = ""
})

async function setup(): Promise<ReturnType<typeof useCatalog>> {
	const catalog = useCatalog()
	catalog.setShuffleCustomer(() => who.value)
	await catalog.loadAll()
	await catalog.load("shuffle")
	return catalog
}

async function render(
	props: { purpose?: "browse" | "read" | "write" | "delete"; category?: string; keyPickable?: boolean } = {},
	opts: { open?: boolean } = {}
): Promise<{ w: VueWrapper; catalog: ReturnType<typeof useCatalog> }> {
	const catalog = await setup()
	const w = mount(ShuffleDatastoreBrowser, { props: { catalog, purpose: props.purpose ?? "browse", ...props }, attachTo: document.body })
	mounted.push(w)
	if (opts.open !== false) {
		await w.find("[data-test='ds-browser-toggle']").trigger("click")
		await flushPromises()
	}
	return { w, catalog }
}

async function pick(w: VueWrapper, category: string) {
	await w.find(`[data-test='ds-browser-category'][data-category='${category}']`).trigger("click")
	await flushPromises()
}

function keyRows(w: VueWrapper) {
	return w.findAll("[data-test='ds-browser-key']")
}

describe("shuffleDatastoreBrowser: when it asks (SB-17D)", () => {
	it("asks nothing until opened", async () => {
		const { w } = await render({}, { open: false })
		expect(api.shuffleDatastoreCategories).not.toHaveBeenCalled()
		expect(w.find("[data-test='ds-browser-toggle']").attributes("aria-expanded")).toBe("false")
		await w.find("[data-test='ds-browser-toggle']").trigger("click")
		await flushPromises()
		expect(api.shuffleDatastoreCategories).toHaveBeenCalledTimes(1)
		expect(api.shuffleDatastoreCategories.mock.calls[0][0]).toBe("acme")
		expect(api.shuffleDatastoreKeys).not.toHaveBeenCalled()
	})

	it("asks nothing without a customer, and says where one comes from", async () => {
		who.value = null
		const { w } = await render()
		expect(w.find("[data-test='ds-browser-no-customer']").exists()).toBe(true)
		expect(api.shuffleDatastoreCategories).not.toHaveBeenCalled()
	})

	it("asks nothing when the catalogue already says the org is shared, and says why", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: sharedStatus() }))
		const { w } = await render()
		expect(w.find("[data-test='ds-browser-unavailable']").text()).toBe(SHARED)
		expect(api.shuffleDatastoreCategories).not.toHaveBeenCalled()
		expect(w.find("[data-test='ds-browser-unavailable-retry']").exists()).toBe(false)
	})

	it("reads the categories once per customer: closing and opening again asks nothing", async () => {
		const { w } = await render()
		await w.find("[data-test='ds-browser-toggle']").trigger("click")
		await w.find("[data-test='ds-browser-toggle']").trigger("click")
		await flushPromises()
		expect(api.shuffleDatastoreCategories).toHaveBeenCalledTimes(1)
		await w.find("[data-test='ds-browser-refresh']").trigger("click")
		await flushPromises()
		expect(api.shuffleDatastoreCategories).toHaveBeenCalledTimes(2)
	})
})

describe("shuffleDatastoreBrowser: the categories (SB-17D)", () => {
	it("lists them with their counts (null: not seen) and the counts note once", async () => {
		const { w } = await render()
		const rows = w.findAll("[data-test='ds-browser-category']")
		expect(rows.map(r => r.attributes("data-category"))).toEqual(["copilot", "ops", "copilot_old", "api_tokens"])
		expect(rows.map(r => r.find("[data-test='ds-browser-seen']").text())).toEqual(["3 seen", NOT_SEEN_TEXT, "1 seen", "2 seen"])
		expect(rows[3].find("[data-test='ds-browser-values-hidden']").exists()).toBe(true)
		expect(w.findAll("[data-test='ds-browser-counts-note']")).toHaveLength(1)
		// RB-25: every key was counted (scan_full false): said so, never the server's fixed "may hold more"
		// Shuffle listed all 4 categories shown: no 'the others are named by its keys' clause
		expect(w.find("[data-test='ds-browser-counts-note']").text()).toBe(countsCompleteText(6))
		expect(w.find("[data-test='ds-browser-category-list']").attributes("role")).toBe("listbox")
		expect(w.find("[data-test='ds-browser-categories']").attributes("aria-live")).toBe("polite")
	})

	it("moves through them with the keyboard and picks with Enter", async () => {
		const { w } = await render()
		const list = w.find("[data-test='ds-browser-category-list']")
		await list.trigger("keydown", { key: "ArrowDown" })
		await list.trigger("keydown", { key: "Enter" })
		await flushPromises()
		expect(api.shuffleDatastoreKeys.mock.calls[0][1]).toBe("ops")
		await list.trigger("keydown", { key: "End" })
		expect(w.findAll("[data-test='ds-browser-category']")[3].attributes("tabindex")).toBe("0")
	})
})

describe("shuffleDatastoreBrowser: a category's keys (SB-17D)", () => {
	it("picking a category reads its first page; Load more sends the cursor as given and appends", async () => {
		api.shuffleDatastoreKeys.mockImplementationOnce(async () => keys({ next_cursor: "tok_A=", more: true }))
		api.shuffleDatastoreKeys.mockImplementationOnce(async () => keys({ keys: [keyRow({ key: "seen:2" })] }))
		const { w } = await render()
		await pick(w, "copilot")
		expect(api.shuffleDatastoreKeys.mock.calls[0].slice(0, 3)).toEqual(["acme", "copilot", { cursor: null }])
		expect(w.find("[data-test='ds-browser-keys-heading']").text()).toBe("Keys of copilot, newest first")
		await w.find("[data-test='ds-browser-more']").trigger("click")
		await flushPromises()
		expect(api.shuffleDatastoreKeys.mock.calls[1].slice(0, 3)).toEqual(["acme", "copilot", { cursor: "tok_A=" }])
		expect(keyRows(w).map(r => r.find(".rb-dsb-name").text())).toEqual(["seen:1", "seen:2"])
		expect(w.find("[data-test='ds-browser-more']").exists()).toBe(false)
	})

	it("an HTML preview stays literal text in the pre", async () => {
		const html = "<img src=x onerror=alert(1)>"
		api.shuffleDatastoreKeys.mockImplementation(async () => keys({ keys: [keyRow({ preview: html, value_kind: "text" })] }))
		const { w } = await render()
		await pick(w, "copilot")
		const pre = w.find("pre[data-test='ds-browser-preview']")
		expect(pre.text()).toBe(html)
		expect(pre.find("img").exists()).toBe(false)
		expect(w.find("[data-test='ds-browser-keys'] img").exists()).toBe(false)
	})

	it("each row: its time (local, UTC in the title and in view), its size, its kind; a cut preview and a long name say so", async () => {
		api.shuffleDatastoreKeys.mockImplementation(async () =>
			keys({ keys: [keyRow({ preview_truncated: true, key_truncated: true, value_bytes: 2048 }), keyRow({ key: "b", edited: null })] })
		)
		const { w } = await render()
		await pick(w, "copilot")
		const [a, b] = keyRows(w)
		const time = a.find("time[data-test='ds-browser-edited']")
		expect(time.attributes("datetime")).toBe("2023-11-14T22:13:20.000Z")
		expect(time.attributes("title")).toBe("UTC 2023-11-14T22:13:20.000Z")
		expect(a.find("[data-test='ds-browser-edited-utc']").text()).toBe("UTC 2023-11-14T22:13:20.000Z")
		expect(a.find("[data-test='ds-browser-size']").text()).toBe(`${(2048).toLocaleString()} bytes`)
		expect(a.find("[data-test='ds-browser-kind']").text()).toBe("JSON object")
		expect(a.find("[data-test='ds-browser-preview-cut']").text()).toBe(PREVIEW_CUT_TEXT)
		expect(a.find("[data-test='ds-browser-key-truncated']").exists()).toBe(true)
		expect(b.find("[data-test='ds-browser-edited']").text()).toBe("edited time not given")
		expect(b.find("[data-test='ds-browser-key-truncated']").exists()).toBe(false)
	})

	it("a hidden value shows Value hidden with the reason and size, never a preview", async () => {
		api.shuffleDatastoreKeys.mockImplementation(async () =>
			keys({ keys: [keyRow({ value_redacted: true, value_redacted_reason: DATASTORE_VALUE_HIDDEN, preview: "", value_kind: null })] })
		)
		const { w } = await render()
		await pick(w, "api_tokens")
		const row = keyRows(w)[0]
		expect(row.find("[data-test='ds-value-hidden']").exists()).toBe(true)
		expect(row.find("[data-test='ds-value-hidden-reason']").text()).toBe(hiddenReasonText(DATASTORE_VALUE_HIDDEN))
		expect(row.find("[data-test='ds-value-hidden-size']").text()).toBe("12 bytes")
		expect(row.find("pre").exists()).toBe(false)
	})

	it("an unreadable key is disabled with its reason and can't be picked; a readable one is used with its category", async () => {
		api.shuffleDatastoreKeys.mockImplementation(async () =>
			keys({ keys: [keyRow({ key: "bad", readable: false, read_problem: "This key can't be read by name" }), keyRow({ key: "good" })] })
		)
		const { w } = await render()
		await pick(w, "copilot")
		const [bad, good] = keyRows(w)
		expect(bad.attributes("aria-disabled")).toBe("true")
		expect(bad.find("[data-test='ds-browser-key-problem']").text()).toBe("This key can't be read by name")
		expect(bad.find("[data-test='ds-browser-use-hint']").exists()).toBe(false)
		await bad.trigger("click")
		expect(w.emitted("use")).toBeUndefined()
		expect(good.attributes("aria-disabled")).toBeUndefined()
		expect(good.find("[data-test='ds-browser-use-hint']").text()).toBe("Use in a read block")
		await good.trigger("click")
		expect(w.emitted("use")?.[0]).toEqual(["good", "copilot"])
		expect(w.find("[data-test='ds-browser-key-list']").attributes("aria-label")).toBe("Keys of copilot: pick one to use it in a read block")
	})

	it("says each page note once: skipped (neutral), the end, the shortened page, the order", async () => {
		api.shuffleDatastoreKeys.mockImplementation(async () =>
			keys({ skipped: 2, end_uncertain: true, end_note: "may not be the last key", page_shortened: true, page_note: "fewer keys", category_note: "default note" })
		)
		const { w } = await render()
		await pick(w, "copilot")
		const notes = w.findAll("[data-test='ds-browser-page-note']").map(n => n.text())
		expect(notes).toEqual(["2 listed entries were not this category's and aren't shown", "default note", "may not be the last key", "fewer keys", ORDER_NOTE])
	})
})

describe("shuffleDatastoreBrowser: failures (SB-17D)", () => {
	it("a shared org (409): the server's text alone, no list and no retry", async () => {
		const text = "This customer's Shuffle organization has sub-organizations, so CoPilot won't use it for this customer"
		api.shuffleDatastoreCategories.mockImplementation(async () => {
			throw refusal(409, { success: false, message: text, code: "shuffle_org_shared" })
		})
		const before = api.shuffleStatus.mock.calls.length
		const { w } = await render()
		expect(w.find("[data-test='ds-browser-shared']").text()).toBe(text)
		expect(w.find("[data-test='ds-browser-category-list']").exists()).toBe(false)
		expect(w.find("[data-test='ds-browser-retry']").exists()).toBe(false)
		// every other surface follows: the catalogue is read again
		expect(api.shuffleStatus.mock.calls.length).toBeGreaterThan(before)
	})

	it("an unconfirmed org (502): a calm notice with Try again, which asks again", async () => {
		api.shuffleDatastoreCategories.mockImplementationOnce(async () => {
			throw refusal(502, { success: false, message: ORG_FAMILY_UNKNOWN, code: "shuffle_org_unconfirmed" })
		})
		const { w } = await render()
		const f = w.find("[data-test='ds-browser-failure']")
		expect(f.attributes("data-kind")).toBe("unconfirmed")
		expect(f.attributes("role")).toBe("status")
		expect(f.find("[data-test='ds-browser-failure-text']").text()).toBe(ORG_FAMILY_UNKNOWN)
		await w.find("[data-test='ds-browser-retry']").trigger("click")
		await flushPromises()
		expect(api.shuffleDatastoreCategories).toHaveBeenCalledTimes(2)
		expect(w.find("[data-test='ds-browser-failure']").exists()).toBe(false)
		expect(w.findAll("[data-test='ds-browser-category']")).toHaveLength(4)
	})

	it("a rate limit (503): a countdown from retry_after_seconds, Try again only once it ends", async () => {
		vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] })
		api.shuffleDatastoreCategories.mockImplementationOnce(async () => {
			throw refusal(503, { success: false, message: "Shuffle is rate-limiting", code: "shuffle_rate_limited", retry_after_seconds: 12 })
		})
		const { w } = await render()
		const btn = () => w.find("[data-test='ds-browser-retry']")
		expect(btn().text()).toBe("Try again in 12 s")
		expect(btn().attributes("aria-disabled")).toBe("true")
		await btn().trigger("click")
		await flushPromises()
		expect(api.shuffleDatastoreCategories).toHaveBeenCalledTimes(1)
		vi.advanceTimersByTime(5000)
		await flushPromises()
		expect(btn().text()).toBe("Try again in 7 s")
		vi.advanceTimersByTime(7000)
		await flushPromises()
		expect(btn().text()).toBe("Try again")
		expect(btn().attributes("aria-disabled")).toBeUndefined()
		await btn().trigger("click")
		await flushPromises()
		expect(api.shuffleDatastoreCategories).toHaveBeenCalledTimes(2)
		expect(w.findAll("[data-test='ds-browser-category']")).toHaveLength(4)
	})

	it("a bad cursor on Load more: the server's text and Start again, which reads the first page again", async () => {
		api.shuffleDatastoreKeys.mockImplementationOnce(async () => keys({ next_cursor: "tok_A=", more: true }))
		api.shuffleDatastoreKeys.mockImplementationOnce(async () => {
			throw refusal(400, { success: false, message: "This page can't be continued; start again from the first page", code: "shuffle_datastore_cursor_invalid" })
		})
		const { w } = await render()
		await pick(w, "copilot")
		await w.find("[data-test='ds-browser-more']").trigger("click")
		await flushPromises()
		expect(w.find("[data-test='ds-browser-failure-text']").text()).toBe("This page can't be continued; start again from the first page")
		expect(w.find("[data-test='ds-browser-retry']").exists()).toBe(false)
		api.shuffleDatastoreKeys.mockImplementationOnce(async () => keys({ keys: [keyRow({ key: "fresh" })] }))
		await w.find("[data-test='ds-browser-start-again']").trigger("click")
		await flushPromises()
		expect(api.shuffleDatastoreKeys.mock.calls[2][2]).toEqual({ cursor: null })
		expect(keyRows(w).map(r => r.find(".rb-dsb-name").text())).toEqual(["fresh"])
		expect(w.find("[data-test='ds-browser-failure']").exists()).toBe(false)
	})

	it("shuffle_failed: the message with Try again; a failed Load more asks for the same page", async () => {
		api.shuffleDatastoreKeys.mockImplementationOnce(async () => keys({ next_cursor: "tok_B=", more: true }))
		api.shuffleDatastoreKeys.mockImplementationOnce(async () => {
			throw refusal(502, { success: false, message: "Shuffle didn't answer", code: "shuffle_failed" })
		})
		const { w } = await render()
		await pick(w, "copilot")
		await w.find("[data-test='ds-browser-more']").trigger("click")
		await flushPromises()
		const f = w.find("[data-test='ds-browser-failure']")
		expect(f.attributes("role")).toBe("alert")
		expect(f.find("[data-test='ds-browser-failure-text']").text()).toBe("Shuffle didn't answer")
		await w.find("[data-test='ds-browser-retry']").trigger("click")
		await flushPromises()
		expect(api.shuffleDatastoreKeys.mock.calls[2][2]).toEqual({ cursor: "tok_B=" })
		expect(keyRows(w)).toHaveLength(2)
	})

	it("too large: the text, no retry, the rows already read kept", async () => {
		const text = "Shuffle's answer for this datastore page is too large for CoPilot to read; read the key you need by name in a datastore read block"
		api.shuffleDatastoreKeys.mockImplementationOnce(async () => keys({ next_cursor: "tok_C=", more: true }))
		api.shuffleDatastoreKeys.mockImplementationOnce(async () => {
			throw refusal(502, { success: false, message: text, code: "shuffle_datastore_too_large" })
		})
		const { w } = await render()
		await pick(w, "copilot")
		await w.find("[data-test='ds-browser-more']").trigger("click")
		await flushPromises()
		expect(w.find("[data-test='ds-browser-failure-text']").text()).toBe(text)
		expect(w.find("[data-test='ds-browser-retry']").exists()).toBe(false)
		expect(keyRows(w)).toHaveLength(1)
	})

	it("a category refusal and a customer refusal: the server's text, no retry", async () => {
		api.shuffleDatastoreKeys.mockImplementationOnce(async () => {
			throw refusal(400, { success: false, message: "CoPilot doesn't read Shuffle's protected category", code: "shuffle_datastore_category_restricted" })
		})
		const { w } = await render()
		await pick(w, "copilot")
		expect(w.find("[data-test='ds-browser-failure']").attributes("data-kind")).toBe("category")
		expect(w.find("[data-test='ds-browser-retry']").exists()).toBe(false)
		api.shuffleDatastoreCategories.mockImplementationOnce(async () => {
			throw refusal(403, { success: false, message: "You can't use this customer", code: "customer_refused" })
		})
		await w.find("[data-test='ds-browser-refresh']").trigger("click")
		await flushPromises()
		const f = w.findAll("[data-test='ds-browser-failure']")[0]
		expect(f.text()).toBe("You can't use this customer")
	})
})

describe("shuffleDatastoreBrowser: another customer (SB-17D)", () => {
	it("aborts what was asked, drops what was read and ignores a late answer", async () => {
		let resolveAcme: (v: unknown) => void = () => {}
		let acmeSignal: AbortSignal | null = null
		api.shuffleDatastoreCategories.mockImplementationOnce(
			(_code: string, config: { signal: AbortSignal }) =>
				new Promise(resolve => {
					acmeSignal = config.signal
					resolveAcme = resolve
				})
		)
		const other = categories()
		other.data.categories = [{ name: "other_cat", keys_seen: 1, writable: false, deletable: false, values_hidden: false, uncategorised: false }]
		api.shuffleDatastoreCategories.mockImplementationOnce(async () => other)
		const { w } = await render()
		who.value = "globex"
		await flushPromises()
		expect(acmeSignal).not.toBeNull()
		expect((acmeSignal as AbortSignal | null)?.aborted).toBe(true)
		resolveAcme(categories())
		await flushPromises()
		expect(w.findAll("[data-test='ds-browser-category']").map(r => r.attributes("data-category"))).toEqual(["other_cat"])
		expect(api.shuffleDatastoreCategories.mock.calls[1][0]).toBe("globex")
	})

	it("drops the keys read for the last customer", async () => {
		const { w } = await render()
		await pick(w, "copilot")
		expect(keyRows(w)).toHaveLength(1)
		who.value = "globex"
		await flushPromises()
		expect(keyRows(w)).toHaveLength(0)
	})
})

describe("shuffleDatastoreBrowser: in a datastore block's config (SB-17D)", () => {
	it("a write lists only writable categories, and its keys as existing ones", async () => {
		const { w } = await render({ purpose: "write", category: "copilot" })
		expect(w.findAll("[data-test='ds-browser-category']").map(r => r.attributes("data-category"))).toEqual(["copilot"])
		expect(api.shuffleDatastoreKeys.mock.calls[0][1]).toBe("copilot")
		expect(w.find("[data-test='ds-browser-keys-heading']").text()).toBe(WRITE_KEYS_HEADING)
		await w.find("[data-test='ds-browser-category']").trigger("click")
		expect(w.emitted("pick-category")?.[0]).toEqual(["copilot"])
	})

	it("a delete lists only deletable categories and disables an undeletable key", async () => {
		api.shuffleDatastoreKeys.mockImplementation(async () =>
			keys({ keys: [keyRow({ key: "keep", deletable: false, delete_problem: "This key can't be deleted by name from CoPilot" })] })
		)
		const { w } = await render({ purpose: "delete", category: "" })
		expect(w.findAll("[data-test='ds-browser-category']").map(r => r.attributes("data-category"))).toEqual(["copilot", "copilot_old"])
		const row = keyRows(w)[0]
		expect(row.attributes("aria-disabled")).toBe("true")
		expect(row.find("[data-test='ds-browser-key-problem']").text()).toBe("This key can't be deleted by name from CoPilot")
		await row.trigger("click")
		expect(w.emitted("use")).toBeUndefined()
	})

	it("a typed category the local check refuses lists no keys", async () => {
		const { w } = await render({ purpose: "write", category: "ops" })
		expect(api.shuffleDatastoreKeys).not.toHaveBeenCalled()
		expect(w.find("[data-test='ds-browser-keys']").exists()).toBe(false)
	})

	it("keys shown for reference only are a plain list, never picked", async () => {
		const { w } = await render({ purpose: "read", category: "copilot", keyPickable: false })
		const list = w.find("[data-test='ds-browser-key-list']")
		expect(list.attributes("role")).toBe("list")
		await keyRows(w)[0].trigger("click")
		expect(w.emitted("use")).toBeUndefined()
	})
})

describe("shuffleDatastoreBrowser: nothing cut (SB-17D)", () => {
	it("renders no ellipsis and no clamp", async () => {
		api.shuffleDatastoreKeys.mockImplementation(async () => keys({ keys: [keyRow({ preview: "x".repeat(500), preview_truncated: true })] }))
		const { w } = await render()
		await pick(w, "copilot")
		const html = w.html()
		expect(html).not.toContain("…")
		expect(html).not.toMatch(/line-clamp|text-overflow|ellipsis/i)
		expect(w.find("pre[data-test='ds-browser-preview']").text()).toBe("x".repeat(500))
	})
})

describe("shuffleDatastoreBrowser: review follow-ups (SB-17D)", () => {
	it("counts not available: every category says so, never not seen or 0, and the note is kept", async () => {
		const answer = categories()
		answer.data.counts_available = false
		answer.data.counts_note = "Key counts are not available: Shuffle's answer was too large to count"
		answer.data.categories = answer.data.categories.map(c => ({ ...c, keys_seen: null }))
		api.shuffleDatastoreCategories.mockImplementation(async () => answer)
		const { w } = await render()
		const seen = w.findAll("[data-test='ds-browser-seen']").map(s => s.text())
		expect(seen).toEqual(Array.from({ length: 4 }).fill(COUNT_UNAVAILABLE_TEXT))
		expect(seen).not.toContain(NOT_SEEN_TEXT)
		expect(w.find("[data-test='ds-browser-counts-note']").text()).toBe("Key counts are not available: Shuffle's answer was too large to count")
	})

	it("refresh reads the categories again, and is ignored while they load", async () => {
		const { w } = await render()
		expect(api.shuffleDatastoreCategories).toHaveBeenCalledTimes(1)
		let release: (v: unknown) => void = () => {}
		api.shuffleDatastoreCategories.mockImplementationOnce(
			() =>
				new Promise(resolve => {
					release = resolve
				})
		)
		await w.find("[data-test='ds-browser-refresh']").trigger("click")
		await flushPromises()
		expect(api.shuffleDatastoreCategories).toHaveBeenCalledTimes(2)
		expect(w.find("[data-test='ds-browser-refresh']").attributes("aria-disabled")).toBe("true")
		await w.find("[data-test='ds-browser-refresh']").trigger("click")
		await flushPromises()
		expect(api.shuffleDatastoreCategories).toHaveBeenCalledTimes(2)
		release(categories())
		await flushPromises()
		expect(w.find("[data-test='ds-browser-refresh']").attributes("aria-disabled")).toBeUndefined()
		expect(w.findAll("[data-test='ds-browser-category']")).toHaveLength(4)
	})

	it("no Shuffle for this customer (409 no_shuffle): a calm notice with the server's text, no retry", async () => {
		api.shuffleDatastoreCategories.mockImplementation(async () => {
			throw refusal(409, { success: false, message: "This customer has no Shuffle organization", code: "no_shuffle" })
		})
		const { w } = await render()
		const f = w.find("[data-test='ds-browser-failure']")
		expect(f.attributes("data-kind")).toBe("no_shuffle")
		expect(f.attributes("role")).toBe("status")
		expect(f.find("[data-test='ds-browser-failure-text']").text()).toBe("This customer has no Shuffle organization")
		expect(w.find("[data-test='ds-browser-retry']").exists()).toBe(false)
		expect(w.find("[data-test='ds-browser-category-list']").exists()).toBe(false)
	})

	it("another customer evicts the last one's categories: back to the first, they are asked again", async () => {
		await render()
		expect(api.shuffleDatastoreCategories.mock.calls.map(c => c[0])).toEqual(["acme"])
		who.value = "globex"
		await flushPromises()
		who.value = "acme"
		await flushPromises()
		expect(api.shuffleDatastoreCategories.mock.calls.map(c => c[0])).toEqual(["acme", "globex", "acme"])
	})

	it("during a rate-limit wait nothing more is asked: another category waits for Try again, then reads its first page", async () => {
		vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] })
		api.shuffleDatastoreKeys.mockImplementationOnce(async () => {
			throw refusal(503, { success: false, message: "Shuffle is rate-limiting", code: "shuffle_rate_limited", retry_after_seconds: 10 })
		})
		const { w } = await render()
		await pick(w, "copilot")
		expect(api.shuffleDatastoreKeys).toHaveBeenCalledTimes(1)
		await pick(w, "ops")
		expect(api.shuffleDatastoreKeys).toHaveBeenCalledTimes(1)
		// the wait is still shown for the category picked, and Refresh waits too
		expect(w.find("[data-test='ds-browser-keys-heading']").text()).toBe("Keys of ops, newest first")
		expect(w.find("[data-test='ds-browser-failure']").attributes("data-kind")).toBe("rate_limited")
		expect(w.find("[data-test='ds-browser-refresh']").attributes("aria-disabled")).toBe("true")
		expect(w.find("[data-test='ds-browser-refresh-wait']").attributes("aria-hidden")).toBe("true")
		await w.find("[data-test='ds-browser-refresh']").trigger("click")
		await flushPromises()
		expect(api.shuffleDatastoreCategories).toHaveBeenCalledTimes(1)
		vi.advanceTimersByTime(10_000)
		await flushPromises()
		// nothing is retried by itself
		expect(api.shuffleDatastoreKeys).toHaveBeenCalledTimes(1)
		await w.find("[data-test='ds-browser-retry']").trigger("click")
		await flushPromises()
		expect(api.shuffleDatastoreKeys).toHaveBeenCalledTimes(2)
		expect(api.shuffleDatastoreKeys.mock.calls[1].slice(1, 3)).toEqual(["ops", { cursor: null }])
		expect(keyRows(w)).toHaveLength(1)
	})

	it("the countdown's seconds are hidden from screen readers; its end is said once", async () => {
		vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] })
		api.shuffleDatastoreCategories.mockImplementationOnce(async () => {
			throw refusal(503, { success: false, message: "Shuffle is rate-limiting", code: "shuffle_rate_limited", retry_after_seconds: 3 })
		})
		const { w } = await render()
		const wait = w.find("[data-test='ds-browser-retry-wait']")
		expect(wait.attributes("aria-hidden")).toBe("true")
		expect(wait.text()).toBe("in 3 s")
		expect(w.find("[data-test='ds-browser-wait-over']").exists()).toBe(false)
		vi.advanceTimersByTime(3000)
		await flushPromises()
		expect(w.find("[data-test='ds-browser-retry-wait']").exists()).toBe(false)
		expect(w.findAll("[data-test='ds-browser-wait-over']")).toHaveLength(1)
		expect(w.find("[data-test='ds-browser-wait-over']").text()).toBe("You can try again")
	})

	it("another kind of block with the same typed category is checked again at once (a read's category a write refuses)", async () => {
		const { w } = await render({ purpose: "read", category: "ops" })
		expect(api.shuffleDatastoreKeys.mock.calls[0][1]).toBe("ops")
		expect(w.find("[data-test='ds-browser-keys']").exists()).toBe(true)
		await w.setProps({ purpose: "write" })
		await flushPromises()
		expect(w.find("[data-test='ds-browser-keys']").exists()).toBe(false)
		expect(api.shuffleDatastoreKeys).toHaveBeenCalledTimes(1)
	})

	it("shuffle's uncategorised category reads the same in the list, the keys heading and the list's label", async () => {
		const answer = categories()
		answer.data.categories = [{ name: "default", keys_seen: 2, writable: false, deletable: false, values_hidden: false, uncategorised: true }]
		api.shuffleDatastoreCategories.mockImplementation(async () => answer)
		api.shuffleDatastoreKeys.mockImplementation(async () => keys({ category: "default" }))
		const { w } = await render()
		expect(w.find("[data-test='ds-browser-category'] .rb-dsb-name").text()).toBe(UNCATEGORISED_LABEL)
		await pick(w, "default")
		expect(w.find("[data-test='ds-browser-keys-heading']").text()).toBe(`Keys of ${UNCATEGORISED_LABEL}, newest first`)
		expect(w.find("[data-test='ds-browser-key-list']").attributes("aria-label")).toBe(`Keys of ${UNCATEGORISED_LABEL}: pick one to use it in a read block`)
		expect(api.shuffleDatastoreKeys.mock.calls[0][1]).toBe("default")
	})

	it("a write never offers a key whose shown name isn't the stored one", async () => {
		api.shuffleDatastoreKeys.mockImplementation(async () =>
			keys({ keys: [keyRow({ key: " abc", readable: false, read_problem: "A datastore read can't name this key exactly" })] })
		)
		const { w } = await render({ purpose: "write", category: "copilot" })
		const row = keyRows(w)[0]
		expect(row.attributes("aria-disabled")).toBe("true")
		expect(row.find("[data-test='ds-browser-key-problem']").text()).toBe("A datastore read can't name this key exactly")
		await row.trigger("click")
		expect(w.emitted("use")).toBeUndefined()
	})
})

describe("shuffleDatastoreBrowser: what the read counted and the default category (RB-25)", () => {
	it("a read that stopped at its cap shows the server's note with how many keys were read", async () => {
		const answer = categories()
		answer.data.scan_full = true
		answer.data.scanned = 500
		api.shuffleDatastoreCategories.mockResolvedValue(answer)
		const { w } = await render()
		expect(w.find("[data-test='ds-browser-counts-note']").text()).toBe(`${COUNTS_NOTE}${newestReadText(500)}`)
	})

	it("when Shuffle listed only some of the categories shown, the note says how many and that the others come from keys", async () => {
		const answer = categories()
		answer.data.listed_by_shuffle = 3
		api.shuffleDatastoreCategories.mockResolvedValue(answer)
		const { w } = await render()
		expect(w.find("[data-test='ds-browser-counts-note']").text()).toBe(`${countsCompleteText(6)}${listedByShuffleText(3, 4)}`)
	})

	it("in a block, a blank category lists the server's default category once the categories answer", async () => {
		const answer = categories()
		answer.data.default_category = "copilot_x"
		api.shuffleDatastoreCategories.mockResolvedValue(answer)
		await render({ purpose: "read", category: "" })
		await flushPromises()
		const calls = api.shuffleDatastoreKeys.mock.calls
		expect(calls.length).toBeGreaterThan(0)
		expect(calls[calls.length - 1][1]).toBe("copilot_x")
	})

	it("without a default from the server, a blank category lists copilot", async () => {
		const answer = categories()
		const { default_category: _d, ...rest } = answer.data
		api.shuffleDatastoreCategories.mockResolvedValue({ data: rest })
		await render({ purpose: "read", category: "" })
		await flushPromises()
		const calls = api.shuffleDatastoreKeys.mock.calls
		expect(calls.length).toBeGreaterThan(0)
		expect(calls.map(c => c[1])).toEqual(calls.map(() => "copilot"))
	})
})
