/**
 * SB-26D: the Shuffle files browser under "Read a Shuffle file"'s file id (read only). Nothing is asked until it opens,
 * and never without a customer; rows are shown newest first as sent, whole (a long name, a non-ASCII namespace), with
 * their size (exact bytes on hover), times (local and UTC), workflow, status and Shuffle's SHA-256; a readable file
 * picked is emitted, an unreadable one says why; the namespace filter sends exactly what the listing named; Load more
 * steps up to 50; the footer says what was skipped; every failure says the server's `message` with its one action.
 */
import type { VueWrapper } from "@vue/test-utils"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { flushPromises, mount } from "@vue/test-utils"
import { NSelect } from "naive-ui"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { resetMemoryPrefs } from "../prefs"
import { ORG_FAMILY_UNKNOWN } from "../shuffle"
import {
	FILES_LIST_REFUSED,
	FILES_NAMESPACE_INVALID,
	FILES_TOO_LARGE,
	FILES_UNSUPPORTED,
	NO_FILES_IN_NAMESPACE_TEXT,
	NO_FILES_TEXT,
	NOT_PICKABLE,
	ONLY_NEWEST_TEXT,
	SKIPPED_LABEL
} from "../shuffleFiles"
import ShuffleFilesBrowser from "../ShuffleFilesBrowser.vue"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueAnswer, nodeTypesWithShuffle, SHARED, sharedStatus, statusAnswer, workflowsAnswer } from "./fixtures/shuffle"
import { FILE_A, FILE_B, fileReadDef, fileRow, filesAnswer, ORDER_NOTE, refusal, SHA_A } from "./fixtures/shuffleFiles"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn(),
	shuffleStatus: vi.fn(),
	shuffleCatalogue: vi.fn(),
	shuffleWorkflows: vi.fn(),
	shuffleEnvironments: vi.fn(),
	listShuffleFiles: vi.fn()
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
const clipboard = vi.hoisted(() => ({ writeClipboard: vi.fn(async () => true) }))
vi.mock("../clipboard", () => clipboard)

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

const who = ref<string | null>("acme")
const mounted: VueWrapper[] = []

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	who.value = "acme"
	for (const f of Object.values(api)) f.mockReset()
	clipboard.writeClipboard.mockClear()
	api.nodeTypes.mockImplementation(async () => {
		const nt = nodeTypesWithShuffle()
		nt.node_types = [...nt.node_types, fileReadDef()]
		return { data: nt }
	})
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogueAnswer() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: { success: true, message: "ok", environments: [] } }))
	api.listShuffleFiles.mockImplementation(async () => filesAnswer())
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

async function render(props: { selected?: string | null } = {}, opts: { open?: boolean } = {}) {
	const catalog = await setup()
	const w = mount(ShuffleFilesBrowser, { props: { catalog, ...props }, attachTo: document.body })
	mounted.push(w)
	if (opts.open !== false) {
		await w.find("[data-test='sf-browser-toggle']").trigger("click")
		await flushPromises()
	}
	return { w, catalog }
}

function rows(w: VueWrapper) {
	return w.findAll("[data-test='sf-browser-row']")
}
function lastOpts(): unknown {
	return api.listShuffleFiles.mock.calls.at(-1)?.[1]
}

describe("shuffleFilesBrowser: when it asks (SB-26D)", () => {
	it("asks nothing until opened, then this customer's files", async () => {
		const { w } = await render({}, { open: false })
		expect(api.listShuffleFiles).not.toHaveBeenCalled()
		expect(w.find("[data-test='sf-browser-toggle']").attributes("aria-expanded")).toBe("false")
		await w.find("[data-test='sf-browser-toggle']").trigger("click")
		await flushPromises()
		expect(api.listShuffleFiles).toHaveBeenCalledTimes(1)
		expect(api.listShuffleFiles.mock.calls[0][0]).toBe("acme")
		expect(lastOpts()).toEqual({ namespace: null, limit: 20 })
	})

	it("asks nothing without a customer, and says where one comes from", async () => {
		who.value = null
		const { w } = await render()
		expect(w.find("[data-test='sf-browser-no-customer']").exists()).toBe(true)
		expect(api.listShuffleFiles).not.toHaveBeenCalled()
	})

	it("asks nothing when the catalogue already says the org is shared, and says why", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: sharedStatus() }))
		const { w } = await render()
		expect(w.find("[data-test='sf-browser-unavailable']").text()).toBe(SHARED)
		expect(api.listShuffleFiles).not.toHaveBeenCalled()
	})

	it("another customer drops what was read and asks again for it", async () => {
		const { w } = await render()
		expect(rows(w)).toHaveLength(2)
		api.listShuffleFiles.mockImplementationOnce(async () => filesAnswer({ files: [fileRow({ filename: "other.txt" })], count: 1, listed: 1 }))
		who.value = "globex"
		await flushPromises()
		expect(api.listShuffleFiles.mock.calls.at(-1)?.[0]).toBe("globex")
		expect(rows(w).map(r => r.find("[data-test='sf-browser-filename']").text())).toEqual(["other.txt"])
	})
})

describe("shuffleFilesBrowser: the rows (SB-26D)", () => {
	it("shows them as sent, newest first, whole, with size, times, workflow, status and SHA-256", async () => {
		const long = `${"q".repeat(300)}.csv`
		api.listShuffleFiles.mockImplementation(async () =>
			filesAnswer({ files: [fileRow({ filename: long }), ...filesAnswer().data.files.slice(1)] })
		)
		const { w } = await render()
		const all = rows(w)
		expect(all.map(r => r.attributes("data-id"))).toEqual([FILE_A, FILE_B])
		const a = all[0]
		expect(a.find("[data-test='sf-browser-filename']").text()).toBe(long)
		expect(a.text()).not.toContain("…")
		expect(a.find("[data-test='sf-browser-size']").text()).toBe("1.2 KB")
		expect(a.find("[data-test='sf-browser-size']").attributes("title")).toBe("1,234 bytes")
		expect(a.find("[data-test='sf-browser-type']").text()).toBe("text/csv")
		expect(a.find("[data-test='sf-browser-created']").attributes("datetime")).toBe("2026-11-30T10:00:00.000Z")
		expect(a.find("[data-test='sf-browser-created-utc']").text()).toBe("UTC 2026-11-30T10:00:00.000Z")
		expect(a.find("[data-test='sf-browser-updated-utc']").text()).toBe("UTC 2026-11-30T11:00:00.000Z")
		expect(a.find("[data-test='sf-browser-workflow']").text()).toBe("Workflow Weekly export")
		expect(a.find("[data-test='sf-browser-status']").text()).toBe("Active")
		expect(a.find("[data-test='sf-browser-sha256']").text()).toContain(SHA_A)
		const b = all[1]
		expect(b.find("[data-test='sf-browser-ns']").text()).toBe("Namespace Rapports-été")
		expect(b.find("[data-test='sf-browser-workflow']").text()).toBe("Workflow wf-9")
		expect(b.find("[data-test='sf-browser-sha256']").exists()).toBe(false)
	})

	it("copies Shuffle's SHA-256 whole", async () => {
		const { w } = await render()
		await rows(w)[0].find("[data-test='sf-browser-copy']").trigger("click")
		await flushPromises()
		expect(clipboard.writeClipboard).toHaveBeenCalledWith(SHA_A)
		expect(rows(w)[0].find("[data-test='sf-browser-copied']").exists()).toBe(true)
	})

	it("picking a readable file emits its id; an unreadable one emits nothing and says why", async () => {
		const { w } = await render()
		await rows(w)[0].find("[data-test='sf-browser-use']").trigger("click")
		expect(w.emitted("use")).toEqual([[FILE_A]])
		const b = rows(w)[1]
		expect(b.attributes("data-usable")).toBe("false")
		expect(b.find("[data-test='sf-browser-use']").attributes("aria-disabled")).toBe("true")
		expect(b.find("[data-test='sf-browser-problem']").text()).toBe(NOT_PICKABLE)
		await b.find("[data-test='sf-browser-use']").trigger("click")
		expect(w.emitted("use")).toHaveLength(1)
	})

	it("marks the block's own file as selected", async () => {
		const { w } = await render({ selected: ` ${FILE_A} ` })
		expect(rows(w)[0].find("[data-test='sf-browser-selected']").exists()).toBe(true)
		expect(rows(w)[0].find("[data-test='sf-browser-use']").attributes("aria-pressed")).toBe("true")
		expect(rows(w)[1].find("[data-test='sf-browser-selected']").exists()).toBe(false)
	})

	it("the footer: shown of listed, the skipped label, deleted ones and the server's note", async () => {
		api.listShuffleFiles.mockImplementation(async () => filesAnswer({ listed: 30, more: true, dropped: 4, inactive: 2 }))
		const { w } = await render()
		const lines = w.findAll("[data-test='sf-browser-footer']").map(n => n.text())
		expect(lines).toEqual(["2 of 30 files shown", `${SKIPPED_LABEL}: 4`, "2 deleted, not shown", ORDER_NOTE])
		expect(w.text()).not.toContain("not this organization's")
		expect(w.find("[data-test='sf-browser-more-text']").text()).toBe("28 more")
	})

	it("an empty listing says so", async () => {
		api.listShuffleFiles.mockImplementation(async () => filesAnswer({ files: [], count: 0, listed: 0, namespaces: [] }))
		const { w } = await render()
		expect(w.find("[data-test='sf-browser-empty']").exists()).toBe(true)
	})
})

describe("shuffleFilesBrowser: filters and Load more (SB-26D)", () => {
	it("a namespace picked is sent exactly as listed (non-ASCII too); cleared, none is sent", async () => {
		const { w } = await render()
		const ns = w.findAllComponents(NSelect)[0]
		expect(ns.props("options")).toEqual([
			{ label: "Rapports-été", value: "Rapports-été" },
			{ label: "reports", value: "reports" }
		])
		expect(ns.props("clearable")).toBe(true)
		ns.vm.$emit("update:value", "Rapports-été")
		await flushPromises()
		expect(lastOpts()).toEqual({ namespace: "Rapports-été", limit: 20 })
		w.findAllComponents(NSelect)[0].vm.$emit("update:value", null)
		await flushPromises()
		expect(lastOpts()).toEqual({ namespace: null, limit: 20 })
	})

	it("load more raises the limit to 40, then 50, then is gone", async () => {
		api.listShuffleFiles.mockImplementation(async () => filesAnswer({ listed: 60, more: true }))
		const { w } = await render()
		await w.find("[data-test='sf-browser-more']").trigger("click")
		await flushPromises()
		expect(lastOpts()).toEqual({ namespace: null, limit: 40 })
		await w.find("[data-test='sf-browser-more']").trigger("click")
		await flushPromises()
		expect(lastOpts()).toEqual({ namespace: null, limit: 50 })
		expect(w.find("[data-test='sf-browser-more']").exists()).toBe(false)
	})

	it("the page size select asks again with its limit", async () => {
		const { w } = await render()
		w.findAllComponents(NSelect)[1].vm.$emit("update:value", 50)
		await flushPromises()
		expect(lastOpts()).toEqual({ namespace: null, limit: 50 })
	})
})

describe("shuffleFilesBrowser: failures (SB-26D)", () => {
	it("a shared org (409): the server's text alone, no list and no retry; the catalogue is read again", async () => {
		const text = "This customer's Shuffle organization has sub-organizations, so CoPilot won't use it for this customer"
		api.listShuffleFiles.mockImplementation(async () => {
			throw refusal(409, { success: false, message: text, code: "shuffle_org_shared" })
		})
		const before = api.shuffleStatus.mock.calls.length
		const { w } = await render()
		const blocked = w.find("[data-test='sf-browser-blocked']")
		expect(blocked.text()).toBe(text)
		expect(blocked.attributes("data-kind")).toBe("shared")
		expect(w.find("[data-test='sf-browser-list']").exists()).toBe(false)
		expect(w.find("[data-test='sf-browser-retry']").exists()).toBe(false)
		expect(api.shuffleStatus.mock.calls.length).toBeGreaterThan(before)
	})

	it("no Shuffle (409): a calm notice, no list and no retry", async () => {
		api.listShuffleFiles.mockImplementation(async () => {
			throw refusal(409, { success: false, message: "This customer has no Shuffle organization", code: "no_shuffle" })
		})
		const { w } = await render()
		expect(w.find("[data-test='sf-browser-blocked']").text()).toBe("This customer has no Shuffle organization")
		expect(w.find("[data-test='sf-browser-blocked']").attributes("role")).toBe("status")
		expect(w.find("[data-test='sf-browser-retry']").exists()).toBe(false)
	})

	it("an unconfirmed org (502): Try again asks again", async () => {
		api.listShuffleFiles.mockImplementationOnce(async () => {
			throw refusal(502, { success: false, message: ORG_FAMILY_UNKNOWN, code: "shuffle_org_unconfirmed" })
		})
		const { w } = await render()
		const f = w.find("[data-test='sf-browser-failure']")
		expect(f.attributes("data-kind")).toBe("unconfirmed")
		expect(f.find("[data-test='sf-browser-failure-text']").text()).toBe(ORG_FAMILY_UNKNOWN)
		await w.find("[data-test='sf-browser-retry']").trigger("click")
		await flushPromises()
		expect(api.listShuffleFiles).toHaveBeenCalledTimes(2)
		expect(rows(w)).toHaveLength(2)
	})

	it("a rate limit (503): a countdown from retry_after_seconds, Try again only once it ends", async () => {
		vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] })
		api.listShuffleFiles.mockImplementationOnce(async () => {
			throw refusal(503, { success: false, message: "Shuffle is rate-limiting this organization; its files were not listed", code: "shuffle_rate_limited", retry_after_seconds: 12 })
		})
		const { w } = await render()
		const btn = () => w.find("[data-test='sf-browser-retry']")
		expect(w.find("[data-test='sf-browser-failure-text']").text()).toBe("Shuffle is rate-limiting this organization; its files were not listed")
		expect(btn().text()).toBe("Try again in 12 s")
		expect(btn().attributes("aria-disabled")).toBe("true")
		expect(w.find("[data-test='sf-browser-refresh']").exists()).toBe(false)
		await btn().trigger("click")
		await flushPromises()
		expect(api.listShuffleFiles).toHaveBeenCalledTimes(1)
		vi.advanceTimersByTime(5000)
		await flushPromises()
		expect(btn().text()).toBe("Try again in 7 s")
		vi.advanceTimersByTime(7000)
		await flushPromises()
		expect(btn().text()).toBe("Try again")
		expect(w.find("[data-test='sf-browser-wait-over']").text()).toBe("You can try again")
		await btn().trigger("click")
		await flushPromises()
		expect(api.listShuffleFiles).toHaveBeenCalledTimes(2)
		expect(rows(w)).toHaveLength(2)
	})

	it("each of the route's own refusals shows its server message, with Try again only where it helps", async () => {
		const cases: [string, string, number, boolean][] = [
			["shuffle_files_refused", FILES_LIST_REFUSED, 502, true],
			["shuffle_files_too_large", FILES_TOO_LARGE, 502, false],
			["shuffle_files_unsupported", FILES_UNSUPPORTED, 502, false],
			["customer_refused", "You can't use this customer", 403, false],
			["shuffle_failed", "Shuffle failed", 502, true]
		]
		for (const [code, message, status, retry] of cases) {
			api.listShuffleFiles.mockImplementationOnce(async () => {
				throw refusal(status, { success: false, message, code })
			})
			const { w } = await render()
			expect([code, w.find("[data-test='sf-browser-failure-text']").text()]).toEqual([code, message])
			expect([code, w.find("[data-test='sf-browser-retry']").exists()]).toEqual([code, retry])
			w.unmount()
		}
	})

	it("a namespace the server refused offers every namespace instead", async () => {
		const { w } = await render()
		api.listShuffleFiles.mockImplementationOnce(async () => {
			throw refusal(400, { success: false, message: FILES_NAMESPACE_INVALID, code: "shuffle_files_namespace_invalid" })
		})
		w.findAllComponents(NSelect)[0].vm.$emit("update:value", "reports")
		await flushPromises()
		expect(w.find("[data-test='sf-browser-failure-text']").text()).toBe(FILES_NAMESPACE_INVALID)
		// the rows of every namespace are not left usable under the namespace that failed
		expect(rows(w)).toHaveLength(0)
		expect(w.find("[data-test='sf-browser-use']").exists()).toBe(false)
		// the filter still offers the namespaces the last listing named
		expect(w.findAllComponents(NSelect)[0].props("options")).toEqual([
			{ label: "Rapports-été", value: "Rapports-été" },
			{ label: "reports", value: "reports" }
		])
		await w.find("[data-test='sf-browser-every-namespace']").trigger("click")
		await flushPromises()
		expect(lastOpts()).toEqual({ namespace: null, limit: 20 })
		expect(rows(w)).toHaveLength(2)
	})

	it("a 2xx answer saying success: false is a retryable failure with its message", async () => {
		api.listShuffleFiles.mockImplementationOnce(async () => ({ data: { success: false, message: "Shuffle said no" } }))
		const { w } = await render()
		expect(w.find("[data-test='sf-browser-failure-text']").text()).toBe("Shuffle said no")
		expect(w.find("[data-test='sf-browser-retry']").exists()).toBe(true)
	})
})

describe("shuffleFilesBrowser: untrusted text (SB-26D)", () => {
	it("binds no raw HTML and cuts nothing", () => {
		const src = readFileSync(join(__dirname, "../ShuffleFilesBrowser.vue"), "utf8")
		expect(src).not.toMatch(/v-html|innerHTML/)
		expect(src).not.toMatch(/line-clamp|text-overflow/)
	})

	it("shows markup in a name as text", async () => {
		api.listShuffleFiles.mockImplementation(async () => filesAnswer({ files: [fileRow({ filename: "<img src=x onerror=alert(1)>.csv" })], count: 1, listed: 1 }))
		const { w } = await render()
		expect(rows(w)[0].find("[data-test='sf-browser-filename']").text()).toBe("<img src=x onerror=alert(1)>.csv")
		expect(rows(w)[0].find("img").exists()).toBe(false)
	})
})

describe("shuffleFilesBrowser: review fixes (SB-26D)", () => {
	it("a failed reload of the same namespace (a larger page) keeps its rows", async () => {
		api.listShuffleFiles.mockImplementation(async () => filesAnswer({ listed: 60, more: true }))
		const { w } = await render()
		api.listShuffleFiles.mockImplementationOnce(async () => {
			throw refusal(502, { success: false, message: FILES_TOO_LARGE, code: "shuffle_files_too_large" })
		})
		await w.find("[data-test='sf-browser-more']").trigger("click")
		await flushPromises()
		expect(w.find("[data-test='sf-browser-failure-text']").text()).toBe(FILES_TOO_LARGE)
		expect(rows(w)).toHaveLength(2)
	})

	it("a rate limit held back while the namespace changes drops the other namespace's rows", async () => {
		vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] })
		const { w } = await render()
		api.listShuffleFiles.mockImplementationOnce(async () => {
			throw refusal(503, { success: false, message: "Shuffle is rate-limiting", code: "shuffle_rate_limited", retry_after_seconds: 30 })
		})
		await w.find("[data-test='sf-browser-refresh']").trigger("click")
		await flushPromises()
		expect(rows(w)).toHaveLength(2)
		w.findAllComponents(NSelect)[0].vm.$emit("update:value", "reports")
		await flushPromises()
		expect(rows(w)).toHaveLength(0)
	})

	it("an empty namespace says so and offers every namespace", async () => {
		const { w } = await render()
		api.listShuffleFiles.mockImplementationOnce(async () => filesAnswer({ files: [], count: 0, listed: 0, namespace: "reports" }))
		w.findAllComponents(NSelect)[0].vm.$emit("update:value", "reports")
		await flushPromises()
		expect(w.find("[data-test='sf-browser-empty']").text()).toContain(NO_FILES_IN_NAMESPACE_TEXT)
		await w.find("[data-test='sf-browser-empty-every']").trigger("click")
		await flushPromises()
		expect(lastOpts()).toEqual({ namespace: null, limit: 20 })
	})

	it("an empty listing of every namespace offers no namespace button", async () => {
		api.listShuffleFiles.mockImplementation(async () => filesAnswer({ files: [], count: 0, listed: 0, namespaces: [] }))
		const { w } = await render()
		expect(w.find("[data-test='sf-browser-empty']").text()).toContain(NO_FILES_TEXT)
		expect(w.find("[data-test='sf-browser-empty-every']").exists()).toBe(false)
	})

	it("past 50 files, says how to reach an older one", async () => {
		api.listShuffleFiles.mockImplementation(async () => filesAnswer({ listed: 312, more: true }))
		const { w } = await render()
		expect(w.find("[data-test='sf-browser-only-newest']").exists()).toBe(false)
		w.findAllComponents(NSelect)[1].vm.$emit("update:value", 50)
		await flushPromises()
		expect(w.find("[data-test='sf-browser-more']").exists()).toBe(false)
		expect(w.find("[data-test='sf-browser-more-text']").text()).toBe("310 more")
		expect(w.find("[data-test='sf-browser-only-newest']").text()).toBe(ONLY_NEWEST_TEXT)
	})
})

describe("shuffleFilesBrowser filters are named by their visible words (RB-33)", () => {
	function textOf(ids: string | undefined): string {
		return (ids ?? "")
			.split(/\s+/)
			.filter(Boolean)
			.map(id => document.getElementById(id)?.textContent?.trim() ?? "")
			.join(" ")
	}

	it("names the Namespace and Show selects by their labels, described by what they do", async () => {
		const { w } = await render()
		const ns = w.find("[data-test='sf-browser-namespace'] .n-base-selection-label")
		expect(ns.attributes("role")).toBe("combobox")
		expect(textOf(ns.attributes("aria-labelledby"))).toBe("Namespace")
		expect(textOf(ns.attributes("aria-describedby"))).toBe("Show only the files of one Shuffle namespace")
		const limit = w.find("[data-test='sf-browser-limit'] .n-base-selection-label")
		expect(limit.attributes("role")).toBe("combobox")
		expect(textOf(limit.attributes("aria-labelledby"))).toBe("Show")
		expect(textOf(limit.attributes("aria-describedby"))).toBe("How many files to show, newest first")
	})
})
