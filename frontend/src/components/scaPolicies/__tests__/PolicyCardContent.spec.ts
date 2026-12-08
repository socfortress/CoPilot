/** SCA Policies' Detect Agents goes by automatic tags (#1434): what runs, not what is installed. */
import type { ScaPolicyItem } from "@/types/sca"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import PolicyCardContent from "../PolicyCardContent.vue"

const getAgentsForPackage = vi.hoisted(() => vi.fn())

vi.mock("@/api", () => ({ default: { sca: { getAgentsForPackage } } }))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => ({ error: vi.fn(), warning: vi.fn() })
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))
vi.mock("@/components/common/CodeSource.vue", () => ({ default: { template: "<pre />" } }))
vi.mock("@/components/common/PropsList.vue", () => ({ default: { template: "<dl />" } }))

enableAutoUnmount(afterEach)

const POLICY = { id: "cis_mariadb", name: "CIS MariaDB", application: "mariadb", file: "x.yml" } as ScaPolicyItem

async function detect(answer: object) {
	getAgentsForPackage.mockResolvedValue({
		data: { success: true, message: "", display_name: "MySQL / MariaDB", applicable_policies: [], ...answer }
	})
	const w = mount(PolicyCardContent, { props: { policy: POLICY } })
	await w
		.findAll("button")
		.find(button => button.text() === "Detect Agents")
		?.trigger("click")
	await flushPromises()
	return w
}

beforeEach(() => getAgentsForPackage.mockReset())

describe("detect Agents", () => {
	it("lists each agent with its customer and what the software was found by, as text", async () => {
		const evidence = "MariaDB 10.11.6: mariadb<b> is running and listens on port 3306, on this machine only"
		const found = { agent_id: "001", software: "MariaDB", evidence }
		const w = await detect({
			total: 2,
			not_fully_checked: 0,
			matched_agents: [
				{ ...found, agent_name: "db-01", customer_code: "acme" },
				{ ...found, agent_name: "db-01", customer_code: "globex" }
			]
		})

		expect(getAgentsForPackage).toHaveBeenCalledWith("mysql")
		const agents = w.findAll('[data-testid="sca-detected-agent"]').map(agent => agent.text())
		expect(agents).toHaveLength(2)
		expect(agents[0]).toContain("db-01")
		expect(agents[0]).toContain("acme")
		expect(agents[0]).toContain(evidence)
		expect(agents[1]).toContain("globex")
		expect(w.find('[data-testid="sca-not-fully-checked"]').exists()).toBe(false)
	})

	it("says how many agents may run it too, also when it found none", async () => {
		const w = await detect({ total: 0, not_fully_checked: 3, matched_agents: [] })
		expect(w.text()).toContain("No agent found running mariadb")
		expect(w.get('[data-testid="sca-not-fully-checked"]').text()).toContain("3 agents couldn't be fully checked")
	})
})
