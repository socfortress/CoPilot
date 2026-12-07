/** The customer's Agents tab exports its agents as a CSV whose cells are all text. */
import type { Customer } from "@/types/customers"
import { flushPromises, mount } from "@vue/test-utils"
import { expect, it, vi } from "vitest"
import CustomerAgents from "../CustomerAgents.vue"

const saveAs = vi.hoisted(() => vi.fn())

vi.mock("file-saver", () => ({ saveAs }))
vi.mock("@/api", () => ({
	default: {
		customers: {
			getCustomerAgents: async () => ({
				data: { success: true, message: "", agents: [{ agent_id: "001", hostname: "web-01", os: "=1+1" }] }
			})
		},
		agents: { getAssetContextSummaries: async () => ({ data: { summaries: [] } }) }
	}
}))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn() })
}))
vi.mock("vue-router", () => ({ useRouter: () => ({ resolve: vi.fn() }) }))
vi.mock("@/components/common/Icon.vue", () => ({ default: { template: "<i />" } }))

it("writes every cell as text", async () => {
	const w = mount(CustomerAgents, {
		props: { customer: { customer_code: "acme" } as Customer },
		global: { stubs: { AgentCard: true } }
	})
	await flushPromises()
	await w
		.findAll("button")
		.find(button => button.text() === "Export")
		?.trigger("click")
	expect(await (saveAs.mock.calls[0]?.[0] as Blob).text()).toBe(`agent_id,hostname,os\r\n001,web-01,"'=1+1"`)
})
