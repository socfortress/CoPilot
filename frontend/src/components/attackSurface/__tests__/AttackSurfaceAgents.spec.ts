import type { VueWrapper } from "@vue/test-utils"
/**
 * The agents behind the open ports (#1468) in the drawers and the lists: who answers and why, a suggestion confirmed,
 * an agent ruled out and taken back, one chosen for a port or for every port, a stale save read again, and the names
 * an endpoint reported shown as text.
 */
import type { AgentsUpdate, AttackSurfaceAssetDetail, AttackSurfaceService } from "@/types/attack-surface"
import { flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider, NModal, NRadioGroup, NSelect } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive } from "vue"
import { createMemoryHistory, createRouter } from "vue-router"
import { routes } from "@/router/routes"
import AttackSurfaceAssetDrawer from "../AttackSurfaceAssetDrawer.vue"
import AttackSurfaceFindings from "../AttackSurfaceFindings.vue"
import AttackSurfaceServiceDrawer from "../AttackSurfaceServiceDrawer.vue"
import AttackSurfaceServices from "../AttackSurfaceServices.vue"
import {
	agentDecision,
	agentMatch,
	assetDetail,
	counts,
	exposedAgent,
	finding,
	ref,
	service,
	serviceDetail
} from "./fixtures"

const api = vi.hoisted(() => ({
	attackSurface: {
		getService: vi.fn(),
		getAsset: vi.fn(),
		getEvents: vi.fn(),
		getServices: vi.fn(),
		getFindings: vi.fn(),
		setAgents: vi.fn()
	},
	agents: { getAgents: vi.fn() }
}))
vi.mock("@/api", () => ({ default: api }))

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

const WEB_01 = exposedAgent()
const WEB_02 = exposedAgent({ agent_id: "015", hostname: "web-02", criticality: null })
const HTTPS = { id: 2, transport: "tcp", port: 443 } as const

let wrapper: VueWrapper | null = null
/** The asset as CoPilot has it. */
let stored: AttackSurfaceAssetDetail

function current(): VueWrapper {
	if (!wrapper) throw new Error("render() first")
	return wrapper
}

function said(testid: string): string[] {
	return current()
		.findAll(`[data-testid=${testid}]`)
		.map(element => element.text().replace(/\s+/g, " "))
}

/** A dialog renders into the page's body. */
function inBody(testid: string): HTMLElement {
	const found = document.body.querySelector<HTMLElement>(`[data-testid=${testid}]`)
	if (!found) throw new Error(`no ${testid}`)
	return found
}

function ok<T extends object>(data: T) {
	return { data: { success: true, message: "Agents saved", ...data } }
}

function sent(call = 0): AgentsUpdate {
	return api.attackSurface.setAgents.mock.calls[call][2]
}

/** An answer that comes when the test gives it, as Wazuh is asked before agents are saved. */
function late(): (data: object) => Promise<void> {
	let answer: (value: unknown) => void = () => {}
	api.attackSurface.setAgents.mockReturnValueOnce(new Promise(resolve => (answer = resolve)))
	return async data => {
		answer(ok(data))
		await flushPromises()
	}
}

async function render(component: object, props: object) {
	const router = createRouter({ history: createMemoryHistory(), routes })
	const changed = vi.fn()
	wrapper = mount(
		defineComponent({
			setup: () => () =>
				h(NMessageProvider, null, () => h(component, { customerCode: "ACME", onChanged: changed, ...props }))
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
	return changed
}

/** Choose this in a select. */
async function pick(testid: string, value: string | string[]) {
	const select = current().findAllComponents(NSelect).find(one => one.attributes("data-testid") === testid)
	expect(select).toBeDefined()
	select?.vm.$emit("update:value", value)
	await flushPromises()
}

/** CoPilot's side: the asset's one port, with these agents and what was said of them. */
function answers(agents: AttackSurfaceService["agents"], more: Partial<AttackSurfaceAssetDetail> = {}) {
	stored = assetDetail({ version: 4, services: [service({ ...HTTPS, agents })], findings: [], ...more })
	api.attackSurface.getService.mockImplementation(async () =>
		ok({ service: serviceDetail({ ...HTTPS, agents: stored.services[0].agents }) })
	)
	api.attackSurface.getAsset.mockImplementation(async () => ok({ asset: stored }))
	api.attackSurface.setAgents.mockImplementation(async (_code: string, _id: number, body: AgentsUpdate) => {
		const decisions = body.agents.map(one =>
			agentDecision({
				agent: { ...WEB_01, ...one },
				transport: body.transport,
				port: body.port,
				is_match: one.is_match
			})
		)
		const manual = decisions
			.filter(one => one.is_match)
			.map(one =>
				agentMatch({
					agent: one.agent,
					method: "manual",
					evidence: { by: "ana", ...(body.port === null ? { every_port: true } : {}) }
				})
			)
		stored = {
			...stored,
			version: stored.version + 1,
			agent_decisions: decisions,
			services: [{ ...stored.services[0], agents: manual }]
		}
		return ok({ asset: stored })
	})
}

beforeEach(() => {
	window.matchMedia ??= (query: string) =>
		({
			matches: false,
			media: query,
			addEventListener: () => {},
			removeEventListener: () => {},
			addListener: () => {},
			removeListener: () => {}
		}) as unknown as MediaQueryList
	setActivePinia(createPinia())
	vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-21T00:00:00Z") })
	for (const group of Object.values(api)) {
		for (const fn of Object.values(group)) fn.mockReset()
	}
	api.attackSurface.getEvents.mockResolvedValue(ok({ events: [], more: false }))
	api.agents.getAgents.mockResolvedValue(ok({ agents: [WEB_02, WEB_01] }))
})

afterEach(() => {
	wrapper?.unmount()
	wrapper = null
	document.body.innerHTML = ""
	vi.useRealTimers()
})

describe("the agents behind one port", () => {
	it("names the agent, why CoPilot takes it for the one, and what speaks against it", async () => {
		const passing = agentMatch({
			evidence: { address: "192.0.2.10", listening: false },
			confirmed_at: "2026-12-16T00:00:00Z"
		})
		passing.agent = { ...WEB_01, hostname: "web-\u202E10", last_seen: "2026-12-17T00:00:00Z" }
		answers([passing])
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })

		const [row] = current().findAll("[data-testid=attack-surface-agent]")
		// What an endpoint calls itself is text, with its hidden characters shown.
		expect(row.find("a").text()).toBe("web-⟨U+202E⟩10")
		expect(row.find("a").attributes("href")).toBe("/agents/014")
		expect(row.find("[data-testid=criticality-tag]").text()).toBe("High")
		expect(said("attack-surface-agent-reason")).toEqual(["It has 192.0.2.10 on a network card."])
		expect(said("attack-surface-agent-doubt")[0]).toContain("may only pass the port on")
		expect(row.text()).toContain("Last seen to hold 5 days ago.")
		expect(row.text()).toContain("Wazuh last heard from this agent 4 days ago.")
	})

	it("confirms a suggestion: it counts, the lists behind read again, and it can be taken back", async () => {
		answers([agentMatch({ state: "suggested" }), agentMatch({ agent: WEB_02, state: "suggested" })])
		const changed = await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		expect(current().find("[data-testid=attack-surface-agents]").text()).toContain(
			"CoPilot can't tell which of these it is"
		)

		await current().find("[data-testid=attack-surface-agent-confirm]").trigger("click")
		await flushPromises()
		expect(api.attackSurface.setAgents.mock.calls[0].slice(0, 2)).toEqual(["ACME", 1])
		expect(sent()).toEqual({
			expected_version: 4,
			transport: "tcp",
			port: 443,
			agents: [{ agent_id: "014", hostname: "web-01", is_match: true }]
		})
		expect(changed).toHaveBeenCalledTimes(1)
		expect(said("attack-surface-agent-reason")).toEqual(["ana said so."])

		await current().find("[data-testid=attack-surface-agent-undo]").trigger("click")
		await flushPromises()
		expect(sent(1)).toEqual({ expected_version: 5, transport: "tcp", port: 443, agents: [] })
		expect(current().find("[data-testid=attack-surface-agents-none]").exists()).toBe(true)
	})

	it("rules an agent out, and lists it with a way back", async () => {
		answers([agentMatch()])
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		await current().find("[data-testid=attack-surface-agent-not]").trigger("click")
		await flushPromises()
		expect(sent().agents).toEqual([{ agent_id: "014", hostname: "web-01", is_match: false }])
		expect(said("attack-surface-agent-decision")[0]).toMatch(
			/^web-01 doesn't answer on 443\/tcp ?by ana 4 hours ago/
		)

		await current().find("[data-testid=attack-surface-agent-take-back]").trigger("click")
		await flushPromises()
		expect(sent(1).agents).toEqual([])
		expect(said("attack-surface-agent-decision")).toEqual([])
	})

	it("has nothing to take back at a website whose agent was set at the address it leads to", async () => {
		answers([agentMatch({ method: "manual", evidence: { by: "ana", via: "192.0.2.10" } })], {
			kind: "dns_domain",
			value: "www.example.com"
		})
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		expect(said("attack-surface-agent-reason")).toEqual([
			"ana said so. Found at 192.0.2.10, where the name leads."
		])
		expect(current().find("[data-testid=attack-surface-agent-undo]").exists()).toBe(false)
		await current().find("[data-testid=attack-surface-agent-not]").trigger("click")
		await flushPromises()
		expect(sent()).toMatchObject({ port: 443, agents: [{ hostname: "web-01", is_match: false }] })
	})

	it("says who makes way when a suggestion is confirmed beside an agent set for every port", async () => {
		answers(
			[
				agentMatch({ agent: WEB_02, method: "manual", evidence: { by: "ana", every_port: true } }),
				agentMatch({ state: "suggested" })
			],
			{ agent_decisions: [agentDecision({ agent: WEB_02, transport: null, port: null })] }
		)
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		expect(said("attack-surface-agent-replaces")).toEqual([
			"On this port, confirming it replaces web-02, which is set for every port."
		])
	})

	it("reads the asset again when someone else changed it meanwhile", async () => {
		answers([agentMatch({ state: "suggested" })])
		const changed = await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		stored = { ...stored, version: 9, services: [service({ ...HTTPS, agents: [agentMatch({ agent: WEB_02 })] })] }
		api.attackSurface.setAgents.mockRejectedValueOnce({
			response: { status: 409, data: { message: "the asset changed since it was read" } }
		})
		await current().find("[data-testid=attack-surface-agent-confirm]").trigger("click")
		await flushPromises()
		expect(changed).not.toHaveBeenCalled()
		expect(document.body.textContent).toContain("the asset changed since it was read")
		expect(said("attack-surface-agent")[0]).toContain("web-02")
	})

	it("shows the agents but offers nothing while what people said of them can't be read", async () => {
		answers([agentMatch({ state: "suggested" })])
		api.attackSurface.getAsset.mockRejectedValueOnce(new Error("no answer"))
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		expect(said("attack-surface-agent")[0]).toContain("web-01")
		expect(current().find("[data-testid=attack-surface-agent-confirm]").exists()).toBe(false)
		expect(current().find("[data-testid=attack-surface-agent-choose]").exists()).toBe(false)

		const again = current()
			.findAll("button")
			.find(button => button.text().includes("Try again"))
		await again?.trigger("click")
		await flushPromises()
		expect(current().find("[data-testid=attack-surface-agent-confirm]").exists()).toBe(true)
	})

	it("has no agents for a port that closed, or for an asset that isn't the customer's", async () => {
		for (const over of [
			{ state: "gone" as const, gone_at: "2026-12-20T00:00:00Z" },
			{ asset: ref({ scope: "candidate" }) }
		]) {
			answers([])
			api.attackSurface.getService.mockResolvedValue(ok({ service: serviceDetail({ ...HTTPS, ...over }) }))
			await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
			expect(current().find("[data-testid=attack-surface-service-drawer]").exists()).toBe(true)
			expect(current().find("[data-testid=attack-surface-agents]").exists()).toBe(false)
			wrapper?.unmount()
		}
	})
})

describe("choosing an agent by hand", () => {
	async function choose(...keys: string[]) {
		await current().find("[data-testid=attack-surface-agent-choose]").trigger("click")
		await flushPromises()
		current().findComponent(NSelect).vm.$emit("update:value", keys)
		await flushPromises()
	}

	it("names one for this port, from the customer's own agents, and keeps who is ruled out", async () => {
		const ruledOut = agentDecision({ agent: WEB_01, is_match: false })
		answers([], { agent_decisions: [ruledOut] })
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		await choose("015 web-02")
		expect(api.agents.getAgents).toHaveBeenCalledWith({ customerCodes: ["ACME"] })
		expect(inBody("attack-surface-agent-chooser").textContent).toContain("answers on 443/tcp of 192.0.2.10?")

		inBody("attack-surface-agent-save").click()
		await flushPromises()
		expect(sent()).toMatchObject({
			port: 443,
			agents: [
				{ hostname: "web-02", is_match: true },
				{ hostname: "web-01", is_match: false }
			]
		})
		expect(current().findComponent(NModal).props("show")).toBe(false)
	})

	it("starts from who is named for the reach picked, and saves nothing until that changes", async () => {
		const everywhere = agentDecision({ agent: WEB_02, transport: null, port: null })
		answers([agentMatch({ agent: WEB_02, method: "manual", evidence: { by: "ana", every_port: true } })], {
			agent_decisions: [everywhere]
		})
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		await choose()
		const save = () => inBody("attack-surface-agent-save") as HTMLButtonElement
		expect(save().disabled).toBe(true)

		current().findComponent(NRadioGroup).vm.$emit("update:value", "every")
		await flushPromises()
		expect(current().findComponent(NSelect).props("value")).toEqual(["015 web-02"])
		expect(save().disabled).toBe(true)

		current().findComponent(NSelect).vm.$emit("update:value", [])
		await flushPromises()
		expect(inBody("attack-surface-agent-chooser").textContent).toContain(
			"Nobody chosen leaves it to CoPilot again."
		)
		save().click()
		await flushPromises()
		expect(sent()).toEqual({ expected_version: 4, transport: null, port: null, agents: [] })
	})

	it("keeps what was picked when the reach changes, and says whom it replaces and what it leaves alone", async () => {
		answers([agentMatch({ agent: WEB_02, method: "manual", evidence: { by: "ana", every_port: true } })], {
			agent_decisions: [
				agentDecision({ agent: WEB_02, transport: null, port: null }),
				agentDecision({ agent: WEB_02, port: 22 })
			]
		})
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		await choose("014 web-01")
		const hints = () => [...inBody("attack-surface-agent-hints").children].map(hint => hint.textContent?.trim())
		expect(hints()).toEqual(["On 443/tcp, your choice replaces web-02, which is set for every port."])

		current().findComponent(NRadioGroup).vm.$emit("update:value", "every")
		await flushPromises()
		expect(current().findComponent(NSelect).props("value")).toEqual(["014 web-01"])
		expect(hints()).toEqual(["Your choice replaces web-02.", "22/tcp keeps what was said of it alone."])
		inBody("attack-surface-agent-save").click()
		await flushPromises()
		expect(sent()).toMatchObject({ port: null, agents: [{ hostname: "web-01", is_match: true }] })
	})

	it("says what someone else chose meanwhile, before a second save takes its place", async () => {
		answers([])
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		await choose("014 web-01")
		stored = { ...stored, version: 9, agent_decisions: [agentDecision({ agent: WEB_02 })] }
		api.attackSurface.setAgents.mockRejectedValueOnce({ response: { status: 409, data: { message: "changed" } } })
		inBody("attack-surface-agent-save").click()
		await flushPromises()
		expect(current().findComponent(NModal).props("show")).toBe(true)
		expect(current().findComponent(NSelect).props("value")).toEqual(["014 web-01"])
		expect(inBody("attack-surface-agent-meanwhile").textContent).toContain(
			"Meanwhile someone else chose web-02. Saving puts your choice in place of that."
		)

		inBody("attack-surface-agent-save").click()
		await flushPromises()
		expect(sent(1)).toMatchObject({ expected_version: 9, agents: [{ hostname: "web-01", is_match: true }] })
	})

	it("keeps the dialog open when it couldn't be saved", async () => {
		answers([])
		await render(AttackSurfaceServiceDrawer, { serviceId: 2 })
		await choose("014 web-01")
		api.attackSurface.setAgents.mockRejectedValueOnce({
			response: { status: 422, data: { message: "this customer has no such agent" } }
		})
		inBody("attack-surface-agent-save").click()
		await flushPromises()
		expect(current().findComponent(NModal).props("show")).toBe(true)
	})
})

describe("the agents of every port of an address", () => {
	it("names them beside each port, and one chosen there is for every port", async () => {
		answers([agentMatch()])
		await render(AttackSurfaceAssetDrawer, { assetId: 1 })
		expect(said("attack-surface-asset-service-2")[0]).toContain("web-01")

		await current().find("[data-testid=attack-surface-agent-choose]").trigger("click")
		await flushPromises()
		expect(inBody("attack-surface-agent-chooser").textContent).toContain("answers on every port of 192.0.2.10?")
		expect(document.body.querySelector("[name=attack-surface-agent-reach]")).toBeNull()
		await pick("attack-surface-agent-select", ["015 web-02"])
		inBody("attack-surface-agent-save").click()
		await flushPromises()
		expect(sent()).toEqual({
			expected_version: 4,
			transport: null,
			port: null,
			agents: [{ agent_id: "015", hostname: "web-02", is_match: true }]
		})
		expect(said("attack-surface-agent-decision")[0]).toMatch(/^web-02 answers on every port/)
	})

	const EVERYWHERE = agentDecision({ agent: WEB_02, transport: null, port: null })

	it("stays on the asset it shows when the answer about another comes late", async () => {
		answers([agentMatch()], { agent_decisions: [EVERYWHERE] })
		const props = reactive({ assetId: 1 })
		const changed = await render(AttackSurfaceAssetDrawer, props)
		const answer = late()
		await current().find("[data-testid=attack-surface-agent-take-back]").trigger("click")

		const other = assetDetail({ id: 7, kind: "dns_domain", value: "www.example.com", services: [], findings: [] })
		api.attackSurface.getAsset.mockResolvedValue(ok({ asset: other }))
		props.assetId = 7
		await flushPromises()
		await answer({ asset: stored })
		expect(said("attack-surface-asset-drawer")[0]).toContain("www.example.com")
		// The lists behind are read again all the same: it was saved.
		expect(changed).toHaveBeenCalledTimes(1)
	})

	it("takes one decision at a time, and leaves a note that someone is typing", async () => {
		answers([agentMatch()], { agent_decisions: [EVERYWHERE] })
		await render(AttackSurfaceAssetDrawer, { assetId: 1 })
		const note = current().find<HTMLInputElement>("input[placeholder^='A note']")
		const saveTriage = () => current().find<HTMLButtonElement>("[data-testid=attack-surface-asset-triage-save]")
		const select = (testid: string) =>
			current().findAllComponents(NSelect).find(one => one.attributes("data-testid") === testid)
		await note.setValue("CHG-1042")
		expect(saveTriage().element.disabled).toBe(false)

		const answer = late()
		await current().find("[data-testid=attack-surface-agent-take-back]").trigger("click")
		expect(saveTriage().element.disabled).toBe(true)
		expect(select("attack-surface-asset-criticality")?.props("disabled")).toBe(true)

		// Someone else had set the status meanwhile: that is taken over.
		await answer({ asset: { ...stored, version: 5, agent_decisions: [], triage_status: "investigating" } })
		expect(note.element.value).toBe("CHG-1042")
		expect(select("attack-surface-asset-triage-status")?.props("value")).toBe("investigating")
		expect(saveTriage().element.disabled).toBe(false)
	})

	it("says a port is closed, whatever agent is still stored for it", async () => {
		answers([agentMatch()])
		stored.services[0].state = "gone"
		await render(AttackSurfaceAssetDrawer, { assetId: 1 })
		expect(said("attack-surface-asset-service-2")[0]).toMatch(/closed$/)
		expect(said("attack-surface-asset-service-2")[0]).not.toContain("web-01")
	})
})

describe("the lists", () => {
	it("names the agent of each open port, and filters by whether one is known", async () => {
		api.attackSurface.getServices.mockResolvedValue(
			ok({
				services: [
					service({ agents: [agentMatch()] }),
					service({
						id: 3,
						port: 22,
						agents: [agentMatch({ state: "suggested" }), agentMatch({ agent: WEB_02, state: "suggested" })]
					}),
					service({ id: 4, port: 25 })
				],
				total: 3
			})
		)
		await render(AttackSurfaceServices, { reloadKey: 0, certificate: null })
		expect(said("attack-surface-agent-names")).toEqual(["web-01", "web-01,web-02 suggested"])

		await pick("attack-surface-services-agent", "none")
		expect(api.attackSurface.getServices.mock.calls.map(([query]) => query.agent)).toEqual([undefined, ["none"]])
	})

	it("links an exposure's agent to its page", async () => {
		const found = finding({ agents: [agentMatch()] })
		api.attackSurface.getFindings.mockResolvedValue(
			ok({ findings: [found], total: 1, severities: counts({ high: 1 }), rules: [] })
		)
		await render(AttackSurfaceFindings, { reloadKey: 0 })
		const link = current().find("[data-testid=attack-surface-agent-names] a")
		expect(link.text()).toBe("web-01")
		expect(link.attributes("href")).toBe("/agents/014")
	})
})
