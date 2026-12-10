<template>
	<section class="rb-sn" :aria-labelledby="`${uid}-toggle`" data-test="sn" :data-mode="mode">
		<button
			:id="`${uid}-toggle`"
			type="button"
			class="rb-sn-toggle"
			:aria-expanded="open ? 'true' : 'false'"
			:aria-controls="`${uid}-body`"
			data-test="sn-toggle"
			@click="toggle"
		>
			<Icon :name="open ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="14" />
			{{ mode === "run" ? texts.label : SECTION_LABEL }}
			<span v-if="view && unreadCount > 0" class="rb-sn-badge" data-test="sn-unread-badge">{{ unreadText }}</span>
			<span class="rb-sn-hint">{{ toggleHint }}</span>
		</button>

		<div v-if="open" :id="`${uid}-body`" class="rb-sn-body">
			<!-- never asked without a customer (the Apps page before one is chosen) -->
			<div v-if="!customer" class="rb-sn-notice-col" data-test="sn-no-customer">
				<p class="rb-sn-text">{{ noCustomerText }}</p>
				<button v-if="openRunInputs" type="button" class="rb-sn-btn" data-test="sn-open-run-inputs" @click="openRunInputs()">
					<Icon name="carbon:play-filled-alt" :size="12" />
					Open Start · run inputs
				</button>
			</div>
			<!-- SB-1D: the org is shared with another customer: its notifications are never listed, said once, no retry -->
			<p v-else-if="shownShared" class="rb-sn-notice rb-sn-text" role="status" data-test="sn-shared">{{ visibleText(shownShared) }}</p>
			<p v-else-if="mode === 'run' && !hasIds" class="rb-sn-note" data-test="sn-no-ids">{{ NO_RUN_IDS_TEXT }}</p>
			<div v-else class="rb-sn-section" aria-live="polite" :aria-busy="loading ? 'true' : 'false'">
				<div class="rb-sn-head">
					<span class="rb-sn-title">
						<span data-test="sn-order">{{ orderText }}</span>
						<span v-if="view" class="rb-sn-count" data-test="sn-unread">{{ unreadText }}</span>
					</span>
					<!-- hidden while a rate limit's failure shows: its Try again (with the countdown) is the one control -->
					<button
						v-if="!rateLimited"
						type="button"
						class="rb-sn-btn"
						:aria-disabled="loading || waitLeft > 0 ? 'true' : undefined"
						data-test="sn-refresh"
						@click="refresh"
					>
						<Icon name="carbon:renew" :size="12" />
						Refresh
					</button>
				</div>
				<span v-if="loading" class="rb-sn-loading" data-test="sn-loading">
					<Icon name="carbon:circle-dash" :size="12" class="rb-sn-spin" />
					Loading notifications
				</span>
				<FailureBlock v-if="failure" :failure />
				<template v-if="view">
					<p v-if="mode === 'run' && texts.fallbackNote" class="rb-sn-note" data-test="sn-workflow-fallback">{{ texts.fallbackNote }}</p>
					<p v-if="view.note" class="rb-sn-note" data-test="sn-note">{{ visibleText(view.note) }}</p>
					<span v-if="view.unreadOnly" class="rb-sn-tag rb-sn-self-start" data-test="sn-unread-only">{{ UNREAD_ONLY_TAG }}</span>
					<!-- browse only: these counts are the organization's, never a run's -->
					<p v-for="(t, j) in hidden" :key="`h${j}`" class="rb-sn-note" data-test="sn-hidden">{{ t }}</p>
					<ol v-if="rows.length" class="rb-sn-list" data-test="sn-list">
						<li v-for="r in rows" :key="r.key" class="rb-sn-row" data-test="sn-row">
							<div class="rb-sn-row-head">
								<StatusChip :view="r.severity" data-test="sn-severity" />
								<span class="rb-sn-name" data-test="sn-title"><bdi>{{ visibleText(r.title) }}</bdi></span>
								<StatusChip :view="r.readTag" data-test="sn-read" />
								<span v-if="r.amountText" class="rb-sn-tag" data-test="sn-amount">{{ r.amountText }}</span>
								<span v-if="r.truncated" class="rb-sn-tag" data-test="sn-shortened">{{ SHORTENED_TAG }}</span>
							</div>
							<div class="rb-sn-meta">
								<time v-if="r.time" :datetime="r.time.utc" :title="`UTC ${r.time.utc}`" data-test="sn-time">
									{{ r.timeWord }} {{ r.time.local }}
								</time>
								<span v-else data-test="sn-time">Time not given</span>
								<span v-if="r.workflowText" data-test="sn-workflow">Workflow <bdi>{{ visibleText(r.workflowText) }}</bdi></span>
								<span v-if="r.appLine" data-test="sn-app">
									<bdi>{{ visibleText(r.appLine) }}</bdi>
								</span>
							</div>
							<div v-if="r.executionId" class="rb-sn-exec" data-test="sn-exec">
								Execution <code><Breakable :text="r.executionId" mono /></code>
								<button
									type="button"
									class="rb-sn-icon-btn"
									title="Copy the execution id"
									aria-label="Copy the execution id"
									data-test="sn-copy"
									@click="copy(r.key, r.executionId)"
								>
									<Icon name="carbon:copy" :size="12" />
								</button>
								<span v-if="copiedKey === r.key" class="rb-sn-copied" data-test="sn-copied">copied</span>
							</div>
							<a
								v-if="r.referenceUrl"
								class="rb-sn-link"
								:href="r.referenceUrl"
								target="_blank"
								rel="noopener noreferrer"
								data-test="sn-link"
							>
								<Icon name="carbon:launch" :size="12" />
								{{ r.opensRun ? "Open this run in Shuffle" : "Open in Shuffle" }}
							</a>
							<template v-if="r.hasDetails">
								<button
									type="button"
									class="rb-sn-btn rb-sn-self-start"
									:aria-expanded="detailsOpen.has(r.key) ? 'true' : 'false'"
									data-test="sn-details-toggle"
									@click="toggleDetails(r.key)"
								>
									<Icon :name="detailsOpen.has(r.key) ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="12" />
									Details
								</button>
								<div v-if="detailsOpen.has(r.key)" class="rb-sn-details" data-test="sn-details">
									<template v-if="r.description">
										<p class="rb-sn-label">Description</p>
										<p class="rb-sn-pre" data-test="sn-description"><bdi>{{ visibleText(r.description) }}</bdi></p>
									</template>
									<template v-if="r.failureReason">
										<p class="rb-sn-label">Failure reason</p>
										<p class="rb-sn-pre" data-test="sn-failure-reason"><bdi>{{ visibleText(r.failureReason) }}</bdi></p>
									</template>
								</div>
							</template>
						</li>
					</ol>
					<p v-else-if="!loading" class="rb-sn-note" data-test="sn-empty">{{ mode === "run" ? texts.empty : NO_NOTIFICATIONS_TEXT }}</p>
					<p v-if="mode === 'run' && view.more" class="rb-sn-note" data-test="sn-run-older">{{ texts.older }}</p>
					<p v-else-if="more" class="rb-sn-note" data-test="sn-more">{{ more }}</p>
				</template>
			</div>
		</div>
	</section>
</template>

<script setup lang="ts">
import type { PropType } from "vue"
import type { NotificationsFailure, NotificationsView, RunMatch } from "./shuffleNotifications"
// SB-28D: this customer's Shuffle notifications (failed runs, app errors), read only: on the Shuffle app's head in
// Apps & Actions (`browse`), and on a failed Shuffle block's recovery card (`run`, filtered here to that block's run).
// Collapsed, and asked only once opened, never without a customer; refreshed on request. Nothing is ever marked read
// or cleared, and Shuffle is never called from here (the server's GET route only). Every string is Shuffle's: a text
// node through visibleText, inside <bdi>, never markup, never cut here (the server's `truncated` says when it cut).
import { computed, defineComponent, h, onBeforeUnmount, ref, useId, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import Breakable from "./Breakable.vue"
import { SHUFFLE_CUSTOMER_WHERE } from "./catalog"
import { writeClipboard } from "./clipboard"
import { isCanceled } from "./shuffleDatastoreBrowse"
import {
	DEFAULT_NOTIFICATIONS_LIMIT,
	hiddenTexts,
	matchHasIds,
	MAX_NOTIFICATIONS_LIMIT,
	moreText,
	NO_NOTIFICATIONS_TEXT,
	NO_RUN_IDS_TEXT,
	notificationRowView,
	NOTIFICATIONS_FAILED_TEXT,
	notificationsFailure,
	notificationsView,
	ORDER_FAILED_FIRST_TEXT,
	ORDER_NEWEST_TEXT,
	pickForRun,
	runMatchBasis,
	runTexts,
	SECTION_LABEL,
	SHORTENED_TAG,
	UNREAD_ONLY_TAG
} from "./shuffleNotifications"
import StatusChip from "./StatusChip.vue"
import { visibleText } from "./untrustedText"
import { REQUEST_TIMEOUT_MS } from "./useCatalog"

const props = withDefaults(
	defineProps<{
		/** The customer whose Shuffle org is read (run mode: the run's own customer); null: nothing is asked. */
		customer: string | null
		mode: "browse" | "run"
		/** Run mode: what picks the block's own run out of the list. */
		match?: RunMatch | null
		/** What the catalogue already says of a shared org: shown instead, nothing is asked. */
		sharedText?: string | null
		/** Opens the Start block's run inputs, where the customer is set; null: not offered. */
		openRunInputs?: (() => void) | null
	}>(),
	{ match: null, sharedText: null, openRunInputs: null }
)

const uid = `rb-sn-${useId()}`
const open = ref(false)
const loading = ref(false)
const failure = ref<NotificationsFailure | null>(null)
const view = ref<NotificationsView | null>(null)
/** SB-1D: the server said the org is shared (a 409): its text, for this customer only. */
const sharedFor = ref<{ code: string; text: string } | null>(null)
const now = ref(Date.now())
const retryAt = ref<number | null>(null)
/** The rate limit a wait is for: shown again where a request is held back until the wait ends. */
const rateFailure = ref<NotificationsFailure | null>(null)
const detailsOpen = ref<Set<string>>(new Set())
/** The row whose execution id was just copied (by row: in run mode every row may carry the same id). */
const copiedKey = ref<string | null>(null)
let gen = 0
let ctl: AbortController | null = null
let tick: ReturnType<typeof setInterval> | null = null

const shownShared = computed(() => {
	if (props.sharedText) return props.sharedText
	return sharedFor.value && sharedFor.value.code === props.customer ? sharedFor.value.text : null
})
const hasIds = computed(() => !!props.match && matchHasIds(props.match))
/** Run mode: the words for what the block's notifications are matched by (its run, else its workflow). */
const texts = computed(() => runTexts(runMatchBasis(props.match)))
const pick = computed(() => {
	const v = view.value
	if (!v) return { rows: [], reordered: false }
	if (props.mode !== "run") return { rows: v.rows, reordered: false }
	return props.match ? pickForRun(v.rows, props.match) : { rows: [], reordered: false }
})
const rows = computed(() => pick.value.rows.map(notificationRowView))
const orderText = computed(() => (pick.value.reordered ? ORDER_FAILED_FIRST_TEXT : ORDER_NEWEST_TEXT))
const hidden = computed(() => (view.value && props.mode === "browse" ? hiddenTexts(view.value) : []))
const more = computed(() => (view.value ? moreText(view.value) : null))
/** Browse: the organization's unread count (the server's); run: only the rows shown, never the organization's. */
const unreadCount = computed(() => (props.mode === "run" ? rows.value.filter(r => !r.read).length : (view.value?.unreadCount ?? 0)))
const unreadText = computed(() => `${unreadCount.value.toLocaleString()} unread`)
const rateLimited = computed(() => failure.value?.kind === "rate_limited")
const toggleHint = computed(() =>
	props.mode === "run" ? texts.value.hint : "What Shuffle recorded for this customer's organization (read only)"
)
const noCustomerText = `Pick a customer to read its Shuffle notifications: ${SHUFFLE_CUSTOMER_WHERE}`
const waitLeft = computed(() => (retryAt.value === null ? 0 : Math.max(0, Math.ceil((retryAt.value - now.value) / 1000))))

// --- the countdown a rate limit asks for (a button waits; nothing is retried by itself) -------------------------------

function stopTick() {
	if (tick) clearInterval(tick)
	tick = null
}
function startWait(seconds: number) {
	now.value = Date.now()
	retryAt.value = now.value + seconds * 1000
	stopTick()
	tick = setInterval(() => {
		now.value = Date.now()
		if (waitLeft.value <= 0) stopTick()
	}, 1000)
}
function clearWait() {
	stopTick()
	retryAt.value = null
	rateFailure.value = null
}

/** A 2xx answer that still says `success: false`: its message, as a retryable failure. */
function answerFailure(data: unknown): NotificationsFailure | null {
	if (!data || typeof data !== "object" || (data as { success?: unknown }).success !== false) return null
	const msg = (data as { message?: unknown }).message
	return { kind: "failed", message: typeof msg === "string" && msg.trim() ? msg : NOTIFICATIONS_FAILED_TEXT, retryable: true, retryAfterSeconds: null }
}

async function load(): Promise<void> {
	const code = props.customer
	if (!code || shownShared.value || (props.mode === "run" && !hasIds.value)) return
	// Shuffle is rate-limiting this org: nothing more is asked before the wait ends (Try again then)
	if (waitLeft.value > 0) {
		failure.value = rateFailure.value
		return
	}
	ctl?.abort()
	const c = new AbortController()
	ctl = c
	const g = ++gen
	loading.value = true
	failure.value = null
	try {
		const limit = props.mode === "run" ? MAX_NOTIFICATIONS_LIMIT : DEFAULT_NOTIFICATIONS_LIMIT
		const res = await Api.playbooks.shuffleNotifications(code, limit, { keepOnNavigation: true, timeout: REQUEST_TIMEOUT_MS, signal: c.signal })
		if (g !== gen || props.customer !== code) return
		const data: unknown = res?.data
		const failed = answerFailure(data)
		if (failed) {
			failure.value = failed
			return
		}
		view.value = notificationsView(data)
		detailsOpen.value = new Set()
		clearWait()
	} catch (err) {
		if (isCanceled(err) || g !== gen || props.customer !== code) return
		const f = notificationsFailure(err)
		if (f.kind === "shared") {
			sharedFor.value = { code, text: f.message }
			view.value = null
			return
		}
		if (f.kind === "rate_limited" && f.retryAfterSeconds !== null) {
			startWait(f.retryAfterSeconds)
			rateFailure.value = f
		}
		failure.value = f
	} finally {
		if (g === gen) loading.value = false
	}
}

function toggle() {
	open.value = !open.value
	if (open.value && !view.value && !loading.value && !failure.value) load()
}
function refresh() {
	if (loading.value || waitLeft.value > 0) return
	load()
}
function retry() {
	if (loading.value || waitLeft.value > 0) return
	load()
}
function toggleDetails(key: string) {
	const next = new Set(detailsOpen.value)
	if (next.has(key)) next.delete(key)
	else next.add(key)
	detailsOpen.value = next
}
async function copy(key: string, id: string) {
	if (!(await writeClipboard(id))) return
	copiedKey.value = key
	setTimeout(() => {
		if (copiedKey.value === key) copiedKey.value = null
	}, 1500)
}

/** One failure's text and its one action (Try again, or a countdown before it), as text nodes. */
const FailureBlock = defineComponent({
	name: "NotificationsFailureBlock",
	props: { failure: { type: Object as PropType<NotificationsFailure>, required: true } },
	setup(p) {
		return () => {
			const f = p.failure
			const calm = f.kind === "unconfirmed" || f.kind === "rate_limited" || f.kind === "unsupported" || f.kind === "no_shuffle"
			const children = [h("span", { class: "rb-sn-text", "data-test": "sn-failure-text" }, visibleText(f.message))]
			if (f.kind === "rate_limited") {
				const left = waitLeft.value
				// the seconds are aria-hidden, so the live region isn't read every tick: a screen reader hears the wait
				// start (the text above) and its end ("You can try again", added once)
				children.push(
					h(
						"button",
						{ type: "button", class: "rb-sn-btn", "aria-disabled": left > 0 ? "true" : undefined, "data-test": "sn-retry", onClick: retry },
						left > 0 ? ["Try again", h("span", { "aria-hidden": "true", "data-test": "sn-retry-wait" }, ` in ${left} s`)] : "Try again"
					)
				)
				if (left <= 0) children.push(h("span", { class: "rb-sn-sr", "data-test": "sn-wait-over" }, "You can try again"))
			} else if (f.retryable) {
				children.push(h("button", { type: "button", class: "rb-sn-btn", "data-test": "sn-retry", onClick: retry }, "Try again"))
			}
			return h(
				"div",
				{ class: ["rb-sn-failure", calm ? "calm" : "error"], role: calm ? "status" : "alert", "data-test": "sn-failure", "data-kind": f.kind },
				children
			)
		}
	}
})

// another customer: everything read for the last one goes
watch(
	() => props.customer,
	() => {
		ctl?.abort()
		ctl = null
		gen++
		view.value = null
		loading.value = false
		failure.value = null
		detailsOpen.value = new Set()
		clearWait()
		if (open.value) load()
	}
)

onBeforeUnmount(() => {
	ctl?.abort()
	gen++
	stopTick()
})
</script>

<style scoped lang="scss">
.rb-sn {
	display: flex;
	flex-direction: column;
	gap: 6px;
	margin-top: 6px;
	padding: 8px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 10px;
	background: var(--rb-surface);
	min-width: 0;
}
.rb-sn-toggle {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 8px;
	padding: 2px 0;
	border: none;
	background: transparent;
	color: var(--rb-fg);
	font-size: 13px;
	font-weight: 700;
	text-align: left;
	cursor: pointer;
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
		border-radius: 4px;
	}
}
.rb-sn-hint {
	font-size: 11.5px;
	font-weight: 500;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-sn-badge,
.rb-sn-count {
	display: inline-flex;
	align-items: center;
	padding: 0 7px;
	border-radius: 999px;
	background: color-mix(in srgb, var(--primary-color) 14%, transparent);
	color: var(--rb-ink-primary);
	font-size: 11px;
	font-weight: 600;
	font-variant-numeric: tabular-nums;
}
.rb-sn-body,
.rb-sn-section {
	display: flex;
	flex-direction: column;
	gap: 6px;
	min-width: 0;
}
.rb-sn-head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 6px;
}
.rb-sn-title {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	font-size: 12px;
	font-weight: 700;
	color: var(--rb-fg);
}
.rb-sn-text,
.rb-sn-note {
	margin: 0;
	min-width: 0;
	overflow-wrap: anywhere;
	white-space: pre-wrap;
	font-size: 12px;
	line-height: 1.45;
}
.rb-sn-note {
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-sn-notice-col {
	display: flex;
	flex-direction: column;
	align-items: flex-start;
	gap: 6px;
}
.rb-sn-notice {
	color: var(--rb-ink-warning);
}
.rb-sn-self-start {
	align-self: flex-start;
}
.rb-sn-list {
	display: flex;
	flex-direction: column;
	gap: 4px;
	margin: 0;
	padding: 0;
	list-style: none;
	max-height: 60vh; /* rb-cap: scrolls inside */
	overflow-y: auto;
	min-width: 0;
}
.rb-sn-row {
	display: flex;
	flex-direction: column;
	gap: 4px;
	padding: 6px 8px;
	border: 1px solid var(--rb-line);
	border-radius: 8px;
	min-width: 0;
}
.rb-sn-row-head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 8px;
	min-width: 0;
}
.rb-sn-name {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 12.5px;
	font-weight: 700;
	color: var(--rb-fg);
}
.rb-sn-meta,
.rb-sn-exec {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 2px 10px;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11.5px;
	color: var(--rb-fg-2);
	font-variant-numeric: tabular-nums;
}
.rb-sn-exec code {
	font-family: var(--font-family-mono);
	word-break: break-all;
}
.rb-sn-tag {
	display: inline-flex;
	align-items: center;
	padding: 0 6px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-sunken);
	color: var(--rb-fg-2);
	font-size: 11px;
	font-weight: 600;
	line-height: 1.45;
}
.rb-sn-link {
	display: inline-flex;
	align-items: center;
	align-self: flex-start;
	gap: 4px;
	font-size: 11.5px;
	font-weight: 600;
	color: var(--rb-ink-primary);
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-sn-details {
	display: flex;
	flex-direction: column;
	gap: 3px;
	min-width: 0;
}
.rb-sn-label {
	margin: 0;
	font-size: 11px;
	font-weight: 700;
	color: var(--rb-fg-2);
}
.rb-sn-pre {
	margin: 0;
	padding: 6px 8px;
	border-radius: 6px;
	background: var(--rb-sunken);
	color: var(--rb-fg);
	font-size: 11.5px;
	line-height: 1.45;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
	min-width: 0;
}
.rb-sn-copied {
	font-size: 11px;
	color: var(--rb-ink-success);
}
.rb-sn-failure {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	font-size: 12px;
	overflow-wrap: anywhere;
	&.error {
		color: var(--rb-ink-error);
	}
	&.calm {
		color: var(--rb-ink-warning);
	}
}
/* rendered by FailureBlock (a child component: its inner elements carry no scope id) */
.rb-sn-failure :deep(.rb-sn-text) {
	margin: 0;
	min-width: 0;
	overflow-wrap: anywhere;
	white-space: pre-wrap;
}
.rb-sn-failure :deep(.rb-sn-sr) {
	position: absolute;
	width: 1px;
	height: 1px;
	padding: 0;
	margin: -1px;
	border: 0;
	overflow: hidden; /* rb-clip: sr-only, hides no readable text (its one short sentence is announced, never shown) */
	clip: rect(0, 0, 0, 0);
}
.rb-sn-btn,
.rb-sn-icon-btn,
.rb-sn-failure :deep(.rb-sn-btn) {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	padding: 2px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-surface);
	color: var(--rb-fg);
	font-size: 12px;
	font-weight: 600;
	cursor: pointer;
	&:hover:not([aria-disabled="true"]) {
		border-color: var(--primary-color);
	}
	&[aria-disabled="true"] {
		cursor: default;
		opacity: 0.7;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-sn-icon-btn {
	padding: 1px 6px;
}
.rb-sn-loading {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-sn-spin {
	animation: rb-sn-spin 1.2s linear infinite;
}
@keyframes rb-sn-spin {
	to {
		transform: rotate(360deg);
	}
}
@media (prefers-reduced-motion: reduce) {
	.rb-sn-spin {
		animation: none;
	}
}
</style>
