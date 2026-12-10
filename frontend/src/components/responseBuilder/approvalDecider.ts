import type { InjectionKey, Ref } from "vue"
// Who decides for an approval card (D38). On the canvas it is the builder itself (bound to the open run); in the
// approvals queue each item provides a decider bound to its own run, so the very same ApprovalCard decides an
// action of any run through the existing approve / deny / withdraw routes and their refusals. ApprovalCard reads
// exactly these members, nothing else of the builder.
import type { ApprovalNotice } from "./approvalCard"
import { inject } from "vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"

/** The run fields an approval card reads (its status, launch time, simulated flag and R47's mode_changed). */
export interface ApprovalRunView {
	status?: string | null
	created_at?: string | null
	simulated?: boolean
	mode_changed?: unknown
}

export interface ApprovalDecider {
	approveNode: (nodeId: string) => unknown
	denyNode: (nodeId: string) => unknown
	withdrawNode: (nodeId: string) => unknown
	acknowledgeDrift: (nodeId: string) => unknown
	approvalNotice: (nodeId: string) => ApprovalNotice | null
	onApprovalExpired: (nodeId: string, deadlineMs: number) => void
	/** The decision in flight: its node and kind (a node id of '' disables every button without a spinner). */
	deciding: Readonly<Ref<{ nodeId: string; kind: string } | null>>
	/** When this card's run was last read (ms): anchors a result's seconds-left when it carries no time of its own. */
	lastPollAt: Readonly<Ref<number>>
	runStatus: Readonly<Ref<ApprovalRunView | null>>
	pollLost?: Readonly<Ref<boolean>>
	refreshRun?: () => void
	/** RB-14: open a run in the builder's run view (the run history's path; it asks first on unsaved changes). */
	openRun?: (runId: string) => unknown
	/** RB-14: whether the caller may view that run (the server's own rule: its status read answers). */
	runViewable?: (runId: string) => Promise<boolean>
	/** RB-14: the run this card belongs to (the builder's open run, a queue item's own); never offered as "that run". */
	runId?: Readonly<Ref<string | null>>
	/**
	 * RB-10D: the confirm-first path a real decider provides (the builder's open run, a queue item): Approve, Deny and
	 * Withdraw each ask first, naming the action, its target and the customer from the record, and Deny and Withdraw take
	 * an optional reason. A decider without it (a test fake) decides at once through the three members above.
	 */
	confirmDecision?: (nodeId: string, kind: "approve" | "deny" | "withdraw") => unknown
}

export const ApprovalDeciderKey: InjectionKey<ApprovalDecider> = Symbol("rb-approval-decider")

/** The decider an approval card uses: the one an ancestor provides (a queue item), else the builder's own. */
export function useApprovalDecider(): ApprovalDecider {
	return inject(ApprovalDeciderKey, null) ?? useBuilderContext()
}
