/**
 * #1414: the card's Delete names one agent, its customer and host name going with its id (an agent id
 * is unique per Wazuh manager only). The confirmation shows the host name the endpoint reported as
 * text, never markup.
 */
import type { Agent } from "@/types/agents"
import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent } from "vue"
import { handleDeleteAgent } from "../utils"

const deleteAgent = vi.hoisted(() => vi.fn())

vi.mock("@/api", () => ({ default: { agents: { deleteAgent } } }))

const HOSTNAME = '<img src="x" onerror="alert(1)">'
const AGENT = { agent_id: "001", customer_code: "GLOBEX", hostname: HOSTNAME } as Agent

function confirm() {
	const dialog = { warning: vi.fn() }
	const message = { success: vi.fn(), error: vi.fn(), info: vi.fn() }
	const cbSuccess = vi.fn()
	const cbError = vi.fn()
	handleDeleteAgent({ agent: AGENT, dialog: dialog as never, message: message as never, cbSuccess, cbError })
	return { options: dialog.warning.mock.calls[0]?.[0], message, cbSuccess, cbError }
}

beforeEach(() => {
	deleteAgent.mockReset().mockResolvedValue({ data: { success: true, message: "Agent 001 deleted successfully" } })
})

describe("deleting an agent from its card (#1414)", () => {
	it("asks first, showing the host name as text", () => {
		const { options } = confirm()
		const wrapper = mount(defineComponent({ render: options.content }))

		expect(wrapper.get("strong").text()).toBe(HOSTNAME)
		expect(wrapper.find("img").exists()).toBe(false)
		expect(deleteAgent).not.toHaveBeenCalled()
	})

	it("deletes that agent: its id, customer and host name", async () => {
		const { options, message, cbSuccess } = confirm()
		options.onPositiveClick()
		await flushPromises()

		expect(deleteAgent).toHaveBeenCalledWith({ agent_id: "001", customer_code: "GLOBEX", hostname: HOSTNAME })
		expect(message.success).toHaveBeenCalledWith("Agent 001 deleted successfully")
		expect(cbSuccess).toHaveBeenCalled()
	})

	it("says why an agent it can't tell apart wasn't deleted", async () => {
		deleteAgent.mockRejectedValue({
			response: {
				status: 409,
				data: {
					success: false,
					message: "More than one of your agents has the id 001: send its customer_code and hostname"
				}
			}
		})
		const { options, message, cbSuccess, cbError } = confirm()
		options.onPositiveClick()
		await flushPromises()

		expect(message.error).toHaveBeenCalledWith(
			"More than one of your agents has the id 001: send its customer_code and hostname."
		)
		expect(cbSuccess).not.toHaveBeenCalled()
		expect(cbError).toHaveBeenCalled()
	})
})
