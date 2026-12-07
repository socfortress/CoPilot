import type { DialogApiInjection } from "naive-ui/es/dialog/src/DialogProvider"
import type { MessageApiInjection } from "naive-ui/es/message/src/MessageProvider"
import type { Agent } from "@/types/agents"
import type { ApiError } from "@/types/common"
import { h } from "vue"
import Api from "@/api"
import { getApiErrorMessage } from "@/utils"
import dayjs from "@/utils/dayjs"

export function isAgentOnline(lastSeen: string) {
	const lastSeenDate = dayjs(lastSeen)
	if (!lastSeenDate.isValid()) return false
	if (!dayjs().isAfter(lastSeenDate)) return false

	return lastSeenDate.isAfter(dayjs().subtract(1, "h"))
}

/** Whether the agent answers to what was typed in the Agents page's search box. */
export function matchesSearch(agent: Agent, search: string): boolean {
	const { hostname, ip_address, agent_id, label, os } = agent
	return [hostname, ip_address, agent_id, label, os].join("\n").toLowerCase().includes(search.toLowerCase())
}

export interface DeleteAgentParams {
	agent: Agent
	cbBefore?: () => void
	cbSuccess?: () => void
	cbAfter?: () => void
	cbError?: () => void
	message: MessageApiInjection
	dialog: DialogApiInjection
}

export function handleDeleteAgent({
	agent,
	cbBefore,
	cbSuccess,
	cbAfter,
	cbError,
	dialog,
	message
}: DeleteAgentParams) {
	dialog.warning({
		title: "Confirm",
		// The host name is what the endpoint reported: text, never markup.
		content: () => h("div", ["Are you sure you want to delete the Agent:", h("br"), h("strong", agent.hostname), " ?"]),
		positiveText: "Yes I'm sure",
		negativeText: "Cancel",
		onPositiveClick: () => {
			deleteAgent({ agent, cbBefore, cbSuccess, cbAfter, cbError, dialog, message })
		},
		onNegativeClick: () => {
			message.info("Delete canceled")
		}
	})
}

export function deleteAgent({ agent, cbBefore, cbSuccess, cbAfter, cbError, message }: DeleteAgentParams) {
	if (cbBefore && typeof cbBefore === "function") {
		cbBefore()
	}

	Api.agents
		.deleteAgent({ agent_id: agent.agent_id, customer_code: agent.customer_code, hostname: agent.hostname })
		.then(res => {
			if (res.data.success) {
				message.success(res.data?.message || "Agent was successfully deleted.")

				if (cbSuccess && typeof cbSuccess === "function") {
					cbSuccess()
				}
			} else {
				message.error(res.data?.message || "An error occurred. Please try again later.")

				if (cbError && typeof cbError === "function") {
					cbError()
				}
			}
		})
		.catch(err => {
			if (err.response?.status === 401) {
				message.error(getApiErrorMessage(err as ApiError) || "Agent Delete returned Unauthorized.")
			} else {
				message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
			}

			if (cbError && typeof cbError === "function") {
				cbError()
			}
		})
		.finally(() => {
			if (cbAfter && typeof cbAfter === "function") {
				cbAfter()
			}
		})
}
