// The approvals queue's state and decisions (D38, R22's frontend half). Two lists from
// `GET /playbooks/approvals`: `decidable` (what the caller may decide; it also feeds the top bar's badge) is read
// every QUEUE_POLL_MS while the page is visible, `mine` (what the caller requested) only while the Approvals view
// shows that tab. Nothing is read while the page is hidden; becoming visible reads at once.
//
// A decision goes through the existing node routes (approve / deny / withdraw) and every refusal they give, read by
// the run page's own pure handlers (approvals.ts): a self-approval or a critical-asset hostname is asked, an R15
// coded refusal becomes the card's notice, anything else an error. Approve first confirms, naming the action, target
// and customer from the server's record; so do Deny and Withdraw (RB-10D), which also take an optional reason. After a decision the list is read again, and the run open in the editor
// (when it is the same run) is read again too.
//
// RB-9D: the same read lists the open prompts apart (`prompts`, `prompt_count`, `prompts_truncated`), never counted in
// the approvals' badge. An answer goes through the respond route the run page uses, bound to the prompt's own run, with
// its refusal rule (RB-6: a 409 `mode_changed` is kept on the card, RB-29D: a 503 "not saved" kept on the card with its
// options enabled and toasted, anything else a toast with the server's message).
import type { VNodeChild } from "vue"
import type { ApprovalAttempt, ApprovalNotice } from "@/components/responseBuilder/approvalCard"
import type { ApprovalDecider } from "@/components/responseBuilder/approvalDecider"
import type { PlaybookApprovalItem, PlaybookApprovalScope, PlaybookPromptItem } from "@/types/playbooks.d"
import { computed, h, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from "vue"
import Api from "@/api"
import { FINGERPRINT_RE } from "@/components/responseBuilder/approvalCard"
import {
	approveConfirm,
	badgeCount,
	criticalHost,
	hostTarget,
	itemKey,
	QUEUE_POLL_MS,
	queueErrorText,
	readApprovals,
	readPrompts
} from "@/components/responseBuilder/approvalsQueue"
import { DECISION_REASON_MAX } from "@/components/responseBuilder/decisionReason"
import { visibleText } from "@/components/responseBuilder/untrustedText"
import { classifyApproveRefusal, confirmSelfApprove, promptRefusalNotice, readApproveRefusal } from "./approvals"
import { askDecisionReason } from "./decisionConfirm"
import { apiErrorText } from "./summaryPost"

/** The part of naive-ui's message API the queue uses. */
export interface QueueMessage {
	success: (text: string) => unknown
	info: (text: string) => unknown
	error: (text: string) => unknown
}

/** The part of naive-ui's dialog API the queue uses (the approve confirmation and the self-approval prompt). */
export interface QueueDialog {
	warning: (options: {
		title: string
		content: string | (() => VNodeChild)
		positiveText: string
		negativeText: string
		/** RB-10D: `false` keeps the dialog open (a reason the server would refuse). */
		onPositiveClick: () => boolean | void
	}) => unknown
}

export interface ApprovalsQueueDeps {
	message: QueueMessage
	dialog: QueueDialog
	typeLabels: { readonly value: Record<string, string> }
	/** Whether the Approvals view is shown (the `mine` list is read only then). */
	viewShown: { readonly value: boolean }
	/** The run open in the editor: a decision on it reads that run again too. */
	openRunId: { readonly value: string | null }
	refreshOpenRun: () => void
	/** Ask the approver to re-type a critical asset's hostname; `resend` sends the approval with what they typed. */
	askCritical: (attempt: ApprovalAttempt, host: string, resend: (typed: string) => void) => void
	/** RB-10D: the longest Deny / Withdraw reason (`decision_reason_max` from /node-types); DECISION_REASON_MAX without it. */
	decisionReasonMax?: { readonly value: number }
}

export interface QueueList {
	items: PlaybookApprovalItem[]
	emptyReason: string | null
	/** SBD-10: the server listed only the newest approvals. */
	truncated: boolean
	loaded: boolean
	loading: boolean
	error: string | null
	/** When the list was last read (ms): anchors each item's seconds-left. */
	receivedAt: number
	/** RB-9D: the open prompts listed apart from the approvals. */
	prompts: PlaybookPromptItem[]
	/** RB-9D: how many listed prompts the caller may answer (never added to the approvals' badge). */
	promptCount: number
	/** RB-9D: the server listed only the newest prompts. */
	promptsTruncated: boolean
}

type DecisionKind = "approve" | "deny" | "withdraw" | "respond"

function emptyList(): QueueList {
	return {
		items: [],
		emptyReason: null,
		truncated: false,
		loaded: false,
		loading: false,
		error: null,
		receivedAt: Date.now(),
		prompts: [],
		promptCount: 0,
		promptsTruncated: false
	}
}

/** Whether the page is visible (no document counts as visible); the builder's run poll reads it too (CF-D1). */
export function visible(): boolean {
	return typeof document === "undefined" || document.visibilityState !== "hidden"
}

function isCancel(err: unknown): boolean {
	if (!err || typeof err !== "object") return false
	const e = err as { name?: unknown; code?: unknown; __CANCEL__?: unknown }
	return e.name === "CanceledError" || e.name === "AbortError" || e.code === "ERR_CANCELED" || e.__CANCEL__ === true
}

export function useApprovalsQueue(deps: ApprovalsQueueDeps) {
	const { message, dialog } = deps
	const lists = reactive<Record<PlaybookApprovalScope, QueueList>>({ decidable: emptyList(), mine: emptyList() })
	const tab = ref<PlaybookApprovalScope>("decidable")
	const badge = computed(() => badgeCount(lists.decidable.items))
	/** SBD-10: the server listed only the newest decidable approvals, so the badge counts only what was listed. */
	const badgeMore = computed(() => lists.decidable.truncated)
	/** RB-9D: the prompts this caller may answer, shown apart from the approvals' badge. */
	const promptBadge = computed(() => lists.decidable.promptCount)
	const promptBadgeMore = computed(() => lists.decidable.promptsTruncated)
	const deciding = ref<{ runId: string; nodeId: string; kind: DecisionKind; option?: string } | null>(null)
	/**
	 * The last decision whose list re-read landed: the item's key, its place in the shown list before the re-read, and
	 * a sequence number. The view moves focus from there when the decided item's card has gone. RB-9D: `list` says
	 * whether it was an approval or a prompt.
	 */
	const decided = ref<{ key: string; index: number; seq: number; list: "approvals" | "prompts" } | null>(null)
	let decidedSeq = 0
	const notices = shallowRef(new Map<string, ApprovalNotice>())
	const expiryRefreshed = new Set<string>()

	const controllers: Record<PlaybookApprovalScope, AbortController | null> = { decidable: null, mine: null }
	const generation: Record<PlaybookApprovalScope, number> = { decidable: 0, mine: 0 }
	let timer: ReturnType<typeof setTimeout> | null = null
	let active = false

	function setNotice(key: string, notice: ApprovalNotice | null) {
		const next = new Map(notices.value)
		if (notice) next.set(key, notice)
		else next.delete(key)
		notices.value = next
	}

	// A notice is kept only while its item is still listed (in either list).
	function pruneNotices() {
		const listed = new Set(
			[...lists.decidable.items, ...lists.mine.items, ...lists.decidable.prompts, ...lists.mine.prompts].map(itemKey)
		)
		if ([...notices.value.keys()].every(k => listed.has(k))) return
		notices.value = new Map([...notices.value].filter(([k]) => listed.has(k)))
	}

	function abort(scope: PlaybookApprovalScope) {
		controllers[scope]?.abort()
		controllers[scope] = null
	}

	/** Read one list (the shown tab when none is named). A newer read supersedes an older one; a failure keeps the last items. */
	async function refresh(scope: PlaybookApprovalScope = tab.value): Promise<void> {
		abort(scope)
		const ctrl = new AbortController()
		controllers[scope] = ctrl
		const gen = ++generation[scope]
		const list = lists[scope]
		list.loading = true
		try {
			const res = await Api.playbooks.listApprovals(scope, { signal: ctrl.signal })
			if (gen !== generation[scope]) return
			const read = readApprovals(res?.data)
			list.items = read.items
			list.emptyReason = read.emptyReason
			list.truncated = read.truncated
			const prompts = readPrompts(res?.data)
			list.prompts = prompts.prompts
			list.promptCount = prompts.promptCount
			list.promptsTruncated = prompts.promptsTruncated
			list.receivedAt = Date.now()
			list.loaded = true
			list.error = null
			pruneNotices()
		} catch (err: unknown) {
			if (gen !== generation[scope] || isCancel(err)) return
			// never a toast for a read: the view says it beside its Refresh
			list.error = queueErrorText(err)
			list.loaded = true
		} finally {
			if (gen === generation[scope]) {
				list.loading = false
				if (controllers[scope] === ctrl) controllers[scope] = null
			}
		}
	}

	function clearTimer() {
		if (timer) {
			clearTimeout(timer)
			timer = null
		}
	}
	function schedule() {
		clearTimer()
		if (active && visible()) timer = setTimeout(tick, QUEUE_POLL_MS)
	}
	function tick() {
		timer = null
		if (!active || !visible()) return
		void refresh("decidable")
		if (deps.viewShown.value && tab.value === "mine") void refresh("mine")
		schedule()
	}
	function onVisibility() {
		if (!active) return
		if (visible()) {
			tick()
			return
		}
		clearTimer()
		abort("decidable")
		abort("mine")
	}

	function start() {
		if (active) return
		active = true
		if (typeof document !== "undefined") document.addEventListener("visibilitychange", onVisibility)
		tick()
	}
	function stop() {
		active = false
		clearTimer()
		abort("decidable")
		abort("mine")
		if (typeof document !== "undefined") document.removeEventListener("visibilitychange", onVisibility)
	}
	onMounted(start)
	onBeforeUnmount(stop)

	// Opening the view, or switching its tab, reads what it shows at once.
	watch(
		() => [deps.viewShown.value, tab.value] as const,
		([shown, scope]) => {
			if (shown && active && visible()) void refresh(scope)
		}
	)

	// --- decisions ---------------------------------------------------------------------------------------------

	function busy(): boolean {
		if (!deciding.value) return false
		message.info("Another decision is still being sent; try again when it finishes")
		return true
	}

	async function afterDecision(item: Pick<PlaybookApprovalItem, "run_id" | "node_id">, list: "approvals" | "prompts" = "approvals") {
		const key = itemKey(item)
		const shown = lists[tab.value]
		const index = (list === "prompts" ? shown.prompts : shown.items).findIndex(i => itemKey(i) === key)
		if (deps.openRunId.value === item.run_id) deps.refreshOpenRun()
		const reads = [refresh("decidable")]
		if (tab.value === "mine" && deps.viewShown.value) reads.push(refresh("mine"))
		await Promise.all(reads)
		decided.value = { key, index, seq: ++decidedSeq, list }
	}

	async function send(item: PlaybookApprovalItem, attempt: ApprovalAttempt): Promise<void> {
		if (busy()) return
		const key = itemKey(item)
		setNotice(key, null)
		deciding.value = { runId: item.run_id, nodeId: item.node_id, kind: "approve" }
		let prompted = false
		try {
			try {
				await Api.playbooks.approveNode(item.run_id, item.node_id, {
					selfApprove: attempt.selfApprove,
					confirmHostname: attempt.confirmHostname,
					acknowledgeDrift: attempt.acknowledgeDrift,
					driftFingerprint: attempt.driftFingerprint
				})
				message.success("Approved — the action is running")
			} catch (err: unknown) {
				const next = classifyApproveRefusal(readApproveRefusal(err), attempt)
				if (next.kind === "self-approve") {
					prompted = true
					confirmSelfApprove(dialog, () => {
						void send(item, { ...attempt, selfApprove: true })
					})
				} else if (next.kind === "critical") {
					prompted = true
					deps.askCritical(attempt, criticalHost(item), typed => {
						void send(item, { ...attempt, confirmHostname: typed })
					})
				} else if (next.kind === "notice") {
					setNotice(key, next.notice)
				} else {
					message.error(next.message || "Couldn't approve the action")
				}
			}
			// the item stays locked until the list is read again: its card would otherwise offer Approve once more
			if (!prompted) await afterDecision(item)
		} finally {
			deciding.value = null
		}
	}

	/** The first approve of an item: a self-requested one already carries the self-approval its dialog confirmed. */
	function attemptFor(item: PlaybookApprovalItem): ApprovalAttempt {
		return { runId: item.run_id, nodeId: item.node_id, selfApprove: item.self_requested === true }
	}

	/**
	 * Approve: first confirm, naming the action, target and customer from the record (and, for a self-requested item,
	 * that it is a self-approval); a recorded critical asset then asks for its hostname before anything is sent. The
	 * refusal-driven prompts (send) stay the fallback when the record turns out wrong.
	 */
	function approve(item: PlaybookApprovalItem) {
		if (busy()) return
		const c = approveConfirm(item, deps.typeLabels.value)
		dialog.warning({
			title: c.title,
			content: () => h("div", { class: "rb-queue-confirm", style: "white-space: pre-wrap; overflow-wrap: anywhere" }, c.content),
			positiveText: c.positiveText,
			negativeText: c.negativeText,
			onPositiveClick: () => {
				const attempt = attemptFor(item)
				const host = criticalHost(item)
				if (hostTarget(item)?.critical && host) {
					deps.askCritical(attempt, host, typed => {
						void send(item, { ...attempt, confirmHostname: typed })
					})
					return
				}
				void send(item, attempt)
			}
		})
	}

	/** "Acknowledge and approve" a drift notice: the one re-send, with its fingerprint (no second confirmation). */
	function acknowledge(item: PlaybookApprovalItem) {
		const n = notices.value.get(itemKey(item))
		if (!n || n.kind !== "drift" || !n.rows.length || !n.fingerprint || !FINGERPRINT_RE.test(n.fingerprint)) return
		if (n.attempt.runId !== item.run_id || n.attempt.nodeId !== item.node_id) return
		void send(item, { ...n.attempt, acknowledgeDrift: true, driftFingerprint: n.fingerprint })
	}

	/**
	 * Send a Deny or a Withdraw (RB-10D: with the confirm's cleaned reason, sent only when there is one). A refusal (a 422
	 * for a reason, a 409 for a decided block) is said with the server's `message` first.
	 */
	async function other(item: PlaybookApprovalItem, kind: "deny" | "withdraw", reason?: string | null): Promise<void> {
		if (busy()) return
		deciding.value = { runId: item.run_id, nodeId: item.node_id, kind }
		try {
			try {
				if (kind === "deny") {
					await (reason ? Api.playbooks.denyNode(item.run_id, item.node_id, reason) : Api.playbooks.denyNode(item.run_id, item.node_id))
					message.info("Action denied")
				} else {
					await (reason
						? Api.playbooks.withdrawNode(item.run_id, item.node_id, reason)
						: Api.playbooks.withdrawNode(item.run_id, item.node_id))
					message.success("Action withdrawn — it will not run")
				}
			} catch (err: unknown) {
				message.error(apiErrorText(err, kind === "deny" ? "Couldn't deny the action" : "Couldn't withdraw the action"))
			}
			// locked until the list is read again, as for an approve
			await afterDecision(item)
		} finally {
			deciding.value = null
		}
	}

	/**
	 * RB-10D: Deny or Withdraw from a card: first confirm, naming the action, target and customer from the record, with an
	 * optional reason bounded by `decision_reason_max`; nothing is sent until it is confirmed.
	 */
	function askOther(item: PlaybookApprovalItem, kind: "deny" | "withdraw") {
		if (busy()) return
		askDecisionReason(dialog, {
			kind,
			item,
			typeLabels: deps.typeLabels.value,
			max: deps.decisionReasonMax?.value ?? DECISION_REASON_MAX,
			onConfirm: reason => {
				void other(item, kind, reason)
			}
		})
	}

	/** RB-9D: a refusal kept on a queued prompt's card (a 409 `mode_changed`, or RB-29D's 503 "not saved"), else null. */
	function promptNotice(item: Pick<PlaybookPromptItem, "run_id" | "node_id">): ApprovalNotice | null {
		return notices.value.get(itemKey(item)) ?? null
	}

	/**
	 * RB-9D: answer a queued prompt with one of its options, through the respond route the run page uses, bound to the
	 * prompt's own run. A 409 `mode_changed` is kept on its card (options disabled, the server's text), as the run page
	 * keeps it; RB-29D: a 503 (the answer wasn't saved) is kept on its card as an error notice with its options enabled,
	 * and toasted. Answering again clears the last notice first. Any other refusal is a toast with the server's message
	 * first. Both lists are read again after.
	 */
	async function answer(item: PlaybookPromptItem, option: string): Promise<void> {
		if (busy()) return
		const key = itemKey(item)
		setNotice(key, null)
		deciding.value = { runId: item.run_id, nodeId: item.node_id, kind: "respond", option }
		try {
			try {
				await Api.playbooks.respondNode(item.run_id, item.node_id, option)
				message.success(`Answered: ${visibleText(option)}`)
			} catch (err: unknown) {
				// RB-6: a 409 mode_changed is kept on the card (no toast); RB-29D: a 503 (not saved) is kept on the card as an
				// error notice, the options enabled, and toasted with the server's message as well
				const n = promptRefusalNotice(err)
				if (n) setNotice(key, n)
				if (!n || n.kind !== "closed") message.error(apiErrorText(err, "Couldn't submit the answer"))
			}
			// locked until the list is read again, as for an approval
			await afterDecision(item, "prompts")
		} finally {
			deciding.value = null
		}
	}

	/** An approval past its deadline is settled 'expired' by the server on the next read: read the lists once. */
	function onExpired(item: PlaybookApprovalItem, deadlineMs: number) {
		const key = `${itemKey(item)}|${Math.round(deadlineMs / 60_000)}`
		if (expiryRefreshed.has(key)) return
		expiryRefreshed.add(key)
		setTimeout(() => {
			if (!active) return
			void refresh("decidable")
			if (tab.value === "mine" && deps.viewShown.value) void refresh("mine")
		}, 1000)
	}

	/**
	 * The decider an item's approval card uses: every decision bound to that item's run and node. `current` reads the
	 * item as last listed (a re-read replaces the object, never the run and node it names).
	 */
	function deciderFor(current: () => PlaybookApprovalItem, scope: PlaybookApprovalScope): ApprovalDecider {
		const key = itemKey(current())
		return {
			approveNode: () => approve(current()),
			denyNode: () => askOther(current(), "deny"),
			withdrawNode: () => askOther(current(), "withdraw"),
			confirmDecision: (_nodeId, kind) => (kind === "approve" ? approve(current()) : askOther(current(), kind)),
			acknowledgeDrift: () => acknowledge(current()),
			approvalNotice: () => notices.value.get(key) ?? null,
			onApprovalExpired: (_nodeId, deadlineMs) => onExpired(current(), deadlineMs),
			deciding: computed(() => {
				const d = deciding.value
				if (!d) return null
				// another run's decision in flight: every button here waits (no spinner)
				return d.runId === current().run_id ? { nodeId: d.nodeId, kind: d.kind } : { nodeId: "", kind: d.kind }
			}),
			lastPollAt: computed(() => lists[scope].receivedAt),
			// SBD-10: R47's reason an approval would be refused now, so the card shows it as on the run page
			runStatus: computed(() => ({ simulated: current().simulated, status: null, created_at: null, mode_changed: current().mode_changed ?? null }))
		}
	}

	return {
		lists,
		tab,
		badge,
		badgeMore,
		promptBadge,
		promptBadgeMore,
		deciding,
		decided,
		refresh,
		deciderFor,
		approve,
		askOther,
		acknowledge,
		other,
		answer,
		promptNotice,
		start,
		stop
	}
}

export type ApprovalsQueue = ReturnType<typeof useApprovalsQueue>
