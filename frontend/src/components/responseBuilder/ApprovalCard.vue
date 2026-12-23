<template>
	<div v-if="view.mode === 'awaiting'" class="rb-approval" :class="{ 'rb-approval--flat': flat }">
		<!-- the approvals queue's item draws its own header and record in the head's place (it gets the countdown) -->
		<slot v-if="flat" name="head" :expiry="view.expiry" :ended="view.ended" />
		<!-- in the queue, what Approve runs stays in view, above the buttons that act on it -->
		<div v-if="flat && $slots.details" class="rb-approval-record"><slot name="details" /></div>
		<div class="rb-approval-main">
			<div class="rb-approval-text">
				<div v-if="!flat || view.ended" class="rb-approval-head" :class="{ 'is-ended': view.ended }">
					<!-- RB-5: a run that ended with this row still open: nothing will decide it, so it never reads "Awaiting" -->
					<span class="rb-approval-glyph" role="img" :aria-label="stateWord" :title="stateWord">
						<Icon :name="view.ended ? 'carbon:warning-alt' : 'carbon:locked'" :size="15" />
					</span>
					<span class="rb-approval-title">
						<Breakable v-if="label" :text="label" />
						<template v-else>{{ stateWord }}</template>
					</span>
					<span v-if="label && view.ended" class="rb-approval-state">{{ stateWord }}</span>
					<span
						v-if="view.expiry && !flat"
						class="rb-approval-expiry"
						:class="{ expired: view.expiry.expired }"
						:title="view.expiry.at ?? undefined"
					>
						{{ view.expiry.text }}
					</span>
				</div>
				<!-- the host it acts on, as the run recorded it (the queue's item shows its own target field) -->
				<p v-if="!view.ended" class="rb-approval-hint">
					<template v-if="host">On <bdi class="rb-approval-host" data-test="approval-host"><Breakable :text="host" mono /></bdi>. </template>{{ hint }}
				</p>
				<p v-if="requeued" class="rb-approval-requeued">{{ requeued }}</p>
			</div>

			<div v-if="untrusted.length || modeChangedShown || notice" class="rb-approval-warn">
				<div v-if="untrusted.length" class="rb-approval-taint">
					<Icon name="carbon:warning-alt-filled" :size="14" />
					<div>
						<strong>{{ shuffle ? "Includes data fetched from external sources or Shuffle." : "Includes data fetched from external / endpoint sources." }}</strong>
						{{ view.ended ? "These inputs are not analyst-typed:" : "Verify it before approving — these inputs are not analyst-typed:" }}
						<ul>
							<li v-for="u in untrusted" :key="u.input">
								<code>{{ visibleText(u.input) }}</code> ← from block <code>{{ visibleText(u.source) }}</code>
								<span v-if="u.blockType" class="rb-approval-type">({{ visibleText(u.blockType) }})</span>
							</li>
						</ul>
					</div>
				</div>

				<!-- R47: the run was launched under another endpoint mode than the backend's now: Approve is refused, so it is
				     never offered; Deny and Withdraw still close the action. The server's fixed text, as text. -->
				<div v-if="modeChangedShown" class="rb-approval-notice k-closed rb-approval-mode" role="status">
					<p class="rb-approval-notice-title">
						<Icon name="carbon:warning-alt-filled" :size="12" />
						{{ MODE_CHANGED_TITLE }}
					</p>
					<p class="rb-approval-notice-msg">{{ visibleText(modeChanged) }}</p>
				</div>

				<div v-if="notice" ref="noticeEl" class="rb-approval-notice" :class="`k-${notice.kind}`" role="alert" tabindex="-1">
					<p v-if="noticeTitle" class="rb-approval-notice-title">
						<Icon name="carbon:warning-alt-filled" :size="12" />
						{{ noticeTitle }}
					</p>
					<p class="rb-approval-notice-msg">{{ visibleText(notice.message) }}</p>
					<!-- SBD-1: a Shuffle refusal (SH3, SB-1, SB-4) keeps the block waiting: nothing ran, Deny / Withdraw stay -->
					<p v-if="shuffleKept" class="rb-approval-notice-wait">{{ shuffleKept }}</p>
					<p v-if="notice.kind === 'wait' && waitShowsTime(notice.code)" class="rb-approval-notice-wait">{{ waitText(notice) }}</p>
					<!-- RB-14: a host lock names the run holding it; offered only once the server says this caller may view it -->
					<DecisionButton
						v-if="viewableHolder"
						small
						tone="ter"
						icon="carbon:launch"
						class="rb-approval-holder"
						data-test="open-holder-run"
						@click="openHolder"
					>
						Open that run
					</DecisionButton>
					<table v-if="noticeRows.length" class="rb-approval-diff">
						<caption class="rb-diff-cap">{{ diffCaption(target) }}</caption>
						<thead>
							<tr>
								<th scope="col" class="rb-diff-h">Field</th>
								<th scope="col" class="rb-diff-h">When queued</th>
								<th scope="col" class="rb-diff-h">Now</th>
							</tr>
						</thead>
						<tbody>
							<tr v-for="row in noticeRows" :key="row.field">
								<th scope="row" class="rb-diff-k">{{ visibleText(row.label) }}</th>
								<td class="rb-diff-v">
									<!-- SBD-2: a list value (a workflow's routes) one item per line, each Shuffle's text in a <bdi> -->
									<ul v-if="row.queuedList" class="rb-diff-list">
										<li v-for="(item, i) in row.queuedList" :key="i"><bdi>{{ visibleText(item) }}</bdi></li>
									</ul>
									<template v-else>{{ visibleText(row.queued) }}</template>
									<p v-if="row.queuedMore" class="rb-diff-more" data-test="diff-routes-more">{{ MORE_ROUTES_TEXT }}</p>
								</td>
								<td class="rb-diff-v rb-diff-now">
									<ul v-if="row.nowList" class="rb-diff-list">
										<li v-for="(item, i) in row.nowList" :key="i"><bdi>{{ visibleText(item) }}</bdi></li>
									</ul>
									<template v-else>{{ visibleText(row.now) }}</template>
									<p v-if="row.nowMore" class="rb-diff-more" data-test="diff-routes-more">{{ MORE_ROUTES_TEXT }}</p>
								</td>
							</tr>
						</tbody>
					</table>
					<DecisionButton
						v-if="view.acknowledge"
						tone="errf"
						:small="!flat"
						icon="carbon:checkmark"
						class="rb-approval-ack"
						:loading="isDeciding('approve')"
						:disabled="!!deciding"
						@click="acknowledgeDrift(nodeId)"
					>
						Acknowledge and approve
					</DecisionButton>
				</div>
			</div>

			<div v-if="view.approve || view.deny || view.withdraw || $slots['actions-end']" class="rb-approval-actions">
				<DecisionButton
					v-if="view.approve"
					tone="errf"
					:small="!flat"
					icon="carbon:checkmark"
					:loading="isDeciding('approve')"
					:disabled="!!deciding"
					@click="decide('approve')"
				>
					Approve &amp; run
				</DecisionButton>
				<DecisionButton v-if="view.deny" tone="ter" :small="!flat" :loading="isDeciding('deny')" :disabled="!!deciding" @click="decide('deny')">
					Deny
				</DecisionButton>
				<DecisionButton
					v-if="view.withdraw"
					tone="ter"
					:small="!flat"
					:loading="isDeciding('withdraw')"
					:disabled="!!deciding"
					@click="decide('withdraw')"
				>
					Withdraw
				</DecisionButton>
				<slot name="actions-end" />
			</div>

			<div v-if="view.lockText || (!flat && $slots.details)" class="rb-approval-after">
				<p v-if="view.lockText" class="rb-approval-hint rb-approval-locked">{{ view.lockText }}</p>
				<!-- under a block's row, what Approve runs sits behind Details (closed in a pane, open in a wide step) -->
				<div v-if="!flat && $slots.details" class="rb-approval-details" :class="{ 'is-open': detailsOpen }">
					<button
						type="button"
						class="rbc-link rb-approval-details-toggle"
						:aria-expanded="detailsOpen ? 'true' : 'false'"
						:aria-controls="detailsId"
						data-test="approval-details-toggle"
						@click="detailsOpen = !detailsOpen"
					>
						<Icon :name="detailsOpen ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="12" />
						Details
					</button>
					<div :id="detailsId" class="rb-approval-details-body"><slot name="details" /></div>
				</div>
			</div>
		</div>
	</div>

	<template v-else-if="view.mode === 'running-approved'">
		<div class="rb-approval-running" :class="{ lost }" role="status">
			<div class="rb-approval-running-in">
				<span class="rb-approval-dot" aria-hidden="true" />
				<div class="rb-approval-running-text">
					<p class="rb-approval-running-t">{{ lost ? LOST_CONTACT_TEXT : RUNNING_APPROVED_TEXT }}</p>
					<p class="rb-approval-running-by">Approved by {{ visibleText(view.decidedBy) }}</p>
				</div>
				<DecisionButton v-if="lost" small tone="ter" icon="carbon:renew" class="rb-approval-refresh" @click="refresh">Refresh</DecisionButton>
			</div>
		</div>
		<div v-if="$slots.details" class="rb-approval-record"><slot name="details" /></div>
	</template>

	<!-- no gate to show (a block running that needed no approval): what its record carries still shows -->
	<div v-else-if="$slots.details" class="rb-approval-record"><slot name="details" /></div>
</template>

<script setup lang="ts">
import type { ApprovalTarget } from "./approvalCard"
// The approval card (D28, D29) for one awaiting change action, driven by the node's run result alone (so the
// approvals queue can reuse it): Approve / Deny by the server's `can_decide`, Withdraw by `can_withdraw`, the
// expiry counted down each minute, and a refusal's notice (the drift diff and its acknowledgement, a target
// that changed, a lock, the approver cap or a Shuffle refusal that keeps it waiting). Every value the server sent is
// text through visibleText.
// Drawn as the run's decision card (decisionCard.scss): the block's name and the countdown, one line of what approving
// does, the small actions; what Approve runs (the `details` slot: NodeCards' recorded inputs and Shuffle target) sits
// behind Details under them. `flat` is the approvals queue's item: no card of its own (the item is the card), its
// header through the `head` slot, the record in view above full-size actions, and `actions-end` beside them.
import type { UntrustedSourceRow } from "./blockNames"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { computed, nextTick, onBeforeUnmount, ref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import {
	activeNotice,
	approvalCardView,
	approvalDeadlineMs,
	approvalHint,
	approvalTargetOf,
	diffCaption,
	ENDED_APPROVAL_TITLE,
	expiryView,
	isShuffleTarget,
	LOST_CONTACT_TEXT,
	MODE_CHANGED_TITLE,
	nextCardTickMs,
	requeuedNote,
	rowsForTarget,
	runModeChanged,
	RUNNING_APPROVED_TEXT,
	shuffleKeptText,
	waitNoticeTitle,
	waitShowsTime,
	waitText
} from "./approvalCard"
import { useApprovalDecider } from "./approvalDecider"
import { launchedInputs } from "./blockView"
import Breakable from "./Breakable.vue"
import DecisionButton from "./DecisionButton.vue"
import { isSimulatedRun } from "./runState"
import { MORE_ROUTES_TEXT } from "./shuffle"
import { visibleText } from "./untrustedText"

const props = defineProps<{
	nodeId: string
	result: PlaybookNodeRun
	risk?: string | null
	untrusted: UntrustedSourceRow[]
	/** The block's name, in the card's first line; without one the line reads the state ("Awaiting approval"). */
	label?: string | null
	/** The approvals queue's item: see above. */
	flat?: boolean
}>()

defineSlots<{
	head?: (props: { expiry: { expired: boolean; text: string; at: string | null } | null; ended: boolean }) => unknown
	details?: () => unknown
	"actions-end"?: () => unknown
}>()

// D38: the builder (the open run), or the approvals queue item this card sits in (its own run)
const builder = useApprovalDecider()
const { approveNode, denyNode, withdrawNode, acknowledgeDrift, approvalNotice, onApprovalExpired, deciding, lastPollAt, runStatus } = builder

/**
 * RB-10D: a decision button asks first through the decider's confirm (the action, target and customer from the record,
 * and for Deny and Withdraw an optional reason); a decider without one decides at once.
 */
function decide(kind: "approve" | "deny" | "withdraw") {
	if (builder.confirmDecision) {
		builder.confirmDecision(props.nodeId, kind)
		return
	}
	if (kind === "approve") approveNode(props.nodeId)
	else if (kind === "deny") denyNode(props.nodeId)
	else withdrawNode(props.nodeId)
}

// what Approve runs, behind Details: closed until opened (a wide card shows it anyway, by its own width)
const detailsOpen = ref(false)
const detailsId = `rb-approval-details-${useId()}`

const now = ref(Date.now())
let tickTimer: ReturnType<typeof setTimeout> | null = null
const noticeEl = ref<HTMLElement | null>(null)

// The node's own receive time anchors its seconds-left (a restored or reopened result keeps the time it was read).
const receivedAt = computed(() => (typeof props.result.received_at === "number" ? props.result.received_at : lastPollAt.value))
const deadline = computed(() => approvalDeadlineMs(props.result, receivedAt.value, runStatus.value?.created_at))
const rawNotice = computed(() => approvalNotice(props.nodeId))
// A wait notice lapses at its time, and a drift that can't be acknowledged is no notice (activeNotice).
const notice = computed(() => activeNotice(rawNotice.value, now.value))
// The notice's heading: R47's mode change, or SBD-1's for each Shuffle wait refusal (a lock or the cap has none).
const noticeTitle = computed(() => {
	const n = notice.value
	if (n?.kind === "closed" && n.code === "mode_changed") return MODE_CHANGED_TITLE
	if (n?.kind === "wait") return waitNoticeTitle(n.code)
	return ""
})
// SBD-1: a Shuffle wait refusal's kept-waiting line ('' for a lock or the cap)
const shuffleKept = computed(() => (notice.value?.kind === "wait" ? shuffleKeptText(notice.value.code) : ""))
// SH4: a Shuffle change acts on the customer's tools through Shuffle (SB-5: or one entry of its datastore): its drift
// diff, hint and lock lines say so
const target = computed<ApprovalTarget>(() => approvalTargetOf(props.result.node_type))
const shuffle = computed(() => isShuffleTarget(target.value))
const noticeRows = computed(() =>
	notice.value && notice.value.kind !== "wait" ? rowsForTarget(notice.value.rows, target.value) : []
)
// R47: the run-level `mode_changed` (read defensively: an older backend has none). A coded 409 refusal of the same
// kind already says it in the notice, so it is said once.
const modeChanged = computed(() => runModeChanged(runStatus.value))
const modeChangedShown = computed(
	() => !!modeChanged.value && !(notice.value?.kind === "closed" && notice.value.code === "mode_changed")
)
const view = computed(() =>
	approvalCardView({
		result: props.result,
		risk: props.risk,
		deadlineMs: deadline.value,
		nowMs: now.value,
		notice: rawNotice.value,
		runStatus: runStatus.value?.status ?? null,
		modeChanged: modeChanged.value,
		target: target.value
	})
)
// the state in words: the first line reads it when the card has no block name, else the lock glyph carries it
const stateWord = computed(() => (view.value.ended ? ENDED_APPROVAL_TITLE : "Awaiting approval"))
const hint = computed(() => approvalHint(view.value, isSimulatedRun(runStatus.value), target.value))
// the host an endpoint change acts on, from the recorded inputs Approve runs (never the canvas binding); a Shuffle change has none
const host = computed(() => (props.flat || shuffle.value ? "" : (launchedInputs(props.result)?.hostname ?? "").trim()))
// D34: a change put back for a fresh approval after an interrupted attempt that may have run (R18 `data.requeued`).
const requeued = computed(() => requeuedNote(props.result, target.value))
// The poller gave up on the run while this approved action ran: say so, and offer a read of the run again.
const lost = computed(() => builder.pollLost?.value === true)
function refresh() {
	builder.refreshRun?.()
}

// RB-14: the run holding the host's lock (host_locked only), and that id once the server answered that this caller may
// view it (its status read). A stale answer (the notice moved on to another holder meanwhile) is dropped.
// The run this card belongs to is never "that run" (two change blocks of one run can wait on the same host).
const holderId = computed(() => {
	const n = notice.value
	if (n?.kind !== "wait" || n.code !== "host_locked" || !n.holderRunId) return null
	return n.holderRunId === (builder.runId?.value ?? null) ? null : n.holderRunId
})
const viewableHolder = ref<string | null>(null)
watch(
	holderId,
	async id => {
		viewableHolder.value = null
		if (!id || !builder.runViewable || !builder.openRun) return
		const ok = await builder.runViewable(id)
		viewableHolder.value = ok && holderId.value === id ? id : null
	},
	{ immediate: true }
)
function openHolder() {
	if (viewableHolder.value) builder.openRun?.(viewableHolder.value)
}

function isDeciding(kind: "approve" | "deny" | "withdraw"): boolean {
	return deciding.value?.nodeId === props.nodeId && deciding.value?.kind === kind
}

// One timer, re-armed for the next minute boundary of the countdown or a wait notice lapsing (and when either moves).
function clearTick() {
	if (tickTimer) {
		clearTimeout(tickTimer)
		tickTimer = null
	}
}
function arm() {
	clearTick()
	now.value = Date.now()
	const wait = nextCardTickMs(deadline.value, rawNotice.value, now.value)
	if (wait == null) return
	tickTimer = setTimeout(arm, wait)
}
watch([deadline, rawNotice], arm, { immediate: true })

// A refusal replaces the button that was just pressed: move focus to the notice (and its Acknowledge), never the page.
watch(
	() => notice.value,
	async (n, old) => {
		if (!n || n === old) return
		await nextTick()
		noticeEl.value?.focus()
	}
)
onBeforeUnmount(clearTick)

// Once past its deadline the server settles the approval 'expired' on the next read: ask for that read once.
watch(
	() => (deadline.value != null && expiryView(deadline.value, now.value).expired ? deadline.value : null),
	d => {
		if (d != null) onApprovalExpired(props.nodeId, d)
	},
	{ immediate: true }
)
</script>

<style scoped lang="scss">
@use "./decisionCard" as dc;

.rb-approval {
	@include dc.card;
	.rb-approval-main {
		@include dc.main;
	}
	.rb-approval-text {
		@include dc.text;
	}
	.rb-approval-warn {
		@include dc.warn;
	}
	.rb-approval-actions {
		@include dc.actions;
	}
	.rb-approval-after {
		@include dc.after;
	}
	.rb-approval-head {
		@include dc.head;
	}
	.rb-approval-glyph {
		@include dc.glyph;
	}
	.rb-approval-title {
		@include dc.title;
	}
	.rb-approval-state {
		flex: 1 1 100%;
		font-size: 12px;
		color: var(--rb-ink-warning);
	}
	.rb-approval-expiry {
		@include dc.meta;
		white-space: nowrap; /* rb-nowrap: a short countdown ("expires in 54 min") */
		&.expired {
			color: var(--rb-fg-2);
		}
	}
	.rb-approval-hint {
		@include dc.line;
	}
	.rb-approval-host {
		font-size: 12px;
		font-weight: 600;
	}
	.rb-approval-requeued {
		@include dc.line;
		font-weight: 600;
		color: var(--rb-ink-warning);
	}
	.rb-approval-locked {
		@include dc.note;
	}
	.rb-approval-taint {
		@include dc.notice;
		flex-direction: row;
		gap: 7px;
		color: var(--rb-fg-2);
		> :first-child {
			color: var(--rb-ink-warning);
			flex-shrink: 0;
			margin-top: 1px;
		}
		> div {
			min-width: 0;
		}
		strong {
			color: var(--rb-fg);
		}
		ul {
			margin: 4px 0 0;
			padding-left: 16px;
		}
		code {
			font-family: var(--rb-mono);
			font-size: 11px;
			padding: 0 3px;
			border-radius: 3px;
			background: color-mix(in srgb, var(--warning-color) 16%, transparent);
		}
	}
	.rb-approval-type {
		color: var(--rb-fg-2);
	}
	.rb-approval-notice {
		@include dc.notice;
		&:focus-visible {
			outline: 2px solid var(--primary-color);
			outline-offset: 2px;
		}
		&.k-closed {
			--rb-dc-nk: var(--error-color);
			--rb-dc-nki: var(--rb-ink-error);
		}
	}
	.rb-approval-notice-title {
		@include dc.notice-title;
	}
	.rb-approval-notice-msg {
		margin: 0;
		white-space: pre-wrap;
		overflow-wrap: anywhere;
	}
	.rb-approval-notice-wait {
		margin: 0;
		font-weight: 600;
		color: var(--rb-ink-warning);
	}
	.rb-approval-holder,
	.rb-approval-ack {
		align-self: flex-start;
	}
	.rb-approval-diff {
		width: 100%;
		table-layout: fixed;
		border-collapse: separate;
		border-spacing: 10px 3px;
		margin: 0;
		padding: 3px 0;
		border-radius: var(--rb-rs);
		background: var(--rb-fill);
		font-size: 11px;
		th,
		td {
			padding: 0;
			text-align: left;
			vertical-align: top;
		}
	}
	.rb-diff-cap {
		caption-side: top;
		text-align: left;
		font-weight: 600;
		color: var(--rb-fg-2);
		padding: 0 0 4px;
	}
	.rb-diff-h {
		font-weight: 600;
		color: var(--rb-fg-2);
	}
	.rb-diff-k {
		font-weight: 600;
		color: var(--rb-fg);
		overflow-wrap: anywhere;
	}
	.rb-diff-v {
		font-family: var(--rb-mono);
		font-size: 11px;
		color: var(--rb-fg-2);
		white-space: pre-wrap;
		overflow-wrap: anywhere;
		min-width: 0;
	}
	.rb-diff-now {
		color: var(--rb-ink-warning);
	}
	.rb-diff-more {
		margin: 2px 0 0;
		font-style: italic;
		color: var(--rb-fg-2);
	}
	.rb-diff-list {
		margin: 0;
		padding-left: 14px;
		list-style: disc;
		li {
			overflow-wrap: anywhere;
			white-space: pre-wrap;
		}
	}
	.rb-approval-details {
		@include dc.details(".rb-approval-details-toggle", ".rb-approval-details-body");
	}
}
// what Approve runs, wherever it is shown: one column of recorded values
.rb-approval-record {
	display: flex;
	flex-direction: column;
	gap: 8px;
	min-width: 0;
}
// the approvals queue's item is the card: no second frame, its parts at the item's own rhythm
.rb-approval--flat {
	padding: 0;
	border: 0;
	border-radius: 0;
	background: none;
	gap: 10px;
	.rb-approval-main {
		gap: 10px;
	}
	.rb-approval-hint {
		color: var(--rb-fg-2);
		line-height: 1.45;
	}
}
.rb-approval-running {
	@include dc.card;
	--rb-dc-k: var(--info-color);
	--rb-dc-ki: var(--rb-ink-info);
	p {
		margin: 0;
	}
	.rb-approval-running-in {
		display: flex;
		align-items: flex-start;
		flex-wrap: wrap;
		gap: 8px;
		min-width: 0;
	}
	.rb-approval-running-text {
		display: flex;
		flex-direction: column;
		gap: 2px;
		flex: 1 1 160px;
		min-width: 0;
	}
	.rb-approval-running-t {
		font-size: 12px;
		font-weight: 600;
		line-height: 1.4;
		color: var(--rb-dc-ki);
	}
	.rb-approval-running-by {
		font-size: 11px;
		color: var(--rb-fg-2);
	}
	&.lost {
		--rb-dc-k: var(--warning-color);
		--rb-dc-ki: var(--rb-ink-warning);
		.rb-approval-dot {
			background: var(--warning-color);
			animation: none;
		}
	}
}
.rb-approval-dot {
	flex-shrink: 0;
	width: 8px;
	height: 8px;
	margin-top: 5px;
	border-radius: 50%;
	background: var(--info-color);
	animation: rb-approval-pulse 1s ease-in-out infinite;
}
@keyframes rb-approval-pulse {
	0%,
	100% {
		opacity: 1;
	}
	50% {
		opacity: 0.35;
	}
}
@media (prefers-reduced-motion: reduce) {
	.rb-approval-dot {
		animation: none;
	}
}
</style>
