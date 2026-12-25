import type { VueWrapper } from "@vue/test-utils"
/**
 * "Exposed to the internet" on an agent's page (#1468): the open ports external scans found it behind, each linked to
 * where it can be confirmed, what is vulnerable in its own software there, nothing for an agent they don't reach, and a
 * failed read never taken for that.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { createMemoryHistory, createRouter } from "vue-router"
import {
	agentMatch,
	counts,
	exposedAgent,
	rated,
	ref,
	service,
	software,
	untraced
} from "@/components/attackSurface/__tests__/fixtures"
import { routes } from "@/router/routes"
import AgentExposureCard from "../AgentExposureCard.vue"

const getServices = vi.hoisted(() => vi.fn())
vi.mock("@/api", () => ({ default: { attackSurface: { getServices } } }))

const AGENT = { agent_id: "014", hostname: "web-01", customer_code: "ACME" }

let wrapper: VueWrapper | null = null

function answer(...services: ReturnType<typeof service>[]) {
	return { data: { success: true, message: "", services, total: services.length } }
}

async function render(agent: { agent_id: string; hostname: string; customer_code: string | null } = AGENT) {
	const router = createRouter({ history: createMemoryHistory(), routes })
	const card = mount(AgentExposureCard, { props: { agent }, global: { plugins: [router] } })
	wrapper = card
	await flushPromises()
	return card
}

beforeEach(() => {
	setActivePinia(createPinia())
	getServices.mockReset()
})

afterEach(() => {
	wrapper?.unmount()
	wrapper = null
})

describe("where the internet reaches an agent", () => {
	it("lists its open ports, worst exposures beside them, each linked to the port", async () => {
		getServices.mockResolvedValue(
			answer(
				service({ agents: [agentMatch()], open_findings: counts({ high: 1 }) }),
				service({
					id: 9,
					port: 22,
					name: null,
					product: null,
					version: null,
					asset: ref({ id: 7, value: "203.0.113.9" }),
					agents: [agentMatch({ state: "suggested" })]
				})
			)
		)
		const card = await render()
		expect(getServices.mock.calls[0][0]).toMatchObject({
			customer_codes: ["ACME"],
			agent_id: "014",
			hostname: "web-01",
			state: "open",
			// It shows the first 50.
			sort: "vulnerability"
		})
		expect(card.find("[data-testid=agent-exposure-summary]").text()).toBe(
			"External scans found this agent behind these open ports."
		)

		const known = card.find("[data-testid=agent-exposure-service-2]")
		expect(known.text().replace(/\s+/g, " ")).toMatch(
			/^192\.0\.2\.10 ?443\/tcp ?http · nginx 1\.24\.0 ?Exposures ?1 ?high ?Vulnerabilities/
		)
		expect(known.attributes("href")).toBe("/attack-surface?customer=ACME&tab=services&service=2")
		const suggested = card.find("[data-testid=agent-exposure-service-9]")
		expect(suggested.text().replace(/\s+/g, " ")).toMatch(/^203\.0\.113\.9 ?22\/tcp ?Not recognised ?suggested$/)
	})

	it("says what is vulnerable in this agent's own software on each port, or why that isn't known", async () => {
		const other = agentMatch({
			agent: exposedAgent({ agent_id: "015", hostname: "web-02" }),
			software: [software({ name: "Apache HTTP Server", vulnerabilities: rated({ critical: 9 }) })]
		})
		const vulnerable = software({ vulnerabilities: rated({ high: 2, medium: 1, low: 4 }) })
		const ports = [
			[2, [other, agentMatch({ software: [vulnerable, software({ id: 8, name: "OpenSSL" })] })]],
			[3, [other, agentMatch({ software: [software()] })]],
			[4, [other, agentMatch({ software: [untraced("container")] })]],
			[5, [other, agentMatch({ state: "suggested" })]],
			[
				6,
				[
					agentMatch({
						software: [
							vulnerable,
							untraced("container"),
							software({ ...vulnerable, name: "Exim", epss: 0.5 })
						]
					})
				]
			]
		] as const
		getServices.mockResolvedValue(
			answer(...ports.map(([id, agents]) => service({ id, agents: [...agents], vulnerable: "listed" })))
		)
		const card = await render()
		const said = (id: number) =>
			card.find(`[data-testid=agent-exposure-vulnerable-${id}]`).text().replace(/\s+/g, " ")
		expect(said(2)).toMatch(/^Vulnerabilities ?NGINX ?2 ?high ?1 ?medium ?\+4$/)
		expect(said(3)).toMatch(/^Vulnerabilities ?None listed$/)
		expect(said(4)).toMatch(/^Vulnerabilities ?Not known: in a container$/)
		expect(said(6)).toMatch(/^Vulnerabilities ?Exim ?2 ?high.*NGINX ?2 ?high.*Rest not known: in a container$/)
		// Another agent's software says nothing of this one, nor does a suggestion.
		expect(card.text()).not.toContain("Apache")
		expect(card.find("[data-testid=agent-exposure-vulnerable-5]").exists()).toBe(false)
	})

	it("says when nobody has confirmed any of them: another agent there doesn't count for this one", async () => {
		const other = agentMatch({ agent: exposedAgent({ agent_id: "015", hostname: "web-02" }) })
		getServices.mockResolvedValue(answer(service({ agents: [other, agentMatch({ state: "suggested" })] })))
		const card = await render()
		expect(card.find("[data-testid=agent-exposure-summary]").text()).toContain("Nobody has confirmed it yet.")
		expect(card.text()).toContain("suggested")
	})

	it("shows nothing for an agent no scan reaches, and asks nothing for one without a customer", async () => {
		getServices.mockResolvedValue(answer())
		expect((await render()).find("[data-testid=agent-exposure-card]").exists()).toBe(false)
		wrapper?.unmount()

		getServices.mockClear()
		expect(
			(await render({ ...AGENT, customer_code: null })).find("[data-testid=agent-exposure-card]").exists()
		).toBe(false)
		expect(getServices).not.toHaveBeenCalled()
	})

	it("says that it couldn't be read, and reads again", async () => {
		getServices
			.mockRejectedValueOnce(new Error("no answer"))
			.mockResolvedValue(answer(service({ agents: [agentMatch()] })))
		const card = await render()
		expect(card.find("[data-testid=agent-exposure-failure]").exists()).toBe(true)
		await card.find("button").trigger("click")
		await flushPromises()
		expect(card.find("[data-testid=agent-exposure-failure]").exists()).toBe(false)
		expect(card.find("[data-testid=agent-exposure-service-2]").exists()).toBe(true)
	})
})
