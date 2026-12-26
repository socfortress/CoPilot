import type { VueWrapper } from "@vue/test-utils"
import type { Router } from "vue-router"
/**
 * What to fix first (#1468) on the page: the rows in CoPilot's order, each opening to why it is there and what to do, the
 * filters it asks CoPilot for, what it says it doesn't know, a port opened from a customer or from the list of all of them,
 * which is as it was and where it was on the way back, and what a host sent shown as text.
 */
import type { AttackSurfaceFix } from "@/types/attack-surface"
import { flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider, NPagination, NSelect } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { createMemoryHistory, createRouter } from "vue-router"
import { routes } from "@/router/routes"
import { useCustomerFilterStore } from "@/stores/customer-filter"
import AttackSurfacePage from "../AttackSurfacePage.vue"
import AttackSurfaceServiceDrawer from "../AttackSurfaceServiceDrawer.vue"
import {
	assetDetail,
	customer,
	exposedAgent,
	fix,
	fixList,
	fixPlace,
	fixSoftware,
	ref,
	serviceDetail,
	softwareFix,
	vulnerability
} from "./fixtures"

const api = vi.hoisted(() => ({
	getRunner: vi.fn(),
	getGlobal: vi.fn(),
	getOverview: vi.fn(),
	getFixes: vi.fn(),
	getService: vi.fn(),
	getAsset: vi.fn()
}))
const customers = vi.hoisted(() => ({ getCustomers: vi.fn() }))
vi.mock("@/api", () => ({ default: { attackSurface: api, customers } }))

const DrawerStub = defineComponent({
	props: { show: Boolean },
	setup(props, { slots }) {
		return () => (props.show ? h("div", { "data-testid": "drawer" }, slots.default?.()) : null)
	}
})
const DrawerContentStub = defineComponent({
	setup(_props, { slots }) {
		return () => h("div", [slots.header?.(), slots.default?.()])
	}
})

let wrapper: VueWrapper | null = null

function current(): VueWrapper {
	if (!wrapper) throw new Error("render() first")
	return wrapper
}

const find = (testid: string) => current().find(`[data-testid=${testid}]`)
/** What an element says, as a browser shows it: spaces collapsed. */
const said = (testid: string) => find(testid).text().replace(/\s+/g, " ")
const rows = () => current().findAll("[data-testid^=attack-surface-fix-] > button")
const asked = () => api.getFixes.mock.calls.at(-1)?.[0]

async function render(path: string): Promise<Router> {
	const router = createRouter({ history: createMemoryHistory(), routes })
	await router.push(path)
	await router.isReady()
	wrapper = mount(defineComponent({ setup: () => () => h(NMessageProvider, null, () => h(AttackSurfacePage)) }), {
		global: {
			plugins: [router],
			stubs: {
				NDrawer: DrawerStub,
				Drawer: DrawerStub,
				NDrawerContent: DrawerContentStub,
				DrawerContent: DrawerContentStub
			}
		},
		attachTo: document.body
	})
	await flushPromises()
	return router
}

function select(testid: string) {
	return current()
		.findAllComponents(NSelect)
		.find(one => one.attributes("data-testid") === testid)
}

async function choose(testid: string, value: unknown) {
	select(testid)?.vm.$emit("update:value", value)
	await flushPromises()
}

async function open(fix: AttackSurfaceFix) {
	await find(`attack-surface-fix-${fix.kind}-${fix.id}`).find("button").trigger("click")
}

const RDP = fix()
const NGINX = softwareFix()

/** What the page was scrolled to, by its id: only what is in the page then. */
let shownAgain: string[] = []

beforeEach(() => {
	shownAgain = []
	Element.prototype.scrollIntoView = function (this: Element) {
		if (document.contains(this)) shownAgain.push(this.id)
	}
	setActivePinia(createPinia())
	vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-21T00:00:00Z") })
	for (const fn of [...Object.values(api), ...Object.values(customers)]) fn.mockReset()
	api.getRunner.mockRejectedValue(new Error("not asked here"))
	api.getGlobal.mockRejectedValue(new Error("not asked here"))
	api.getOverview.mockResolvedValue({
		data: { success: true, message: "", customers: [customer()], changes_days: 7 }
	})
	api.getFixes.mockResolvedValue({ data: fixList([NGINX, RDP]) })
	api.getService.mockResolvedValue({ data: { success: true, message: "", service: serviceDetail() } })
	api.getAsset.mockResolvedValue({ data: { success: true, message: "", asset: assetDetail() } })
	customers.getCustomers.mockResolvedValue({
		data: { success: true, message: "", customers: [{ customer_code: "ACME", customer_name: "Acme Corp" }] }
	})
})

afterEach(() => {
	wrapper?.unmount()
	wrapper = null
	document.body.innerHTML = ""
	vi.useRealTimers()
})

describe("what to fix first, of one customer", () => {
	it("is what a customer opens with: each thing to fix, how urgent it is, where and on which server", async () => {
		await render("/attack-surface?customer=ACME")
		expect(asked()).toMatchObject({ customer_codes: ["ACME"], limit: 25, offset: 0 })
		const [first, second] = rows().map(row => row.text().replace(/\s+/g, " "))
		expect(first).toMatch(
			/^P1 ?NGINX 1\.24\.0 is vulnerable ?2 ?high ?3 ?medium ?EPSS 4\.2% ?192\.0\.2\.10 ?443\/tcp ?and 1 more ?web-01 ?Critical$/
		)
		expect(second).toMatch(/^P2 ?Remote Desktop is open to the internet ?High ?192\.0\.2\.10 ?3389\/tcp ?web-01$/)
		// The arrow beside the priority says in words that it was raised.
		expect(rows()[0].find("[data-testid=priority-change]").attributes("aria-label")).toMatch(/^Raised one step/)
		expect(rows()[1].find("[data-testid=priority-change]").exists()).toBe(false)
		expect(find("attack-surface-fixes-customer").exists()).toBe(false)
	})

	it("opens a row to why it is that urgent, what to do and which of its vulnerabilities put it there", async () => {
		await render("/attack-surface?customer=ACME")
		expect(find("attack-surface-fix-detail").exists()).toBe(false)
		expect(rows()[0].attributes("aria-expanded")).toBe("false")
		await open(NGINX)
		expect(rows()[0].attributes("aria-expanded")).toBe("true")
		expect(find("attack-surface-fix-detail").attributes("id")).toBe(rows()[0].attributes("aria-controls"))
		expect(
			find("attack-surface-fix-reasons")
				.findAll("li")
				.map(item => item.text())
		).toEqual([
			"Starts at P2: one of its vulnerabilities is likelier than most to be exploited in the next 30 days (EPSS 4.2%).",
			"Raised one step: web-01 is Critical."
		])
		expect(said("attack-surface-fix-detail")).toContain(
			"Update it to a version that no longer has these vulnerabilities."
		)
		expect(said("attack-surface-fix-vulnerabilities")).toMatch(
			/^Likeliest to be exploited.*1 of 5\. Open a port to see the rest\.$/
		)
		expect(find("attack-surface-vulnerability").find("a").attributes("href")).toBe(
			"/agents/vulnerability-overview/web-01/CVE-2026-1001?package=nginx&version=1.24.0-2ubuntu7&customer=ACME&agent=014"
		)
		await open(NGINX)
		expect(find("attack-surface-fix-detail").exists()).toBe(false)
	})

	it("says of what attackers are known to exploit that they are, since when CISA lists it, and of ransomware", async () => {
		const flaws = [
			vulnerability({ epss: 0.0004, kev: { added: "2026-12-18", ransomware: true } }),
			vulnerability({ cve: "CVE-2026-1002", epss: null, kev: { added: "2024-01-31", ransomware: false } })
		]
		const software = fixSoftware({ kev: 2, listed: flaws, listed_by: "kev" })
		const known = softwareFix({ id: 8, start: "P1", basis: "kev", epss: 0.0004, change: null, software })
		api.getFixes.mockResolvedValue({ data: fixList([known, NGINX]) })
		await render("/attack-surface?customer=ACME")
		expect(rows()[0].text().replace(/\s+/g, " ")).toMatch(/is vulnerable ?Known exploited ?2 ?high/)
		expect(rows()[1].text()).not.toContain("Known exploited")

		await open(known)
		expect(find("attack-surface-fix-reasons").text()).toContain(
			"Starts at P1: attackers are known to exploit 2 of its vulnerabilities, which are on CISA's list."
		)
		expect(said("attack-surface-fix-vulnerabilities")).toMatch(/^Known to be exploited/)
		const [first, second] = current().findAll("[data-testid=attack-surface-vulnerability]")
		expect(first.text().replace(/\s+/g, " ")).toMatch(
			/^High ?CVE-2026-1001 ?Known exploited ?Ransomware ?CVSS 7\.5/
		)
		expect(first.find("[title*='since 12/18/2026']").text()).toBe("Known exploited")
		expect(second.text()).not.toContain("Ransomware")
		expect(second.find("[title*='since 01/31/2024']").text()).toBe("Known exploited")
	})

	it("says when it shows the worst of them, or those that were searched for", async () => {
		const bySeverity = softwareFix({ id: 8, software: fixSoftware({ listed_by: "severity" }) })
		const searched = softwareFix({ id: 9, software: fixSoftware({ listed_by: "search" }) })
		api.getFixes.mockResolvedValue({ data: fixList([bySeverity, searched]) })
		await render("/attack-surface?customer=ACME")
		await open(bySeverity)
		expect(said("attack-surface-fix-vulnerabilities")).toMatch(/^The worst vulnerabilities/)
		await open(bySeverity)
		await open(searched)
		expect(said("attack-surface-fix-vulnerabilities")).toMatch(/^What you searched for/)
	})

	it("says what the scans saw once for the ports that have it in common, and who is on them", async () => {
		const evidence = { port: 443, offers: ["TLS 1.0"] }
		const investigated = { triage_status: "investigating", triage_assignee: "rita" } as const
		const places = [
			fixPlace({ service_id: 1, port: 443, evidence }),
			fixPlace({
				service_id: 2,
				port: 443,
				evidence,
				asset: ref({ id: 7, value: "www.example.com" }),
				...investigated
			})
		]
		const weak = fix({
			title: "The service offers outdated encryption",
			places,
			places_total: 14,
			triage: { untriaged: 13, investigating: 1 }
		})
		api.getFixes.mockResolvedValue({ data: fixList([weak]) })
		await render("/attack-surface?customer=ACME")
		expect(rows()[0].text().replace(/\s+/g, " ")).toMatch(/and 13 more ?web-01 ?Investigating ?1 of 14 ?rita$/)
		await open(weak)
		const where = find("attack-surface-fix-places")
		expect(where.findAll("li").map(item => item.text().replace(/\s+/g, " "))).toEqual([
			"192.0.2.10 443/tcp opened 2 days ago",
			expect.stringMatching(/^www\.example\.com 443\/tcp ?Investigating ?rita ?opened 2 days ago$/)
		])
		expect(where.findAll("[data-testid=attack-surface-evidence]")).toHaveLength(1)
		expect(where.text()).toContain("2 of 14 open ports")
		expect(find("attack-surface-fix-places-more").exists()).toBe(false)
	})

	it("shows its first ports, and the rest that it has when asked", async () => {
		const places = Array.from({ length: 12 }, (_, index) => fixPlace({ service_id: index + 1, port: 8000 + index }))
		const listening = fix({ places, places_total: 214 })
		const few = fix({ id: 6, places: places.slice(0, 10), places_total: 10 })
		api.getFixes.mockResolvedValue({ data: fixList([listening, few]) })
		await render("/attack-surface?customer=ACME")
		await open(few)
		expect(find("attack-surface-fix-places").findAll("li")).toHaveLength(10)
		expect(said("attack-surface-fix-places")).not.toContain("open ports")
		await open(few)

		await open(listening)
		const shown = () => find("attack-surface-fix-places").findAll("li").length
		expect(shown()).toBe(10)
		expect(said("attack-surface-fix-places")).toMatch(/Show 2 more ?10 of 214 open ports$/)
		await find("attack-surface-fix-places-more").trigger("click")
		expect(shown()).toBe(12)
		expect(said("attack-surface-fix-places")).toMatch(/Show fewer ?12 of 214 open ports$/)
		await find("attack-surface-fix-places-more").trigger("click")
		expect(shown()).toBe(10)
	})

	it("says what people made of the address, and shows a level beside what has it", async () => {
		const places = [fixPlace({ triage_status: "accepted_risk", triage_assignee: "ana" })]
		const raised = { priority: "P1", change: "raised", criticality: "Critical" } as const
		const ofAddress = fix({ id: 1, places, triage: { accepted_risk: 1 }, ...raised, criticality_of: "192.0.2.10" })
		const ofServer = fix({ id: 2, ...raised })
		const ofAnother = fix({ id: 3, places_total: 2, ...raised, criticality_of: "shop.example.com" })
		const agents = ["a", "b", "c"].map(hostname => ({
			agent: exposedAgent({ hostname }),
			state: "matched" as const
		}))
		const ofTheFirst = fix({ id: 4, agents, agents_total: 3, ...raised })
		api.getFixes.mockResolvedValue({ data: fixList([ofAddress, ofServer, ofAnother, ofTheFirst]) })
		await render("/attack-surface?customer=ACME")
		const texts = rows().map(row => row.text().replace(/\s+/g, " "))
		expect(texts[0]).toMatch(/3389\/tcp ?Critical ?web-01 ?Accepted risk ?ana$/)
		expect(texts[1]).toMatch(/3389\/tcp ?web-01 ?Critical$/)
		expect(texts[2]).toMatch(/3389\/tcp ?and 1 more ?shop\.example\.com ?Critical ?web-01$/)
		expect(texts[3]).toMatch(/3389\/tcp ?a ?Critical ?, ?b ?and 1 more$/)
	})

	it("says who is on an address that nobody has triaged, on a narrow screen too", async () => {
		const taken = fix({ id: 1, places: [fixPlace({ triage_assignee: "ana" })] })
		api.getFixes.mockResolvedValue({ data: fixList([taken, RDP]) })
		await render("/attack-surface?customer=ACME")
		const cells = rows().map(row => row.element.lastElementChild)
		expect(cells[0]?.textContent).toContain("ana")
		expect(cells.map(cell => cell?.classList.contains("hidden"))).toEqual([false, true])
	})

	it("opens a port over the list, and reads the list again once something changed there", async () => {
		const router = await render("/attack-surface?customer=ACME")
		await open(RDP)
		await find("attack-surface-fix-place-3").trigger("click")
		await flushPromises()
		expect(router.currentRoute.value.query).toEqual({ customer: "ACME", service: "3" })
		expect(api.getService).toHaveBeenCalledWith("ACME", 3, expect.any(AbortSignal))
		expect(api.getFixes).toHaveBeenCalledTimes(1)
		current().findComponent(AttackSurfaceServiceDrawer).vm.$emit("changed")
		await flushPromises()
		expect(api.getFixes).toHaveBeenCalledTimes(2)
		// Still open behind it.
		expect(find("attack-surface-fix-detail").exists()).toBe(true)
	})

	it("goes back to that port once nothing is open over the list any more", async () => {
		const router = await render("/attack-surface?customer=ACME")
		await open(RDP)
		await find("attack-surface-fix-place-3").trigger("click")
		await flushPromises()
		// From the port to its address, and back.
		await router.push({ query: { customer: "ACME", asset: "1" } })
		await flushPromises()
		router.back()
		await vi.waitFor(() => expect(router.currentRoute.value.query.service).toBe("3"))
		await flushPromises()
		expect(shownAgain).toEqual([])
		await router.replace({ query: { customer: "ACME" } })
		await flushPromises()
		expect(shownAgain).toEqual(["attack-surface-fix-exposure-5-on-3"])

		// Only what was opened from the list leads back to it.
		await router.push({ query: { customer: "ACME", asset: "1" } })
		await router.replace({ query: { customer: "ACME" } })
		await flushPromises()
		expect(shownAgain).toHaveLength(1)
	})

	it("says it when nobody knows the server, or nobody has confirmed it", async () => {
		const unknown = fix({ id: 1, agents: [], agents_total: 0 })
		const suggested = fix({ id: 2, agents: [{ agent: exposedAgent(), state: "suggested" }] })
		const many = fix({
			id: 3,
			agents: ["a", "b", "c"].map(hostname => ({ agent: exposedAgent({ hostname }), state: "matched" })),
			agents_total: 40
		})
		api.getFixes.mockResolvedValue({ data: fixList([unknown, suggested, many]) })
		await render("/attack-surface?customer=ACME")
		const texts = rows().map(row => row.text().replace(/\s+/g, " "))
		expect(texts[0]).toMatch(/Server not known$/)
		expect(texts[1]).toMatch(/web-01 ?suggested$/)
		expect(texts[2]).toMatch(/a ?, ?b ?and 38 more$/)
		await open(many)
		expect(said("attack-surface-fix-detail")).toMatch(/Servers ?a ?, ?b ?, ?c ?and 37 more$/)
	})

	it("shows what hosts and people wrote as text, with its hidden characters shown", async () => {
		const hostile = "<img src=x onerror=alert(1)>\u202Etxt.exe"
		const agent = exposedAgent({ hostname: hostile })
		const row = softwareFix({
			software: fixSoftware({ names: [hostile] }),
			criticality_of: `www.${hostile}`,
			agents: [{ agent, state: "matched" }],
			places: [fixPlace({ asset: ref({ value: hostile }), triage_assignee: hostile })]
		})
		api.getFixes.mockResolvedValue({ data: fixList([row]) })
		await render("/attack-surface?customer=ACME")
		await open(row)
		expect(said("attack-surface-fixes")).toContain("<img src=x onerror=alert(1)>⟨U+202E⟩txt.exe is Critical")
		expect(find("attack-surface-fixes").find("img").exists()).toBe(false)
		expect(document.body.textContent).not.toContain("\u202E")
	})
})

describe("the list itself", () => {
	it("asks CoPilot for what is picked, from the first page on", async () => {
		api.getFixes.mockResolvedValue({
			data: fixList([NGINX, RDP], { total: 60, priorities: { P1: 12, P2: 48, P3: 0, P4: 0, P5: 0 } })
		})
		await render("/attack-surface?customer=ACME")
		expect(said("attack-surface-fixes-P1")).toMatch(/^P1 ?12$/)
		expect(find("attack-surface-fixes-P1").attributes("aria-pressed")).toBe("false")
		current().findComponent(NPagination).vm.$emit("update:page", 3)
		await flushPromises()
		expect(asked()).toMatchObject({ offset: 50 })

		await find("attack-surface-fixes-P1").trigger("click")
		await flushPromises()
		expect(asked()).toMatchObject({ priority: ["P1"], offset: 0 })
		expect(find("attack-surface-fixes-P1").attributes("aria-pressed")).toBe("true")
		await choose("attack-surface-fixes-kind", "software")
		expect(asked()).toMatchObject({ kind: "software" })
		expect(said("attack-surface-fixes-triage")).toContain("Any triage")
		expect(
			select("attack-surface-fixes-triage")
				?.props("options")
				?.map(({ label }) => label)
		).toEqual(["Untriaged", "Investigating", "Expected", "Accepted risk", "Not the customer's"])
		await choose("attack-surface-fixes-triage", ["untriaged", "investigating"])
		expect(asked()).toMatchObject({ triage: ["untriaged", "investigating"] })
		await find("attack-surface-fixes").find("input[placeholder^=Address]").setValue(" CVE-2026-1001 ")
		await vi.waitFor(() => expect(asked()).toMatchObject({ q: "CVE-2026-1001" }))
		expect(asked()).toMatchObject({
			priority: ["P1"],
			kind: "software",
			triage: ["untriaged", "investigating"],
			offset: 0
		})
	})

	it("goes back to the last page that is there", async () => {
		api.getFixes.mockResolvedValue({ data: fixList([NGINX], { total: 60 }) })
		await render("/attack-surface?customer=ACME")
		api.getFixes.mockResolvedValue({ data: fixList([], { total: 26 }) })
		current().findComponent(NPagination).vm.$emit("update:page", 3)
		await flushPromises()
		expect(asked()).toMatchObject({ offset: 25 })
	})

	it("says that nothing has been found yet, or what it can't tell", async () => {
		api.getFixes.mockResolvedValue({ data: fixList([], { open_ports: 0 }) })
		await render("/attack-surface?customer=ACME")
		expect(said("attack-surface-fixes")).toContain("CoPilot knows of no open ports yet")
		wrapper?.unmount()
		api.getFixes.mockResolvedValue({ data: fixList([NGINX, RDP]) })
		await render("/attack-surface?customer=ACME")
		expect(find("attack-surface-fixes-notes").exists()).toBe(false)
		wrapper?.unmount()
		const unsure = { unknown_ports: 5, unscanned_ports: 3, has_epss: false, has_kev: false }
		api.getFixes.mockResolvedValue({ data: fixList([], unsure) })
		await render("/attack-surface?customer=ACME")
		expect(said("attack-surface-fixes")).toContain("Nothing to fix that CoPilot knows of")
		expect(
			find("attack-surface-fixes-notes")
				.findAll("span")
				.map(note => note.text())
		).toEqual([
			"CoPilot can't tell whether the software behind 5 of the 12 open ports is vulnerable: no agent is confirmed there, it isn't known what answers, or Wazuh lists nothing at all for its agent.",
			"No scan has looked at 3 more open ports for weeks, so what is there isn't in this list.",
			"CoPilot has no recent copy of CISA's list of known exploited vulnerabilities, so what is on it may not be marked here.",
			"CoPilot has no EPSS scores for the vulnerable software here, so it is ranked by its severity alone, unless attackers are known to exploit it."
		])
		await find("attack-surface-fixes-P2").trigger("click")
		await flushPromises()
		expect(said("attack-surface-fixes")).toContain("Nothing matches the filters")
		await find("attack-surface-fixes-P2").trigger("click")
		await flushPromises()
		expect(said("attack-surface-fixes")).toContain("Nothing to fix that CoPilot knows of")
		await choose("attack-surface-fixes-triage", ["investigating"])
		expect(said("attack-surface-fixes")).toContain("Nothing matches the filters")
	})

	it("says that it couldn't be read, and never that there is nothing to fix", async () => {
		api.getFixes.mockRejectedValue(new Error("The list took too long"))
		await render("/attack-surface?customer=ACME")
		expect(said("attack-surface-fixes")).toContain("The list took too long.")
		expect(said("attack-surface-fixes")).not.toContain("Nothing to fix")
	})

	it("doesn't say so of the next question either, when nothing was the answer to the last", async () => {
		api.getFixes.mockResolvedValue({ data: fixList([]) })
		await render("/attack-surface?view=fixes")
		expect(said("attack-surface-fixes")).toContain("Nothing to fix that CoPilot knows of")
		api.getFixes.mockRejectedValue(new Error("The list took too long"))
		await choose("attack-surface-fixes-customer", ["ACME"])
		expect(said("attack-surface-fixes")).toContain("The list took too long.")
		expect(said("attack-surface-fixes")).not.toContain("Nothing")
	})

	it("shows the answer to the last question, though an earlier one is answered later", async () => {
		await render("/attack-surface?customer=ACME")
		let answer: (list: unknown) => void = () => {}
		api.getFixes.mockReturnValueOnce(new Promise(resolve => (answer = resolve)))
		await choose("attack-surface-fixes-kind", "software")
		api.getFixes.mockResolvedValue({ data: fixList([RDP]) })
		await choose("attack-surface-fixes-kind", "exposure")
		answer({ data: fixList([NGINX]) })
		await flushPromises()
		expect(rows().map(row => row.text())).toEqual([expect.stringContaining("Remote Desktop is open")])
	})
})

describe("what to fix first, of every customer", () => {
	it("is the other view of the page, and says whose each thing is", async () => {
		const theirs = fix({ id: 9, customer_code: "GLOBEX", customer_name: null })
		api.getFixes.mockResolvedValue({ data: fixList([NGINX, theirs]) })
		const router = await render("/attack-surface")
		expect(api.getFixes).not.toHaveBeenCalled()
		await find("attack-surface-views").findAll(".n-tabs-tab")[1].trigger("click")
		await flushPromises()
		expect(router.currentRoute.value.query).toEqual({ view: "fixes" })
		expect(asked()).toMatchObject({ customer_codes: [] })
		expect(find("attack-surface-overview").exists()).toBe(false)
		expect(rows()[0].text()).toContain("Acme Corp")
		expect(rows()[1].text()).toContain("GLOBEX")
	})

	it("begins with the sidebar's customers, and follows them", async () => {
		const sidebar = useCustomerFilterStore()
		sidebar.setSelected(["ACME"])
		await render("/attack-surface?view=fixes")
		expect(asked()).toMatchObject({ customer_codes: ["ACME"] })
		sidebar.setSelected([])
		await vi.waitFor(() => expect(asked()).toMatchObject({ customer_codes: [] }))
		await choose("attack-surface-fixes-customer", ["GLOBEX"])
		expect(asked()).toMatchObject({ customer_codes: ["GLOBEX"] })
	})

	it("is as it was after a look at one of its ports, but read again", async () => {
		const router = await render("/attack-surface?view=fixes")
		await choose("attack-surface-fixes-kind", "exposure")
		await open(RDP)
		await find("attack-surface-fix-place-3").trigger("click")
		await flushPromises()
		expect(router.currentRoute.value.query).toEqual({ view: "fixes", customer: "ACME", service: "3" })
		expect(find("drawer").exists()).toBe(true)
		expect(find("attack-surface-customer").exists()).toBe(true)
		expect(shownAgain).toEqual([])

		// The customer's own list was read too.
		const before = api.getFixes.mock.calls.length
		router.back()
		await vi.waitFor(() => expect(router.currentRoute.value.query).toEqual({ view: "fixes" }))
		await flushPromises()
		expect(find("attack-surface-customer").exists()).toBe(false)
		expect(find("attack-surface-fix-detail").exists()).toBe(true)
		expect(api.getFixes).toHaveBeenCalledTimes(before + 1)
		expect(asked()).toMatchObject({ customer_codes: [], kind: "exposure" })
		expect(shownAgain).toEqual(["attack-surface-fix-exposure-5-on-3"])
	})

	it("leads back to the port when its drawer was closed before", async () => {
		const router = await render("/attack-surface?view=fixes")
		await open(RDP)
		await find("attack-surface-fix-place-3").trigger("click")
		await flushPromises()
		await router.replace({ query: { view: "fixes", customer: "ACME" } })
		await flushPromises()
		expect(find("drawer").exists()).toBe(false)
		expect(shownAgain).toEqual([])
		await find("attack-surface-back").trigger("click")
		await flushPromises()
		expect(router.currentRoute.value.query).toEqual({ view: "fixes" })
		expect(shownAgain).toEqual(["attack-surface-fix-exposure-5-on-3"])
	})

	it("is where the way back from a customer leads, when that is where it was opened", async () => {
		const router = await render("/attack-surface?view=fixes&customer=ACME&tab=scans")
		await find("attack-surface-back").trigger("click")
		await flushPromises()
		expect(router.currentRoute.value.query).toEqual({ view: "fixes" })
		expect(find("attack-surface-fixes").exists()).toBe(true)
	})
})
