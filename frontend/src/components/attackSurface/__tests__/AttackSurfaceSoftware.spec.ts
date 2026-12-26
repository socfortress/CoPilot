import type { VueWrapper } from "@vue/test-utils"
/**
 * What is vulnerable behind an open port (#1468), in the port's drawer and the lists: each piece of software with what
 * Wazuh lists in it, what isn't known said so, the port read again once someone names its agent, and the filter, the
 * order and the search that the services' list asks CoPilot for.
 */
import type { AgentMatch, AttackSurfaceServiceDetail } from "@/types/attack-surface"
import { flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider, NPagination, NSelect } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { createMemoryHistory, createRouter } from "vue-router"
import { routes } from "@/router/routes"
import AttackSurfaceAgents from "../AttackSurfaceAgents.vue"
import AttackSurfaceAssetDrawer from "../AttackSurfaceAssetDrawer.vue"
import AttackSurfaceAssets from "../AttackSurfaceAssets.vue"
import AttackSurfaceServiceDrawer from "../AttackSurfaceServiceDrawer.vue"
import AttackSurfaceServices from "../AttackSurfaceServices.vue"
import AttackSurfaceSoftware from "../AttackSurfaceSoftware.vue"
import {
	agentMatch,
	asset,
	assetDetail,
	exposedAgent,
	HOSTILE_TITLE,
	rated,
	service,
	serviceDetail,
	software,
	untraced,
	vulnerability
} from "./fixtures"

const api = vi.hoisted(() => ({
	getService: vi.fn(),
	getAsset: vi.fn(),
	getAssets: vi.fn(),
	getEvents: vi.fn(),
	getServices: vi.fn(),
	setAgents: vi.fn()
}))
vi.mock("@/api", () => ({ default: { attackSurface: api } }))

const DrawerStub = defineComponent({
	props: { show: Boolean },
	setup(props, { slots }) {
		return () => (props.show ? h("div", slots.default?.()) : null)
	}
})
const DrawerContentStub = defineComponent({
	setup(_props, { slots }) {
		return () => h("div", [slots.header?.(), slots.default?.()])
	}
})

const WEB_02 = exposedAgent({ agent_id: "015", hostname: "web-02" })

let wrapper: VueWrapper | null = null

function current(): VueWrapper {
	if (!wrapper) throw new Error("render() first")
	return wrapper
}

/** What elements say, as a browser shows it: spaces collapsed. */
function said(testid: string): string[] {
	return current()
		.findAll(`[data-testid=${testid}]`)
		.map(element => element.text().replace(/\s+/g, " "))
}

async function render(component: object, props: object) {
	const router = createRouter({ history: createMemoryHistory(), routes })
	await router.push("/attack-surface")
	wrapper = mount(
		defineComponent({
			setup: () => () => h(NMessageProvider, null, () => h(component, { customerCode: "ACME", ...props }))
		}),
		{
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
		}
	)
	await flushPromises()
	return router
}

/** A port with these agents, and what CoPilot says of it as a whole. */
function port(agents: AgentMatch[], over: Partial<AttackSurfaceServiceDetail> = {}) {
	return render(AttackSurfaceSoftware, { service: serviceDetail({ agents, ...over }) })
}

/** NGINX with this many vulnerabilities, the likeliest exploited first, as CoPilot sorts them. */
function nginx(listed: number) {
	return software({
		vulnerabilities: rated({ high: listed }),
		epss: 0.12345,
		listed: Array.from({ length: listed }, (_, index) => vulnerability({ cve: `CVE-2026-10${10 + index}` }))
	})
}

beforeEach(() => {
	setActivePinia(createPinia())
	vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-21T00:00:00Z") })
	for (const fn of Object.values(api)) fn.mockReset()
	api.getEvents.mockResolvedValue({ data: { success: true, message: "", events: [], more: false } })
})

afterEach(() => {
	wrapper?.unmount()
	wrapper = null
	document.body.innerHTML = ""
	vi.useRealTimers()
})

describe("what is vulnerable behind a port", () => {
	it("lists each vulnerability with how bad, how likely and what fixes it, linked to the agent's finding", async () => {
		const one = software({
			vulnerabilities: rated({ high: 1, unrated: 1 }),
			listed: [
				vulnerability(),
				vulnerability({
					cve: "CVE-2026-1002",
					severity: "unrated",
					cvss: null,
					epss: null,
					fixed_in: null,
					description: null
				})
			]
		})
		await port([agentMatch({ software: [one] })], { vulnerable: "listed", vulnerabilities: one.vulnerabilities })

		expect(said("attack-surface-software-name")).toEqual(["NGINX 1.24.0-2ubuntu7"])
		expect(said("attack-surface-software-how")).toEqual(["nginx listens on the port."])
		const [first, second] = said("attack-surface-vulnerability")
		expect(first).toMatch(/^High ?CVE-2026-1001 ?CVSS 7\.5 ?EPSS 12\.3% ?Fixed in 1\.24\.0-2ubuntu7\.4/)
		expect(first).toContain("can crash a worker process")
		// What isn't known is left out, but an EPSS score that isn't there is said: it isn't 0.
		expect(second).toMatch(/^Unrated ?CVE-2026-1002 ?EPSS —$/)

		const link = current().find("[data-testid=attack-surface-vulnerability] a")
		expect(link.attributes("href")).toBe(
			"/agents/vulnerability-overview/web-01/CVE-2026-1001?package=nginx&version=1.24.0-2ubuntu7&customer=ACME&agent=014"
		)
		expect(current().text()).toContain("The likeliest to be exploited first")
		// With one agent and one piece of software, neither the agent nor the counts are said twice.
		expect(said("attack-surface-severity-tags")).toHaveLength(1)
		expect(said("attack-surface-software-card")[0]).not.toContain("on web-01")
	})

	it("shows the first five, all of them on request, and how many CoPilot didn't send", async () => {
		await port([agentMatch({ software: [nginx(7)] })], { vulnerable: "listed" })
		const more = () => current().find("[data-testid=attack-surface-software-more]")
		expect(said("attack-surface-vulnerability")).toHaveLength(5)
		expect(more().text()).toBe("Show all 7")
		expect(current().text()).not.toContain("These are the first")
		await more().trigger("click")
		expect(said("attack-surface-vulnerability")).toHaveLength(7)
		await more().trigger("click")
		expect(said("attack-surface-vulnerability")).toHaveLength(5)
		wrapper?.unmount()

		await port([agentMatch({ software: [{ ...nginx(7), vulnerabilities: rated({ high: 1200 }) }] })])
		expect(current().text().replace(/\s+/g, " ")).toContain("These are the first 7 of 1,200.")
		wrapper?.unmount()

		await port([agentMatch({ software: [nginx(5)] })])
		expect(more().exists()).toBe(false)
	})

	it("names the worst of what it doesn't show at first", async () => {
		const one = nginx(6)
		one.listed?.push(vulnerability({ cve: "CVE-2026-2000", severity: "critical", epss: null }))
		await port([agentMatch({ software: [one] })], { vulnerable: "listed" })
		expect(current().text()).toContain("1 critical and 1 high not shown")
		await current().find("[data-testid=attack-surface-software-more]").trigger("click")
		expect(current().text()).not.toContain("not shown")
	})

	it("starts with what is likeliest to be exploited, whichever agent it is on", async () => {
		const known = (name: string, epss: number) =>
			software({
				id: name.length,
				name,
				vulnerabilities: rated({ high: 1 }),
				epss,
				listed: [vulnerability({ epss })]
			})
		await port(
			[
				agentMatch({ software: [software(), untraced("container"), known("Apache", 0.001)] }),
				agentMatch({ agent: WEB_02, software: [known("OpenSSH", 0.9)] })
			],
			{ vulnerable: "listed" }
		)
		expect(said("attack-surface-software-name")).toEqual([
			"OpenSSH 1.24.0-2ubuntu7",
			"Apache 1.24.0-2ubuntu7",
			"Not known",
			"NGINX 1.24.0-2ubuntu7"
		])
	})

	it("starts with what attackers are known to exploit, and says so of it and of what it doesn't show", async () => {
		const known = (cve: string) => vulnerability({ cve, kev: { added: "2026-12-18", ransomware: false } })
		const one = nginx(6)
		one.listed?.unshift(known("CVE-2026-2000"))
		await port([agentMatch({ software: [one] })], { vulnerable: "listed" })
		expect(current().text()).toContain("Those known to be exploited first, then the likeliest to be")
		const [first, second] = said("attack-surface-vulnerability")
		expect(first).toMatch(/^High ?CVE-2026-2000 ?Known exploited ?CVSS/)
		expect(second).not.toContain("Known exploited")
		expect(current().text()).toContain("2 high not shown")
		wrapper?.unmount()

		// More of them than it shows at first, and none with a score.
		const all = Array.from({ length: 6 }, (_, index) => ({ ...known(`CVE-2026-200${index}`), epss: null }))
		await port([agentMatch({ software: [software({ vulnerabilities: rated({ high: 6 }), listed: all })] })])
		expect(current().text()).toContain("Those known to be exploited first, then the worst")
		expect(current().text()).toContain("1 known to be exploited not shown")
	})

	it("says when CoPilot can't tell what is on CISA's list", async () => {
		const agents = [agentMatch({ software: [nginx(1)] })]
		await port(agents, { vulnerable: "listed", has_kev: false })
		expect(said("attack-surface-software-kev")).toEqual([
			"CoPilot has no recent copy of CISA's list of known exploited vulnerabilities, so what is on it may not be marked here."
		])
		wrapper?.unmount()
		await port(agents, { vulnerable: "listed" })
		expect(said("attack-surface-software-kev")).toEqual([])
	})

	it("claims no order by likelihood when no vulnerability has a score", async () => {
		const unscored = software({ vulnerabilities: rated({ high: 1 }), listed: [vulnerability({ epss: null })] })
		await port([agentMatch({ software: [unscored] })], { vulnerable: "listed" })
		expect(current().text()).toContain("The worst first")
		expect(current().text()).not.toContain("likeliest")
	})

	it("says of each of several agents what answers there, and explains the parts of Windows once", async () => {
		const part = (name: string) =>
			software({
				id: name.length,
				name,
				version: "10.0.20348.2113",
				packages: null,
				method: "system",
				evidence: { process: "System" },
				vulnerabilities: rated({ critical: 1 }),
				listed: [vulnerability({ severity: "critical" })]
			})
		await port(
			[
				agentMatch({ software: [part("IIS"), part("HTTP.sys")] }),
				agentMatch({ agent: WEB_02, software: [part("IIS"), part("HTTP.sys")] })
			],
			{ vulnerable: "listed", vulnerabilities: rated({ critical: 2 }) }
		)
		expect(said("attack-surface-software-card").map(text => text.slice(0, 42))).toEqual([
			expect.stringMatching(/^IIS \(Windows 10\.0\.20348\.2113\) ?on web-01/),
			expect.stringMatching(/^HTTP\.sys \(Windows 10\.0\.20348\.2113\) ?on web/),
			expect.stringMatching(/^IIS \(Windows 10\.0\.20348\.2113\) ?on web-02/),
			expect.stringMatching(/^HTTP\.sys \(Windows 10\.0\.20348\.2113\) ?on web/)
		])
		// What is behind the port as a whole comes first: a CVE that is in several of them counts once.
		const [whole, ...each] = said("attack-surface-severity-tags")
		expect(whole).toMatch(/^2 ?critical$/)
		expect(each).toHaveLength(4)
		expect(said("attack-surface-software-windows")).toEqual([
			"Wazuh finds vulnerabilities in Windows as a whole. Shown are those whose description names IIS or HTTP.sys, so one can be missing, or be about something else."
		])
	})

	it("says what isn't known and why, and never that nothing is listed", async () => {
		await port([agentMatch({ software: [untraced("container", { process: "docker-proxy" })] })], {
			vulnerable: "unknown"
		})
		expect(said("attack-surface-software-name")).toEqual(["Not known"])
		expect(said("attack-surface-software-how")[0]).toContain("A container answers (docker-proxy).")
		expect(current().find("[data-testid=attack-surface-software-verdict]").exists()).toBe(false)
		wrapper?.unmount()

		await port([agentMatch({ software: [software({ problem: "no_data" })] })], { vulnerable: "unknown" })
		expect(said("attack-surface-software-verdict")[0]).toContain("it isn't known whether this has any")
		wrapper?.unmount()

		await port([agentMatch({ software: [] })], { vulnerable: "unknown" })
		expect(said("attack-surface-software-card")[0]).toContain("CoPilot hasn't looked at this agent's software yet.")
	})

	it("says when what it knows is old, and that nothing is listed", async () => {
		await port([agentMatch({ software: [software({ checked_at: "2026-12-16T00:00:00Z" })] })], {
			vulnerable: "none"
		})
		expect(said("attack-surface-software-verdict")).toEqual(["Wazuh lists no vulnerability in it."])
		expect(current().text()).toContain("As of 5 days ago")
		wrapper?.unmount()

		await port([agentMatch({ software: [software()] })], { vulnerable: "none" })
		expect(current().text()).not.toContain("As of")
	})

	it("shows nothing of an agent that is only suggested until someone confirms it", async () => {
		await port([agentMatch({ state: "suggested" })])
		expect(said("attack-surface-software-suggested")[0]).toContain("Once someone confirms which agent answers")
		expect(said("attack-surface-software-card")).toEqual([])
	})

	it("shows what a host wrote as text, its hidden characters shown", async () => {
		const one = software({
			name: HOSTILE_TITLE,
			evidence: { process: "ngi\u202Enx" },
			vulnerabilities: rated({ low: 1 }),
			listed: [vulnerability({ description: HOSTILE_TITLE, fixed_in: "\u202E1.0" })]
		})
		await port([agentMatch({ software: [one] })], { vulnerable: "listed" })
		expect(current().find("img").exists()).toBe(false)
		expect(said("attack-surface-software-name")[0]).toContain(
			"<img src=x onerror=alert(1)> Welcome ⟨U+202E⟩txt.exe"
		)
		expect(said("attack-surface-software-how")[0]).toContain("ngi⟨U+202E⟩nx listens on the port.")
		expect(said("attack-surface-vulnerability")[0]).toContain("Fixed in ⟨U+202E⟩1.0")
	})
})

describe("the port's drawer", () => {
	const SUGGESTED = serviceDetail({ agents: [agentMatch({ state: "suggested" })] })
	const CONFIRMED = serviceDetail({
		agents: [agentMatch({ method: "manual", evidence: { by: "ana" }, software: [nginx(1)] })],
		vulnerable: "listed",
		vulnerabilities: rated({ high: 1 })
	})
	const ok = (data: object) => ({ data: { success: true, message: "Agents saved", ...data } })
	const confirm = async () => {
		await current().find("[data-testid=attack-surface-agent-confirm]").trigger("click")
		await flushPromises()
	}

	it("reads the software of an agent as soon as someone confirms it", async () => {
		api.getService.mockResolvedValueOnce(ok({ service: SUGGESTED })).mockResolvedValue(ok({ service: CONFIRMED }))
		const asset = assetDetail({ version: 4, services: [service({ agents: SUGGESTED.agents })], findings: [] })
		api.getAsset.mockResolvedValue(ok({ asset }))
		api.setAgents.mockResolvedValue(
			ok({ asset: { ...asset, version: 5, services: [service({ agents: CONFIRMED.agents })] } })
		)
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		expect(said("attack-surface-software-suggested")).toHaveLength(1)

		await confirm()
		expect(said("attack-surface-software-name")).toEqual(["NGINX 1.24.0-2ubuntu7"])
		expect(api.getService).toHaveBeenCalledTimes(2)
		// The answer to the save has the asset as it is now: reading that again would be for nothing.
		expect(api.getAsset).toHaveBeenCalledTimes(1)
	})

	it("reads it too when someone else named the agent first", async () => {
		api.getService.mockResolvedValueOnce(ok({ service: SUGGESTED })).mockResolvedValue(ok({ service: CONFIRMED }))
		const asset = assetDetail({ version: 4, services: [service({ agents: SUGGESTED.agents })], findings: [] })
		api.getAsset
			.mockResolvedValueOnce(ok({ asset }))
			.mockResolvedValue(
				ok({ asset: { ...asset, version: 5, services: [service({ agents: CONFIRMED.agents })] } })
			)
		api.setAgents.mockRejectedValue({ response: { status: 409, data: { message: "changed meanwhile" } } })
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		await confirm()
		expect(said("attack-surface-agent-reason")).toEqual(["ana said so."])
		expect(said("attack-surface-software-name")).toEqual(["NGINX 1.24.0-2ubuntu7"])
	})

	it("never shows the software of the agent before, and keeps the port when it can't be read again", async () => {
		const before = serviceDetail({
			agents: [agentMatch({ software: [software({ name: "Apache", listed: [] })] })],
			vulnerable: "none"
		})
		api.getService.mockResolvedValueOnce(ok({ service: before })).mockRejectedValueOnce(new Error("no answer"))
		const asset = assetDetail({ version: 4, services: [service({ agents: before.agents })], findings: [] })
		api.getAsset.mockResolvedValue(ok({ asset }))
		// The answer to a save has the port's agents and how much is listed, not what: that is the port's to say.
		const saved = [agentMatch({ agent: WEB_02, method: "manual", software: [{ ...nginx(1), listed: null }] })]
		api.setAgents.mockResolvedValue(ok({ asset: { ...asset, version: 5, services: [service({ agents: saved })] } }))
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		expect(said("attack-surface-software-name")).toEqual(["Apache 1.24.0-2ubuntu7"])

		current().findComponent(AttackSurfaceAgents).props("say")(null, [])
		await flushPromises()
		expect(said("attack-surface-software-name")).toEqual(["NGINX 1.24.0-2ubuntu7"])
		expect(said("attack-surface-vulnerability")).toEqual([])
		expect(said("attack-surface-service-error")[0]).toMatch(/^no answer\. ?Try again$/)

		api.getService.mockResolvedValue(ok({ service: CONFIRMED }))
		await current().find("[data-testid=attack-surface-service-error] button").trigger("click")
		await flushPromises()
		expect(said("attack-surface-service-error")).toEqual([])
		expect(said("attack-surface-vulnerability")).toHaveLength(1)
	})

	it("keeps what it read last when an earlier read answers late", async () => {
		let late: (answer: object) => void = () => {}
		api.getService
			.mockResolvedValueOnce(ok({ service: SUGGESTED }))
			.mockReturnValueOnce(new Promise(resolve => (late = resolve)))
			.mockResolvedValue(ok({ service: CONFIRMED }))
		const asset = assetDetail({ version: 4, services: [service({ agents: SUGGESTED.agents })], findings: [] })
		api.getAsset.mockResolvedValue(ok({ asset }))
		api.setAgents.mockResolvedValue(ok({ asset }))
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		const say = () => current().findComponent(AttackSurfaceAgents).props("say")(null, [])
		await say()
		await say()
		late(ok({ service: SUGGESTED }))
		await flushPromises()
		expect(said("attack-surface-software-name")).toEqual(["NGINX 1.24.0-2ubuntu7"])
	})

	it("offers to read a port again that couldn't be", async () => {
		api.getService.mockRejectedValueOnce(new Error("no answer")).mockResolvedValue(ok({ service: CONFIRMED }))
		api.getAsset.mockResolvedValue(ok({ asset: assetDetail() }))
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		expect(said("attack-surface-software")).toEqual([])
		await current().find("[data-testid=attack-surface-service-error] button").trigger("click")
		await flushPromises()
		expect(said("attack-surface-software-name")).toEqual(["NGINX 1.24.0-2ubuntu7"])
	})

	it("has no such section for a port that no agent is known for", async () => {
		api.getService.mockResolvedValue(ok({ service: serviceDetail() }))
		api.getAsset.mockResolvedValue(ok({ asset: assetDetail() }))
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		expect(current().find("[data-testid=attack-surface-agents-none]").exists()).toBe(true)
		expect(current().find("[data-testid=attack-surface-software]").exists()).toBe(false)
	})
})

describe("the lists", () => {
	const MATCHED = [agentMatch({ software: [software()] })]
	const ROWS = [
		service({
			id: 2,
			agents: MATCHED,
			vulnerable: "listed",
			vulnerabilities: rated({ critical: 1, high: 2, medium: 3, low: 4 }),
			epss: 0.94421
		}),
		service({ id: 3, port: 22, agents: MATCHED, vulnerable: "none" }),
		service({
			id: 4,
			port: 8443,
			agents: [agentMatch({ software: [untraced("container")] })],
			vulnerable: "unknown"
		}),
		service({ id: 5, port: 25, agents: [agentMatch({ state: "suggested" })] })
	]

	async function pick(testid: string, value: string) {
		const select = current()
			.findAllComponents(NSelect)
			.find(one => one.attributes("data-testid") === testid)
		expect(select).toBeDefined()
		select?.vm.$emit("update:value", value)
		await flushPromises()
	}

	it("gives each port the worst of it, none listed or why it isn't known, and nothing without an agent", async () => {
		api.getServices.mockResolvedValue({ data: { success: true, message: "", services: ROWS, total: 4 } })
		await render(AttackSurfaceServices, { reloadKey: 0, certificate: null })
		const [listed, none, unknown, ...others] = said("attack-surface-vulnerable")
		expect(listed).toMatch(/^1 ?critical ?2 ?high ?\+7 ?EPSS 94\.4%$/)
		expect(none).toBe("None listed")
		expect(unknown).toMatch(/^Not known ?in a container$/)
		expect(others).toEqual([])
		const rest = current().find("[data-testid=attack-surface-service-2] [data-testid=attack-surface-severity-tags]")
		expect(rest.find("[title='3 medium, 4 low']").text()).toBe("+7")
		expect(current().find("[data-testid=attack-surface-service-5] [title^='Not known until']").text()).toBe("—")
	})

	it("says when only a part of what is behind a port is known", async () => {
		const agents = [
			agentMatch({ software: [software({ vulnerabilities: rated({ low: 1 }) })] }),
			agentMatch({ agent: WEB_02, software: [untraced("container")] })
		]
		const row = service({ agents, vulnerable: "listed", vulnerabilities: rated({ low: 1 }) })
		api.getServices.mockResolvedValue({ data: { success: true, message: "", services: [row], total: 1 } })
		await render(AttackSurfaceServices, { reloadKey: 0, certificate: null })
		expect(said("attack-surface-vulnerable")[0]).toMatch(/^1 ?low ?Rest not known$/)
		expect(current().find("[title='Not known: in a container']").exists()).toBe(true)
	})

	it("never takes what it can't tell for a no", async () => {
		vi.useRealTimers()
		api.getServices.mockResolvedValue({ data: { success: true, message: "", services: [], total: 0 } })
		await render(AttackSurfaceServices, { reloadKey: 0, certificate: null })
		const CANT_TELL = "No port is known to match. CoPilot can't tell for one without a confirmed agent"
		for (const value of ["critical", "high", "any"]) {
			await pick("attack-surface-services-vulnerable", value)
			expect(current().text()).toContain(CANT_TELL)
		}
		await pick("attack-surface-services-vulnerable", "none")
		expect(current().text()).toContain("No port matches the filters")
		await pick("attack-surface-services-vulnerable", "all")

		const search = current().find("input[placeholder='Product, agent or CVE']")
		await search.setValue("nginx")
		expect(current().text()).toContain("No port matches the filters")
		await search.setValue(" cve-2026-1001")
		expect(current().text()).toContain(CANT_TELL)
		// What was typed is asked for a moment later: not in the next test's time.
		await vi.waitFor(() => expect(api.getServices.mock.lastCall?.[0].q).toBe("cve-2026-1001"))
	})

	it("goes back to the last page when the one it shows is gone, as the assets' list does", async () => {
		const page =
			(rows: object) =>
			async ({ offset }: { offset: number }) => ({
				data: {
					success: true,
					message: "",
					...(offset ? { services: [], assets: [] } : rows),
					total: offset ? 50 : 51
				}
			})
		api.getServices.mockImplementation(page({ services: ROWS }))
		api.getAssets.mockImplementation(page({ assets: [asset()] }))
		for (const [list, asked] of [
			[AttackSurfaceServices, api.getServices],
			[AttackSurfaceAssets, api.getAssets]
		] as const) {
			await render(list, { reloadKey: 0, certificate: null })
			current().findComponent(NPagination).vm.$emit("update:page", 2)
			await flushPromises()
			expect(asked.mock.calls.map(([query]) => query.offset)).toEqual([0, 50, 0])
			expect(current().find("button[data-testid^=attack-surface-]").exists()).toBe(true)
			wrapper?.unmount()
		}
	})

	it("asks CoPilot for the vulnerable ones, the likeliest exploited first, and searches by CVE", async () => {
		vi.useRealTimers()
		api.getServices.mockResolvedValue({ data: { success: true, message: "", services: [], total: 0 } })
		await render(AttackSurfaceServices, { reloadKey: 0, certificate: null })
		const asked = () => api.getServices.mock.lastCall?.[0]
		expect(asked()).toMatchObject({ sort: "port", vulnerable: undefined })

		await pick("attack-surface-services-vulnerable", "critical")
		expect(asked()).toMatchObject({ vulnerable: "critical" })
		await pick("attack-surface-services-sort", "vulnerability")
		expect(asked()).toMatchObject({ vulnerable: "critical", sort: "vulnerability" })
		await pick("attack-surface-services-vulnerable", "all")
		expect(asked().vulnerable).toBeUndefined()

		await current().find("input[placeholder='Product, agent or CVE']").setValue(" CVE-2026-1001 ")
		await vi.waitFor(() => expect(asked()).toMatchObject({ q: "CVE-2026-1001" }))
	})

	it("says it of an address' ports too", async () => {
		const asset = assetDetail({ services: ROWS, findings: [] })
		api.getAsset.mockResolvedValue({ data: { success: true, message: "", asset } })
		await render(AttackSurfaceAssetDrawer, { assetId: 1 })
		expect(said("attack-surface-asset-service-2")[0]).toMatch(/Vulnerabilities ?1 ?critical ?2 ?high/)
		expect(said("attack-surface-asset-service-3")[0]).toMatch(/Vulnerabilities ?None listed/)
		expect(said("attack-surface-asset-service-5")[0]).not.toContain("Vulnerabilities")
	})
})
