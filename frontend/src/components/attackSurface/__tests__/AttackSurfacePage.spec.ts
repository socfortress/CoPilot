import type { VueWrapper } from "@vue/test-utils"
/**
 * Exposure → Attack Surface (#1468): every customer the caller may see, a customer opened from its row and
 * its keys dropped on the way back, a service opened from the URL with what its host sent shown as text,
 * the Nmap notice, an analyst given no admin controls, the next window by the customer's clocks, a stopped
 * scan told from its end, what the deployment's switch changes, and a public source named for what it found.
 */
import type { Router } from "vue-router"
import type { AttackSurfaceCustomer } from "@/types/attack-surface"
import { flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider, NSelect } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { createMemoryHistory, createRouter } from "vue-router"
import { routes } from "@/router/routes"
import { useAuthStore } from "@/stores/auth"
import { AuthUserRole } from "@/types/auth"
import AttackSurfacePage from "../AttackSurfacePage.vue"
import {
	asset,
	assetDetail,
	counts,
	customer,
	finding,
	fixList,
	HOSTILE_TITLE,
	rated,
	ref,
	scan,
	scanDetail,
	serviceDetail
} from "./fixtures"

const api = vi.hoisted(() => ({
	getRunner: vi.fn(),
	getGlobal: vi.fn(),
	setGlobal: vi.fn(),
	getOverview: vi.fn(),
	getRuns: vi.fn(),
	getAssets: vi.fn(),
	getServices: vi.fn(),
	getFindings: vi.fn(),
	getEvents: vi.fn(),
	getFixes: vi.fn(),
	startScan: vi.fn(),
	getScan: vi.fn(),
	cancelScan: vi.fn(),
	getAsset: vi.fn(),
	recheckAsset: vi.fn(),
	setTriage: vi.fn(),
	setCriticality: vi.fn(),
	dismissAsset: vi.fn(),
	restoreAsset: vi.fn(),
	getService: vi.fn(),
	setAgents: vi.fn()
}))
vi.mock("@/api", () => ({ default: { attackSurface: api } }))

// The drawers, rendered in place while open.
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

const GLOBEX = customer({
	customer_code: "GLOBEX",
	customer_name: "Globex",
	set_up: false,
	blocked_by: ["customer_off", "not_acknowledged"],
	last_scan: null,
	open_findings: counts(),
	vulnerable_ports: rated(),
	candidates: 0,
	changes: 0
})

let wrapper: VueWrapper | null = null

function current(): VueWrapper {
	if (!wrapper) throw new Error("render() first")
	return wrapper
}

async function render(path: string): Promise<Router> {
	const router = createRouter({ history: createMemoryHistory(), routes })
	await router.push(path)
	await router.isReady()
	wrapper = mount(defineComponent({ setup: () => () => h(NMessageProvider, null, () => h(AttackSurfacePage)) }), {
		global: {
			plugins: [router],
			stubs: { NDrawer: DrawerStub, Drawer: DrawerStub, NDrawerContent: DrawerContentStub, DrawerContent: DrawerContentStub }
		},
		attachTo: document.body
	})
	await flushPromises()
	return router
}

function overview(...customers: AttackSurfaceCustomer[]) {
	return { data: { success: true, message: "", customers, changes_days: 7 } }
}

/** What an element says, as a browser shows it: spaces collapsed. */
function said(testid: string): string {
	return current().find(`[data-testid=${testid}]`).text().replace(/\s+/g, " ")
}

function signInAs(role: AuthUserRole) {
	useAuthStore().user = { access_token: "t", username: "someone", email: "", role }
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
	api.getRunner.mockResolvedValue({
		data: {
			success: true,
			message: "",
			problem: null,
			runner: {
				runner_version: "0.2.0",
				nmap_version: "7.993",
				running: 0,
				max_concurrent: 2,
				packet_budget: 2000,
				process_rate: 300,
				public_addresses: ["198.51.100.7"],
				warnings: []
			}
		}
	})
	api.getGlobal.mockResolvedValue({ data: { success: true, message: "", scanning_enabled: true, updated_at: null, updated_by_username: null } })
	api.getOverview.mockImplementation(async (codes?: string[]) => ({
		data: { success: true, message: "", customers: [customer(), GLOBEX].filter(item => !codes || codes.includes(item.customer_code)), changes_days: 7 }
	}))
	api.getAssets.mockResolvedValue({ data: { success: true, message: "", assets: [asset()], total: 1 } })
	api.getServices.mockResolvedValue({ data: { success: true, message: "", services: [serviceDetail()], total: 1 } })
	api.getFindings.mockResolvedValue({
		data: { success: true, message: "", findings: [], total: 0, severities: counts(), rules: [] }
	})
	api.getEvents.mockResolvedValue({ data: { success: true, message: "", events: [], more: false } })
	api.getFixes.mockResolvedValue({ data: fixList() })
})

afterEach(() => {
	wrapper?.unmount()
	wrapper = null
	document.body.innerHTML = ""
	vi.useRealTimers()
})

describe("the Attack Surface page", () => {
	it("lists every customer the caller may see, where each stands, and credits Nmap", async () => {
		await render("/attack-surface")
		expect(api.getOverview).toHaveBeenCalledWith()
		const acme = current().find("[data-testid=attack-surface-row-ACME]")
		expect(acme.text()).toContain("Acme Corp")
		expect(acme.text()).toContain("On")
		expect(acme.text()).toContain("4 high")
		expect(current().find("[data-testid=attack-surface-row-GLOBEX]").text()).toContain("Not set up")
		expect(current().find("[data-testid=attack-surface-runner-version]").text()).toBe("copilot-easm 0.2.0 · Nmap 7.993")

		const notice = current().find("[data-testid=attack-surface-nmap-notice]")
		// As a browser shows it: spaces collapsed.
		expect(notice.text().replace(/\s+/g, " ")).toBe("Port scanning by the Nmap Security Scanner, https://nmap.org")
		const link = notice.find("a")
		expect(link.attributes()).toMatchObject({ href: "https://nmap.org", target: "_blank", rel: "noopener noreferrer" })
	})

	it("names a held customer's state in a word or two, with why on hover, and words each value of a row", async () => {
		api.getOverview.mockResolvedValue({
			data: {
				success: true,
				message: "",
				customers: [customer(), customer({ customer_code: "PAUSED", customer_name: "Paused Co", blocked_by: ["deployment_off"] })],
				changes_days: 7
			}
		})
		const router = await render("/attack-surface")
		const paused = current().find("[data-testid=attack-surface-row-PAUSED] .n-tag")
		expect(paused.text()).toBe("Paused")
		expect(paused.attributes("title")).toBe("External scanning is switched off for this CoPilot.")
		expect(current().find("[data-testid=attack-surface-row-ACME] .n-tag").attributes("title")).toBeUndefined()

		// Below the breakpoint a row wraps, so its values carry their own words (hidden in the table). A
		// number and its words are two elements, spaced by the flex gap, so the text has no space there.
		const acme = current().find("[data-testid=attack-surface-row-ACME]").text().replace(/\s+/g, " ")
		expect(acme).toMatch(/5 ?changes in 7 days/)
		expect(acme).toContain("Next window")

		await router.push({ query: { customer: "ACME", tab: "assets" } })
		await flushPromises()
		const row = current().find("[data-testid=attack-surface-asset-1]").text().replace(/\s+/g, " ")
		expect(row).toMatch(/Criticality.*2 ?open ports.*Seen /)
	})

	it("opens a customer from its row, and drops its keys on the way back to every customer", async () => {
		const router = await render("/attack-surface")
		await current().find("[data-testid=attack-surface-row-ACME]").trigger("click")
		await flushPromises()
		expect(router.currentRoute.value.query).toEqual({ customer: "ACME" })
		expect(api.getOverview).toHaveBeenLastCalledWith(["ACME"])
		// What to fix first is what a customer opens with.
		expect(api.getFixes.mock.calls[0][0]).toMatchObject({ customer_codes: ["ACME"] })
		expect(api.getAssets).not.toHaveBeenCalled()

		await router.push({ query: { customer: "ACME", tab: "services", service: "2" } })
		await flushPromises()
		await current().find("[data-testid=attack-surface-back]").trigger("click")
		await flushPromises()
		expect(router.currentRoute.value.query).toEqual({})
		expect(current().find("[data-testid=attack-surface-overview]").exists()).toBe(true)
	})

	it("shows what a service's host sent as text, its hidden characters shown and its markup never rendered", async () => {
		api.getService.mockResolvedValue({
			data: {
				success: true,
				message: "",
				service: serviceDetail({
					asset: ref({ kind: "dns_domain", value: "www.example.com" }),
					http: { scheme: "https", status_code: 200, title: HOSTILE_TITLE, location: "javascript:alert(1)" },
					scripts: [{ id: "http-title", outcome: "output", output: "Site: \u202Efdp.exe" }]
				})
			}
		})
		const exposures = [
			finding({ service_id: 2, port: 443 }),
			finding({ id: 6, service_id: 2, port: 443, title: "A resolved one", status: "resolved" }),
			finding({ id: 7, title: "Another port's" })
		]
		api.getAsset.mockResolvedValue({ data: { success: true, message: "", asset: assetDetail({ findings: exposures }) } })
		await render("/attack-surface?customer=ACME&tab=services&service=2")
		expect(api.getService).toHaveBeenCalledWith("ACME", 2, expect.any(AbortSignal))

		const web = current().find("[data-testid=attack-surface-service-web]")
		expect(web.text()).toContain("<img src=x onerror=alert(1)> Welcome ⟨U+202E⟩txt.exe")
		expect(web.find("img").exists()).toBe(false)
		// A location is shown, never a link.
		expect(web.text()).toContain("javascript:alert(1)")
		expect(web.find("a").exists()).toBe(false)

		const scripts = current().find("[data-testid=attack-surface-service-scripts]")
		expect(scripts.find("pre").text()).toBe("Site: ⟨U+202E⟩fdp.exe")
		// Of its asset's exposures, the open ones on this port.
		expect(current().findAll("[data-testid=attack-surface-service-findings] .n-tag").map(tag => tag.text())).toEqual([
			"High: Remote Desktop is open to the internet"
		])
		expect(document.body.textContent).not.toContain("\u202E")
	})

	it("gives an analyst no admin controls", async () => {
		signInAs(AuthUserRole.Analyst)
		await render("/attack-surface?customer=ACME")
		expect(current().find("[data-testid=attack-surface-deployment-switch]").text()).not.toContain("Switch off")
		expect(current().find("[data-testid=attack-surface-deployment-toggle]").exists()).toBe(false)
		expect(current().find("[data-testid=attack-surface-scan-now]").exists()).toBe(false)
		expect(current().find("[data-testid=attack-surface-customer]").text()).toContain("Settings")
	})

	it("tells the next window by the customer's own clocks, and names their time zone", async () => {
		const acme = customer({ next_window_at: "2026-12-22T06:00:00Z", timezone: "America/New_York" })
		api.getOverview.mockResolvedValue(overview(acme))
		await render("/attack-surface")
		expect(said("attack-surface-row-ACME")).toMatch(/Next window ?12\/22\/2026 01:00 ?America\/New York$/)
		wrapper?.unmount()

		api.getOverview.mockResolvedValue(overview({ ...acme, scanning: true }))
		await render("/attack-surface?customer=ACME")
		expect(said("attack-surface-customer-next")).toMatch(
			/^Next window ?12\/22\/2026 01:00 ?America\/New York, a scan is under way$/
		)
		expect(current().find("[data-testid=attack-surface-customer-next] dd").attributes("title")).toMatch(
			/ your time$/
		)
	})

	it("says how many open ports have an agent, and nothing when none has", async () => {
		const figures = [
			[{}, ["12", "9 on 5 agents, 1 suggested"]],
			[{ ports_matched: 1, ports_suggested: 0, exposed_agents: 1 }, ["12", "1 on 1 agent"]],
			[{ ports_matched: 0, ports_suggested: 2, exposed_agents: 0 }, ["12", "2 suggested"]],
			[{ ports_matched: 0, ports_suggested: 0, exposed_agents: 0 }, ["12"]]
		] as const
		for (const [over, words] of figures) {
			api.getOverview.mockResolvedValue(overview(customer(over)))
			await render("/attack-surface?customer=ACME")
			const figure = current().findAll("[data-testid=attack-surface-customer-ports] dd > span")
			expect(figure.map(part => part.text())).toEqual(words)
			wrapper?.unmount()
		}
	})

	it("counts the vulnerable ports by their worst, of every customer and of one, and keeps only those customers", async () => {
		const quiet = customer({ customer_code: "QUIET", customer_name: "Quiet Co", vulnerable_ports: rated() })
		api.getOverview.mockResolvedValue(overview(customer(), quiet, GLOBEX))
		await render("/attack-surface")
		expect(said("attack-surface-tile-vulnerable")).toMatch(/^Vulnerable ports ?3 ?3 critical or high$/)
		expect(said("attack-surface-vulnerable-ACME")).toMatch(/1 ?critical ?2 ?high$/)
		const tags = current().findAll("[data-testid=attack-surface-vulnerable-ACME] .n-tag")
		expect(tags.map(tag => tag.attributes("title"))).toEqual([
			"1 open port, critical the worst",
			"2 open ports, high the worst"
		])
		expect(said("attack-surface-vulnerable-QUIET")).toMatch(/None known$/)

		const state = current().findAllComponents(NSelect).find(one => one.props("value") === "all")
		state?.vm.$emit("update:value", "vulnerable")
		await flushPromises()
		const rows = current().findAll("[data-testid^=attack-surface-row-]")
		expect(rows.map(row => row.attributes("data-testid"))).toEqual(["attack-surface-row-ACME"])
		wrapper?.unmount()

		// Without agents nothing is known, which isn't the same as nothing being vulnerable.
		api.getOverview.mockResolvedValue(overview(quiet))
		await render("/attack-surface")
		expect(said("attack-surface-tile-vulnerable")).toMatch(/^Vulnerable ports ?0 ?known$/)
		wrapper?.unmount()

		api.getOverview.mockResolvedValue(overview(customer(), quiet, GLOBEX))
		await render("/attack-surface?customer=ACME")
		expect(said("attack-surface-customer-vulnerable")).toMatch(/^Vulnerable ports ?1 ?critical ?2 ?high$/)
		expect(said("attack-surface-customer-exposures")).toMatch(/^Open exposures ?4 ?high/)
	})

	it("tells a scan that was stopped from its end, not its start", async () => {
		vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-22T02:00:00Z") })
		const stopped = {
			status: "cancelled",
			error_code: "cancelled",
			error: "The job was cancelled.",
			started_at: "2026-12-22T01:00:00Z",
			finished_at: null,
			ended_at: "2026-12-22T01:55:00Z"
		} as const
		api.getOverview.mockResolvedValue(overview(customer({ last_scan: scan(stopped) })))
		api.getScan.mockResolvedValue({ data: { success: true, message: "", scan: scanDetail(stopped) } })
		await render("/attack-surface")
		expect(said("attack-surface-row-ACME")).toMatch(/Cancelled ?5 minutes ago/)
		wrapper?.unmount()

		await render("/attack-surface?customer=ACME&scan=11")
		expect(said("attack-surface-customer-last")).toMatch(/^Last scan ?Cancelled ?5 minutes ago$/)
		expect(current().find("[data-testid=drawer]").text()).toContain("ended after an hour")
		// Nobody counted what it brought, so nothing is said of it: not "Nothing new" either.
		expect(said("attack-surface-scan-error")).toBe("The job was cancelled.")
		expect(current().find("[data-testid=attack-surface-scan-changes]").exists()).toBe(false)
	})

	it("reads the customers again when an admin switches scanning off for this CoPilot", async () => {
		const paused = customer({ blocked_by: ["deployment_off"], next_window_at: null })
		for (const path of ["/attack-surface", "/attack-surface?customer=ACME"]) {
			api.getOverview.mockReset().mockResolvedValueOnce(overview(customer())).mockResolvedValue(overview(paused))
			api.setGlobal.mockResolvedValue({
				data: {
					success: true,
					message: "Scanning is off",
					scanning_enabled: false,
					updated_at: null,
					updated_by_username: "someone"
				}
			})
			await render(path)
			// Learning at first that the switch is on isn't a change.
			expect(api.getOverview, path).toHaveBeenCalledTimes(1)

			await current().find("[data-testid=attack-surface-deployment-toggle]").trigger("click")
			await flushPromises()
			document.body.querySelector<HTMLButtonElement>(".n-popconfirm__action .n-button--primary-type")?.click()
			await flushPromises()
			expect(api.setGlobal, path).toHaveBeenLastCalledWith(false)
			expect(api.getOverview, path).toHaveBeenCalledTimes(2)
			const state = path.includes("customer=") ? "attack-surface-customer-state" : "attack-surface-row-ACME"
			expect(said(state), path).toContain("Paused")
			wrapper?.unmount()
			document.body.innerHTML = ""
		}
	})

	it("names the public source that listed a name, with a link to it", async () => {
		const steps = [
			{ step: "passive_source", source: "scanmalware", clue: "names mail.example.com" },
			{ step: "passive_source", source: "from_later", clue: "names mail.example.com" }
		]
		const found = assetDetail({
			kind: "dns_domain",
			value: "mail.example.com",
			discovery: { seed: { kind: "domain", value: "example.com" }, steps }
		})
		api.getAsset.mockResolvedValue({ data: { success: true, message: "", asset: found } })
		await render("/attack-surface?customer=ACME&asset=1")
		const discovery = current().find("[data-testid=attack-surface-asset-discovery]")
		expect(discovery.findAll("a").map(link => link.text())).toEqual(["ScanMalware"])
		expect(discovery.find("a").attributes()).toMatchObject({
			href: "https://scanmalware.com",
			target: "_blank",
			rel: "noopener noreferrer"
		})
		// One this CoPilot doesn't know shows as it came.
		expect(discovery.text()).toContain("from_later")
	})

	it("gives an admin the deployment's switch and Scan now", async () => {
		await render("/attack-surface?customer=ACME")
		expect(current().find("[data-testid=attack-surface-deployment-toggle]").text()).toBe("Switch off")
		expect(current().find("[data-testid=attack-surface-scan-now]").exists()).toBe(true)
		expect(current().find("[data-testid=attack-surface-customer]").text()).toContain("Configure")
	})
})
