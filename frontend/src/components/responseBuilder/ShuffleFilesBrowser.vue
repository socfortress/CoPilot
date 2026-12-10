<template>
	<section class="rb-sfb" :aria-labelledby="`${uid}-toggle`" data-test="sf-browser">
		<button
			:id="`${uid}-toggle`"
			type="button"
			class="rb-sfb-toggle"
			:aria-expanded="open ? 'true' : 'false'"
			:aria-controls="`${uid}-body`"
			data-test="sf-browser-toggle"
			@click="toggle"
		>
			<Icon :name="open ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="14" />
			Browse this customer's Shuffle files
			<span class="rb-sfb-hint">Pick a report or an export its Shuffle workflows saved (read only)</span>
		</button>

		<div v-if="open" :id="`${uid}-body`" class="rb-sfb-body">
			<!-- never asked without a customer (library templates, dry-run previews) -->
			<p v-if="!customer" class="rb-sfb-text rb-sfb-muted" data-test="sf-browser-no-customer">{{ noCustomerText }}</p>
			<!-- the catalogue already says this customer's Shuffle can't be used (a shared org, no Shuffle): nothing is asked -->
			<div v-else-if="catalogueReason" class="rb-sfb-notice" role="status" data-test="sf-browser-unavailable">
				<p class="rb-sfb-text">{{ visibleText(catalogueReason) }}</p>
				<button v-if="catalogueRetry" type="button" class="rb-sfb-btn" data-test="sf-browser-unavailable-retry" @click="catalog.reload('shuffle')">
					<Icon name="carbon:renew" :size="12" />
					Try again
				</button>
			</div>
			<!-- SB-1D: a shared org (or no Shuffle) for this customer: its files are never listed, said once, no retry -->
			<p v-else-if="blockedText" class="rb-sfb-notice rb-sfb-text" role="status" data-test="sf-browser-blocked" :data-kind="blockedFor?.kind">
				{{ visibleText(blockedText) }}
			</p>
			<div v-else class="rb-sfb-section" aria-live="polite" :aria-busy="loading ? 'true' : 'false'">
				<div class="rb-sfb-head">
					<div class="rb-sfb-filter" data-test="sf-browser-namespace">
						<!-- RB-33: the visible word names the select on its focusable element; the sentence describes it -->
						<span :id="`${uid}-ns-label`" class="rb-sfb-filter-label">Namespace</span>
						<span :id="`${uid}-ns-desc`" hidden>Show only the files of one Shuffle namespace</span>
						<n-select
							v-select-label="{ labelledby: `${uid}-ns-label`, describedby: `${uid}-ns-desc`, expanded: namespaceMenuOpen }"
							size="small"
							v-bind="WIDE_SELECT"
							clearable
							placeholder="Every namespace"
							:options="namespaceOptions"
							:value="namespace"
							:input-props="{ 'aria-label': 'Show only the files of one Shuffle namespace' }"
							@update:value="onNamespace"
							@update:show="namespaceMenuOpen = $event"
						/>
					</div>
					<div class="rb-sfb-filter" data-test="sf-browser-limit">
						<span :id="`${uid}-limit-label`" class="rb-sfb-filter-label">Show</span>
						<span :id="`${uid}-limit-desc`" hidden>How many files to show, newest first</span>
						<n-select
							v-select-label="{ labelledby: `${uid}-limit-label`, describedby: `${uid}-limit-desc`, expanded: limitMenuOpen }"
							size="small"
							v-bind="WIDE_SELECT"
							:options="limitOptions"
							:value="limit"
							:input-props="{ 'aria-label': 'How many files to show, newest first' }"
							@update:value="onLimit"
							@update:show="limitMenuOpen = $event"
						/>
					</div>
					<!-- hidden while a rate limit's failure shows: its Try again (with the countdown) is the one control -->
					<button
						v-if="!rateLimited"
						type="button"
						class="rb-sfb-btn"
						:aria-disabled="loading || waitLeft > 0 ? 'true' : undefined"
						data-test="sf-browser-refresh"
						@click="refresh"
					>
						<Icon name="carbon:renew" :size="12" />
						Refresh
					</button>
				</div>
				<span v-if="loading" class="rb-sfb-loading" data-test="sf-browser-loading">
					<Icon name="carbon:circle-dash" :size="12" class="rb-sfb-spin" />
					Loading files
				</span>
				<FailureBlock v-if="failure" :failure />
				<template v-if="view">
					<ol v-if="rows.length" class="rb-sfb-list" aria-label="This customer's Shuffle files, newest first" data-test="sf-browser-list">
						<li
							v-for="r in rows"
							:key="r.id"
							class="rb-sfb-row"
							:class="{ selected: r.id === selectedId, disabled: !r.usable }"
							:data-id="r.id"
							:data-usable="r.usable ? 'true' : 'false'"
							data-test="sf-browser-row"
						>
							<div class="rb-sfb-row-head">
								<span class="rb-sfb-name" data-test="sf-browser-filename"><bdi>{{ visibleText(r.filename || r.id) }}</bdi></span>
								<StatusChip :view="r.status" data-test="sf-browser-status" />
								<span v-if="r.id === selectedId" class="rb-sfb-tag selected" data-test="sf-browser-selected">
									<Icon name="carbon:checkmark-outline" :size="12" />
									Selected
								</span>
								<span v-if="r.truncated" class="rb-sfb-tag" data-test="sf-browser-shortened">{{ SHORTENED_TAG }}</span>
							</div>
							<div class="rb-sfb-meta">
								<span data-test="sf-browser-ns">Namespace <bdi>{{ visibleText(r.namespace) }}</bdi></span>
								<span v-if="r.size" :title="r.size.exact" data-test="sf-browser-size">{{ r.size.short }}</span>
								<span v-else data-test="sf-browser-size">Size not given</span>
								<span v-if="r.contentType" data-test="sf-browser-type"><bdi>{{ visibleText(r.contentType) }}</bdi></span>
								<span v-if="r.workflowText" data-test="sf-browser-workflow">Workflow <bdi>{{ visibleText(r.workflowText) }}</bdi></span>
							</div>
							<div class="rb-sfb-meta">
								<template v-if="r.created">
									<time :datetime="r.created.utc" :title="`UTC ${r.created.utc}`" data-test="sf-browser-created">Created {{ r.created.local }}</time>
									<span class="rb-sfb-utc" data-test="sf-browser-created-utc">UTC {{ r.created.utc }}</span>
								</template>
								<span v-else data-test="sf-browser-created">Created time not given</span>
								<template v-if="r.updated">
									<time :datetime="r.updated.utc" :title="`UTC ${r.updated.utc}`" data-test="sf-browser-updated">Updated {{ r.updated.local }}</time>
									<span class="rb-sfb-utc" data-test="sf-browser-updated-utc">UTC {{ r.updated.utc }}</span>
								</template>
							</div>
							<div class="rb-sfb-id">
								Id <code><Breakable :text="r.id" mono /></code>
							</div>
							<div v-if="r.sha256" class="rb-sfb-id" data-test="sf-browser-sha256">
								Shuffle's SHA-256 <code><Breakable :text="r.sha256" mono /></code>
								<button
									type="button"
									class="rb-sfb-icon-btn"
									title="Copy Shuffle's SHA-256"
									aria-label="Copy Shuffle's SHA-256"
									data-test="sf-browser-copy"
									@click="copy(r.id, r.sha256)"
								>
									<Icon name="carbon:copy" :size="12" />
								</button>
								<span v-if="copiedId === r.id" class="rb-sfb-copied" data-test="sf-browser-copied">copied</span>
							</div>
							<p v-if="r.problem" class="rb-sfb-problem" data-test="sf-browser-problem">{{ r.problem }}</p>
							<button
								type="button"
								class="rb-sfb-btn rb-sfb-use"
								:aria-disabled="r.usable ? undefined : 'true'"
								:aria-pressed="r.id === selectedId ? 'true' : 'false'"
								data-test="sf-browser-use"
								@click="use(r.id, r.usable)"
							>
								<Icon name="carbon:arrow-right" :size="12" />
								Use this file
							</button>
						</li>
					</ol>
					<div v-else-if="!loading" class="rb-sfb-empty" data-test="sf-browser-empty">
						<p class="rb-sfb-text rb-sfb-muted">{{ viewNamespace !== null ? NO_FILES_IN_NAMESPACE_TEXT : NO_FILES_TEXT }}</p>
						<button v-if="viewNamespace !== null" type="button" class="rb-sfb-btn" data-test="sf-browser-empty-every" @click="everyNamespace">
							Show every namespace
						</button>
					</div>
					<p v-for="(t, j) in footer" :key="`f${j}`" class="rb-sfb-note" data-test="sf-browser-footer">{{ visibleText(t) }}</p>
					<div v-if="more" class="rb-sfb-more-row">
						<span class="rb-sfb-note" data-test="sf-browser-more-text">{{ more }}</span>
						<button
							v-if="canLoadMore"
							type="button"
							class="rb-sfb-btn"
							:aria-disabled="loading || waitLeft > 0 ? 'true' : undefined"
							data-test="sf-browser-more"
							@click="loadMore"
						>
							Load more
						</button>
					</div>
					<p v-if="onlyNewest" class="rb-sfb-note" data-test="sf-browser-only-newest">{{ ONLY_NEWEST_TEXT }}</p>
				</template>
			</div>
		</div>
	</section>
</template>

<script setup lang="ts">
import type { PropType } from "vue"
import type { FilesView } from "./shuffleFiles"
import type { FilesFailure } from "./shuffleFilesBrowse"
// SB-26D: a read-only browse of this customer's Shuffle files, under "Read a Shuffle file"'s file id: newest first,
// each with its namespace, size, content type, times (local and UTC), the workflow that made it, its status and
// Shuffle's SHA-256. A readable file picked is typed into the block (the file is chosen while building the playbook).
// Asked only once opened, and never without a customer; nothing is written, no file's content is read and Shuffle is
// never called from here (the server's GET route only). Every string is Shuffle's: a text node through visibleText,
// inside <bdi>, never markup, never cut here (the server's `truncated` says when it cut a text).
import type { CatalogHandle } from "./useCatalog"
import { NSelect } from "naive-ui"
import { computed, defineComponent, h, onBeforeUnmount, ref, useId, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import Breakable from "./Breakable.vue"
import { SHUFFLE_CUSTOMER_WHERE, shuffleShared } from "./catalog"
import { writeClipboard } from "./clipboard"
import { vSelectLabel } from "./selectLabel"
import { WIDE_SELECT } from "./selectMenu"
import { isOrgUnconfirmed } from "./shuffle"
import { isCanceled } from "./shuffleDatastoreBrowse"
import {
	DEFAULT_FILES_LIMIT,
	fileRowView,
	FILES_LIMIT_CHOICES,
	filesFooter,
	filesMoreText,
	filesView,
	MAX_FILES_LIMIT,
	nextFilesLimit,
	NO_FILES_IN_NAMESPACE_TEXT,
	NO_FILES_TEXT,
	ONLY_NEWEST_TEXT,
	SHORTENED_TAG,
	SHUFFLE_FILE_TYPE
} from "./shuffleFiles"
import { blocksBrowser, FILES_FAILED_TEXT, filesFailure } from "./shuffleFilesBrowse"
import StatusChip from "./StatusChip.vue"
import { visibleText } from "./untrustedText"
import { REQUEST_TIMEOUT_MS } from "./useCatalog"

const props = withDefaults(
	defineProps<{
		catalog: CatalogHandle
		/** The block's typed file id (marked "Selected" in the list); null or empty: none. */
		selected?: string | null
	}>(),
	{ selected: null }
)
const emit = defineEmits<{ (e: "use", id: string): void }>()

const uid = `rb-sfb-${useId()}`
/** RB-33: whether each filter select's menu is open (aria-expanded on its focusable element). */
const namespaceMenuOpen = ref(false)
const limitMenuOpen = ref(false)
const open = ref(false)
const loading = ref(false)
const failure = ref<FilesFailure | null>(null)
const view = ref<FilesView | null>(null)
/** The namespace the rows shown were listed for (null: every namespace). */
const viewNamespace = ref<string | null>(null)
/** The namespaces the last listing named, kept so the filter still offers them when a listing fails. */
const knownNamespaces = ref<string[]>([])
/** The namespace asked for (null: every namespace), sent exactly as the listing named it. */
const namespace = ref<string | null>(null)
const limit = ref(DEFAULT_FILES_LIMIT)
/** SB-1D: the server said the org is shared, or that the customer has no Shuffle: its text, for this customer only. */
const blockedFor = ref<{ code: string; kind: string; text: string } | null>(null)
const now = ref(Date.now())
const retryAt = ref<number | null>(null)
/** The rate limit a wait is for: shown again where a request is held back until the wait ends. */
const rateFailure = ref<FilesFailure | null>(null)
const copiedId = ref<string | null>(null)
let gen = 0
let ctl: AbortController | null = null
let tick: ReturnType<typeof setInterval> | null = null
let copyTimer: ReturnType<typeof setTimeout> | null = null

const customer = computed(() => props.catalog.shuffleCustomer.value)
/** Why the catalogue already says the block can't be used for this customer (nothing is asked then). */
const catalogueReason = computed<string | null>(() => {
	const entry = props.catalog.model.value.byKey.get(`node:${SHUFFLE_FILE_TYPE}`)
	return entry && entry.available === false ? entry.unavailableReason || "Shuffle can't be used for this customer" : null
})
/** SB-14D: Shuffle couldn't confirm the org's family: asking again may help. */
const catalogueRetry = computed(() => isOrgUnconfirmed(catalogueReason.value))
const blockedText = computed(() => (blockedFor.value && blockedFor.value.code === customer.value ? blockedFor.value.text : null))
const selectedId = computed(() => (typeof props.selected === "string" ? props.selected.trim() : ""))
const rows = computed(() => (view.value ? view.value.rows.map(fileRowView) : []))
const footer = computed(() => (view.value ? filesFooter(view.value) : []))
const more = computed(() => (view.value ? filesMoreText(view.value) : null))
const canLoadMore = computed(() => !!view.value && view.value.more && limit.value < MAX_FILES_LIMIT)
/** More files than the largest page holds: say how to reach an older one. */
const onlyNewest = computed(() => !!more.value && limit.value >= MAX_FILES_LIMIT)
const namespaceOptions = computed(() => {
	const names = [...knownNamespaces.value]
	if (namespace.value !== null && !names.includes(namespace.value)) names.unshift(namespace.value)
	return names.map(ns => ({ label: visibleText(ns), value: ns }))
})
const limitOptions = computed(() => {
	const values = FILES_LIMIT_CHOICES.includes(limit.value) ? FILES_LIMIT_CHOICES : [...FILES_LIMIT_CHOICES, limit.value].sort((a, b) => a - b)
	return values.map(n => ({ label: `${n} newest`, value: n }))
})
const rateLimited = computed(() => failure.value?.kind === "rate_limited")
const noCustomerText = `Pick a customer to browse its Shuffle files: ${SHUFFLE_CUSTOMER_WHERE}`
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

/** A listing that failed (or was held back) after the namespace changed: the rows of the other namespace are dropped, so
 *  no file is picked under a filter it wasn't listed for. */
function dropStaleRows() {
	if (view.value && viewNamespace.value !== namespace.value) view.value = null
}

/** A 2xx answer that still says `success: false`: its message, as a retryable failure. */
function answerFailure(data: unknown): FilesFailure | null {
	if (!data || typeof data !== "object" || (data as { success?: unknown }).success !== false) return null
	const msg = (data as { message?: unknown }).message
	return { kind: "failed", message: typeof msg === "string" && msg.trim() ? msg : FILES_FAILED_TEXT, retryable: true, retryAfterSeconds: null }
}

async function load(): Promise<void> {
	const code = customer.value
	if (!code || catalogueReason.value || blockedText.value) return
	// Shuffle is rate-limiting this org: nothing more is asked before the wait ends (Try again then)
	if (waitLeft.value > 0) {
		failure.value = rateFailure.value
		dropStaleRows()
		return
	}
	ctl?.abort()
	const c = new AbortController()
	ctl = c
	const g = ++gen
	loading.value = true
	failure.value = null
	try {
		const res = await Api.playbooks.listShuffleFiles(
			code,
			{ namespace: namespace.value, limit: limit.value },
			{ keepOnNavigation: true, timeout: REQUEST_TIMEOUT_MS, signal: c.signal }
		)
		if (g !== gen || customer.value !== code) return
		const data: unknown = res?.data
		const failed = answerFailure(data)
		if (failed) {
			failure.value = failed
			dropStaleRows()
			return
		}
		view.value = filesView(data)
		viewNamespace.value = namespace.value
		knownNamespaces.value = [...view.value.namespaces]
		clearWait()
	} catch (err) {
		if (isCanceled(err) || g !== gen || customer.value !== code) return
		const f = filesFailure(err)
		if (blocksBrowser(f)) {
			blockedFor.value = { code, kind: f.kind, text: f.message }
			view.value = null
			// every surface follows a shared org: the catalogue is read again unless its status already says so
			if (f.kind === "shared" && !shuffleShared(props.catalog.sources.value.shuffle)) props.catalog.reload("shuffle")
			return
		}
		if (f.kind === "rate_limited" && f.retryAfterSeconds !== null) {
			startWait(f.retryAfterSeconds)
			rateFailure.value = f
		}
		failure.value = f
		dropStaleRows()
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
function onNamespace(v: unknown) {
	namespace.value = typeof v === "string" && v !== "" ? v : null
	if (waitLeft.value > 0) {
		failure.value = rateFailure.value
		dropStaleRows()
		return
	}
	load()
}
function onLimit(v: unknown) {
	if (typeof v !== "number" || !Number.isInteger(v)) return
	limit.value = Math.max(1, Math.min(MAX_FILES_LIMIT, v))
	if (waitLeft.value > 0) {
		failure.value = rateFailure.value
		return
	}
	load()
}
function loadMore() {
	if (loading.value || waitLeft.value > 0 || !canLoadMore.value) return
	limit.value = nextFilesLimit(limit.value)
	load()
}
/** A namespace the server refused: every namespace is listed instead. */
function everyNamespace() {
	namespace.value = null
	load()
}
function use(id: string, usable: boolean) {
	if (!usable) return
	emit("use", id)
}
async function copy(id: string, value: string) {
	if (!(await writeClipboard(value))) return
	copiedId.value = id
	if (copyTimer) clearTimeout(copyTimer)
	copyTimer = setTimeout(() => {
		if (copiedId.value === id) copiedId.value = null
	}, 1500)
}

/** One failure's text and its one action (Try again, a countdown before it, or every namespace), as text nodes. */
const FailureBlock = defineComponent({
	name: "FilesFailureBlock",
	props: { failure: { type: Object as PropType<FilesFailure>, required: true } },
	setup(p) {
		return () => {
			const f = p.failure
			const calm = f.kind === "unconfirmed" || f.kind === "rate_limited" || f.kind === "unsupported" || f.kind === "namespace"
			const children = [h("span", { class: "rb-sfb-text", "data-test": "sf-browser-failure-text" }, visibleText(f.message))]
			if (f.kind === "rate_limited") {
				const left = waitLeft.value
				// the seconds are aria-hidden, so the live region isn't read every tick: a screen reader hears the wait
				// start (the text above) and its end ("You can try again", added once)
				children.push(
					h(
						"button",
						{ type: "button", class: "rb-sfb-btn", "aria-disabled": left > 0 ? "true" : undefined, "data-test": "sf-browser-retry", onClick: retry },
						left > 0 ? ["Try again", h("span", { "aria-hidden": "true", "data-test": "sf-browser-retry-wait" }, ` in ${left} s`)] : "Try again"
					)
				)
				if (left <= 0) children.push(h("span", { class: "rb-sfb-sr", "data-test": "sf-browser-wait-over" }, "You can try again"))
			} else if (f.kind === "namespace") {
				children.push(h("button", { type: "button", class: "rb-sfb-btn", "data-test": "sf-browser-every-namespace", onClick: everyNamespace }, "Show every namespace"))
			} else if (f.retryable) {
				children.push(h("button", { type: "button", class: "rb-sfb-btn", "data-test": "sf-browser-retry", onClick: retry }, "Try again"))
			}
			return h(
				"div",
				{ class: ["rb-sfb-failure", calm ? "calm" : "error"], role: calm ? "status" : "alert", "data-test": "sf-browser-failure", "data-kind": f.kind },
				children
			)
		}
	}
})

// another customer: everything read for the last one goes
watch(customer, () => {
	ctl?.abort()
	ctl = null
	gen++
	view.value = null
	viewNamespace.value = null
	knownNamespaces.value = []
	loading.value = false
	failure.value = null
	namespace.value = null
	limit.value = DEFAULT_FILES_LIMIT
	clearWait()
	if (open.value) load()
})

onBeforeUnmount(() => {
	ctl?.abort()
	gen++
	stopTick()
	if (copyTimer) clearTimeout(copyTimer)
})
</script>

<style scoped lang="scss">
.rb-sfb {
	display: flex;
	flex-direction: column;
	gap: 6px;
	margin: -6px 0 12px;
	padding: 8px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 10px;
	background: var(--rb-surface);
	min-width: 0;
}
.rb-sfb-toggle {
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
.rb-sfb-hint {
	font-size: 11.5px;
	font-weight: 500;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-sfb-body,
.rb-sfb-section {
	display: flex;
	flex-direction: column;
	gap: 6px;
	min-width: 0;
}
.rb-sfb-head {
	display: flex;
	flex-wrap: wrap;
	align-items: flex-end;
	gap: 6px 10px;
}
.rb-sfb-filter {
	display: flex;
	flex-direction: column;
	gap: 2px;
	min-width: 160px;
	flex: 1 1 160px;
}
.rb-sfb-filter-label {
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-fg-2);
}
.rb-sfb-text,
.rb-sfb-note,
.rb-sfb-problem {
	margin: 0;
	min-width: 0;
	overflow-wrap: anywhere;
	white-space: pre-wrap;
	font-size: 12px;
	line-height: 1.45;
}
.rb-sfb-note,
.rb-sfb-muted {
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-sfb-problem {
	font-size: 11.5px;
	color: var(--rb-ink-warning);
}
.rb-sfb-notice {
	display: flex;
	flex-direction: column;
	align-items: flex-start;
	gap: 6px;
	color: var(--rb-ink-warning);
}
.rb-sfb-list {
	display: flex;
	flex-direction: column;
	gap: 4px;
	margin: 0;
	padding: 0;
	list-style: none;
	max-height: 50vh; /* rb-cap: scrolls inside */
	overflow-y: auto;
	min-width: 0;
}
.rb-sfb-row {
	display: flex;
	flex-direction: column;
	gap: 3px;
	padding: 6px 8px;
	border: 1px solid var(--rb-line);
	border-radius: 8px;
	min-width: 0;
	&.selected {
		border-color: var(--primary-color);
		background: color-mix(in srgb, var(--primary-color) var(--rb-tint), transparent);
	}
	&.disabled {
		background: var(--rb-sunken);
	}
}
.rb-sfb-row-head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 2px 8px;
	min-width: 0;
}
.rb-sfb-name {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 12.5px;
	font-weight: 700;
	color: var(--rb-fg);
}
.rb-sfb-meta,
.rb-sfb-id {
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
.rb-sfb-id code {
	font-family: var(--font-family-mono);
	word-break: break-all;
}
.rb-sfb-utc {
	font-size: 11px;
}
.rb-sfb-tag {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	padding: 0 6px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-sunken);
	color: var(--rb-fg-2);
	font-size: 11px;
	font-weight: 600;
	line-height: 1.45;
	&.selected {
		color: var(--rb-ink-primary);
	}
}
.rb-sfb-copied {
	font-size: 11px;
	color: var(--rb-ink-success);
}
.rb-sfb-empty {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px 10px;
}
.rb-sfb-more-row {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px 10px;
}
.rb-sfb-failure {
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
.rb-sfb-failure :deep(.rb-sfb-text) {
	margin: 0;
	min-width: 0;
	overflow-wrap: anywhere;
	white-space: pre-wrap;
}
.rb-sfb-failure :deep(.rb-sfb-sr) {
	position: absolute;
	width: 1px;
	height: 1px;
	padding: 0;
	margin: -1px;
	border: 0;
	overflow: hidden; /* rb-clip: sr-only, hides no readable text (its one short sentence is announced, never shown) */
	clip: rect(0, 0, 0, 0);
}
.rb-sfb-btn,
.rb-sfb-icon-btn,
.rb-sfb-failure :deep(.rb-sfb-btn) {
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
.rb-sfb-icon-btn {
	padding: 1px 6px;
}
.rb-sfb-use {
	align-self: flex-start;
	&[aria-pressed="true"] {
		border-color: var(--primary-color);
		color: var(--rb-ink-primary);
	}
}
.rb-sfb-loading {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-sfb-spin {
	animation: rb-sfb-spin 1.2s linear infinite;
}
@keyframes rb-sfb-spin {
	to {
		transform: rotate(360deg);
	}
}
@media (prefers-reduced-motion: reduce) {
	.rb-sfb-spin {
		animation: none;
	}
}
</style>
