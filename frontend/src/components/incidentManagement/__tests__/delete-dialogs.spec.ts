import type { DialogApiInjection } from "naive-ui/es/dialog/src/DialogProvider"
import type { MessageApiInjection } from "naive-ui/es/message/src/MessageProvider"
import type { VNode } from "vue"
import type { Alert } from "@/types/incidentManagement/alerts"
import type { Case } from "@/types/incidentManagement/cases"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import DeleteUser from "@/components/users/DeleteUser.vue"
import { handleDeleteAlert } from "../alerts/utils"
import { handleDeleteCase } from "../cases/utils"

/**
 * The dialogs that confirm a deletion name what goes. A portal user names their cases and an event names
 * its alert, so the name is text: script in it must not run in the session of whoever presses Delete.
 */

vi.mock("@/api", () => ({ default: {} }))
vi.mock("@/components/common/Icon.vue", () => ({ default: { template: "<i />" } }))
const warning = vi.hoisted(() => vi.fn())
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useDialog: () => ({ warning }),
	useMessage: () => ({})
}))

const NAME = "Test <img src=x onerror=\"document.title='ran'\">"
const dialog = { warning } as unknown as DialogApiInjection
const message = {} as MessageApiInjection

/** The dialog's question, rendered as naive-ui does. */
function question() {
	const [options] = warning.mock.lastCall as [{ content: () => VNode }]
	return mount({ render: options.content })
}

describe("delete dialogs", () => {
	it.each([
		[
			"an alert",
			() => handleDeleteAlert({ alert: { id: 7, alert_name: NAME } as Alert, dialog, message }),
			`7 - ${NAME}`
		],
		[
			"a case",
			() => handleDeleteCase({ caseData: { id: 7, case_name: NAME } as Case, dialog, message }),
			`7 - ${NAME}`
		],
		[
			"a user",
			() =>
				mount(DeleteUser, { props: { user: { id: 7, username: NAME } as never } })
					.get("button")
					.trigger("click"),
			NAME
		]
	])("name %s as text", async (_what, open, name) => {
		await open()
		const wrapper = question()
		expect(wrapper.find("img").exists()).toBe(false)
		expect(wrapper.get("strong").text()).toBe(name)
		expect(wrapper.text()).toMatch(/^Are you sure you want to delete the .+\?$/s)
	})
})
