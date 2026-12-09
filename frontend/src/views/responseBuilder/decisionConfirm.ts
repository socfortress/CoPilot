// RB-10D: the confirm a Deny or a Withdraw asks first, shared by the approvals queue and the run page. It names the
// action, its target and the customer from the record (decisionConfirm), and takes an optional reason
// (DecisionReasonField). The positive button keeps the dialog open while the reason would be refused (the field already
// says why, in the server's words); otherwise `onConfirm` gets the cleaned reason, or null for none.
import type { VNodeChild } from "vue"
import type { PlaybookApprovalItem } from "@/types/playbooks.d"
import { h, reactive } from "vue"
import { decisionConfirm } from "@/components/responseBuilder/approvalsQueue"
import { checkDecisionReason } from "@/components/responseBuilder/decisionReason"
import DecisionReasonField from "@/components/responseBuilder/DecisionReasonField.vue"

/** The part of naive-ui's dialog API a decision confirm uses. */
export interface DecisionDialog {
	warning: (options: {
		title: string
		content: string | (() => VNodeChild)
		positiveText: string
		negativeText: string
		onPositiveClick: () => boolean | void
	}) => unknown
}

export interface DecisionReasonAsk {
	kind: "deny" | "withdraw"
	item: PlaybookApprovalItem
	typeLabels: Record<string, string>
	max: number
	onConfirm: (reason: string | null) => void
}

/** Open the Deny or Withdraw confirm; nothing is sent until its positive button is pressed with an acceptable reason. */
export function askDecisionReason(dialog: DecisionDialog, ask: DecisionReasonAsk): void {
	const c = decisionConfirm(ask.kind, ask.item, ask.typeLabels)
	const state = reactive({ text: "" })
	dialog.warning({
		title: c.title,
		content: () =>
			h(DecisionReasonField, {
				lines: c.content,
				max: ask.max,
				kind: ask.kind,
				modelValue: state.text,
				"onUpdate:modelValue": (v: string) => {
					state.text = v
				}
			}),
		positiveText: c.positiveText,
		negativeText: c.negativeText,
		onPositiveClick: () => {
			const r = checkDecisionReason(state.text, ask.max)
			// keep the dialog open: the field already shows why the reason would be refused
			if (!r.ok) return false
			ask.onConfirm(r.reason)
		}
	})
}
