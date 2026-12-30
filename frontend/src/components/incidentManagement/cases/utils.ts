import type { DialogApiInjection } from "naive-ui/es/dialog/src/DialogProvider"
import type { MessageApiInjection } from "naive-ui/es/message/src/MessageProvider"
import type { ApiError } from "@/types/common"
import type { Case } from "@/types/incidentManagement/cases"
import { h } from "vue"
import Api from "@/api"
import { getApiErrorMessage } from "@/utils"

export interface DeleteCaseParams {
	caseData: Case
	cbBefore?: () => void
	cbSuccess?: () => void
	cbAfter?: () => void
	cbError?: () => void
	message: MessageApiInjection
	dialog: DialogApiInjection
}

export function handleDeleteCase({
	caseData,
	cbBefore,
	cbSuccess,
	cbAfter,
	cbError,
	dialog,
	message
}: DeleteCaseParams) {
	dialog.warning({
		title: "Confirm",
		// A portal user can name a case: text, never HTML.
		content: () =>
			h("div", [
				"Are you sure you want to delete the Case:",
				h("br"),
				h("strong", `${caseData.id} - ${caseData.case_name}`),
				" ?"
			]),
		positiveText: "Yes I'm sure",
		negativeText: "Cancel",
		onPositiveClick: () => {
			deleteAlert({ caseData, cbBefore, cbSuccess, cbAfter, cbError, dialog, message })
		},
		onNegativeClick: () => {
			message.info("Delete canceled")
		}
	})
}

export function deleteAlert({ caseData, cbBefore, cbSuccess, cbAfter, cbError, message }: DeleteCaseParams) {
	if (cbBefore && typeof cbBefore === "function") {
		cbBefore()
	}

	Api.incidentManagement.cases
		.deleteCase(caseData.id)
		.then(res => {
			if (res.data.success) {
				message.success("Case was successfully deleted.")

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
				message.error(getApiErrorMessage(err as ApiError) || "Case Delete returned Unauthorized.")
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
