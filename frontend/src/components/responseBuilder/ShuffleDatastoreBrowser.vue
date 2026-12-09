<template>
	<section class="rb-dsb" :aria-labelledby="`${uid}-toggle`" data-test="ds-browser" :data-purpose="purpose">
		<button
			:id="`${uid}-toggle`"
			type="button"
			class="rb-dsb-toggle"
			:aria-expanded="open ? 'true' : 'false'"
			:aria-controls="`${uid}-body`"
			data-test="ds-browser-toggle"
			@click="toggle"
		>
			<Icon :name="open ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="14" />
			{{ blockMode ? "Browse this customer's datastore" : "Shuffle datastore (browse keys)" }}
			<span class="rb-dsb-hint">{{ toggleHint }}</span>
		</button>

		<div v-if="open" :id="`${uid}-body`" class="rb-dsb-body">
			<!-- never asked without a customer (library templates, dry-run previews) -->
			<div v-if="!customer" class="rb-dsb-empty rb-dsb-no-customer">
				<p class="rb-dsb-text" data-test="ds-browser-no-customer">{{ noCustomerText }}</p>
				<button v-if="openRunInputs" type="button" class="rb-dsb-btn" data-test="ds-browser-open-run-inputs" @click="openRunInputs()">
					<Icon name="carbon:play-filled-alt" :size="12" />
					Open Start · run inputs
				</button>
			</div>
			<!-- the catalogue already says this customer's Shuffle can't be used (a shared org, no Shuffle): nothing is asked -->
			<div v-else-if="catalogueReason" class="rb-dsb-notice" role="status" data-test="ds-browser-unavailable">
				<p class="rb-dsb-text">{{ visibleText(catalogueReason) }}</p>
				<button v-if="catalogueRetry" type="button" class="rb-dsb-btn" data-test="ds-browser-unavailable-retry" @click="catalog.reload('shuffle')">
					<Icon name="carbon:renew" :size="12" />
					Try again
				</button>
			</div>
			<!-- SB-1D: the org is shared with another customer: its datastore is never listed, said once, no retry -->
			<p v-else-if="sharedText" class="rb-dsb-notice rb-dsb-text" role="status" data-test="ds-browser-shared">{{ visibleText(sharedText) }}</p>
			<template v-else>
				<!-- the categories -->
				<div class="rb-dsb-section" aria-live="polite" :aria-busy="catsLoading ? 'true' : 'false'" data-test="ds-browser-categories">
					<div class="rb-dsb-head">
						<span class="rb-dsb-title">Categories</span>
						<button
							type="button"
							class="rb-dsb-btn"
							:aria-disabled="catsLoading || waitLeft > 0 ? 'true' : undefined"
							data-test="ds-browser-refresh"
							@click="refreshCategories"
						>
							<Icon name="carbon:renew" :size="12" />
							Refresh
							<!-- the seconds stay out of the live region: a screen reader isn't read every tick -->
							<span v-if="waitLeft > 0" aria-hidden="true" data-test="ds-browser-refresh-wait">in {{ waitLeft }} s</span>
						</button>
					</div>
					<span v-if="catsLoading" class="rb-dsb-loading" data-test="ds-browser-categories-loading">
						<Icon name="carbon:circle-dash" :size="12" class="rb-dsb-spin" />
						Loading categories
					</span>
					<BrowseFailureBlock v-if="catsFailure" :failure="catsFailure" scope="categories" />
					<template v-if="cats">
						<div
							v-if="catOptions.length"
							class="rb-dsb-list"
							role="listbox"
							:aria-label="categoryListLabel"
							data-test="ds-browser-category-list"
							@keydown="e => onListKey(e, 'cat')"
						>
							<div
								v-for="(c, i) in catOptions"
								:key="c.value"
								class="rb-dsb-option rb-dsb-cat"
								:class="{ selected: c.value === activeCategory }"
								role="option"
								:aria-selected="c.value === activeCategory ? 'true' : 'false'"
								:tabindex="i === catFocus ? 0 : -1"
								:data-index="i"
								:data-category="c.value"
								data-test="ds-browser-category"
								@click="pickCategory(c.value, i)"
							>
								<span class="rb-dsb-name"><bdi>{{ visibleText(c.label) }}</bdi></span>
								<span v-if="c.seenText" class="rb-dsb-seen" data-test="ds-browser-seen">{{ c.seenText }}</span>
								<span v-if="c.valuesHidden" class="rb-dsb-tag" data-test="ds-browser-values-hidden">Values hidden</span>
							</div>
						</div>
						<p v-else class="rb-dsb-empty rb-dsb-text" data-test="ds-browser-no-categories">{{ noCategoriesText }}</p>
						<p v-if="countsNote" class="rb-dsb-note" data-test="ds-browser-counts-note">{{ visibleText(countsNote) }}</p>
						<p v-if="cats.hiddenCategories > 0" class="rb-dsb-note" data-test="ds-browser-hidden-categories">{{ hiddenCategoriesText }}</p>
						<p v-if="cats.truncated" class="rb-dsb-note" data-test="ds-browser-truncated">Not every category is listed: CoPilot lists at most 200</p>
					</template>
				</div>

				<!-- the keys of the category picked (block config: the block's own typed category) -->
				<div
					v-if="activeCategory"
					class="rb-dsb-section"
					aria-live="polite"
					:aria-busy="keysLoading ? 'true' : 'false'"
					data-test="ds-browser-keys"
				>
					<p class="rb-dsb-title" data-test="ds-browser-keys-heading">
						<template v-if="purpose === 'write'">{{ WRITE_KEYS_HEADING }}</template>
						<template v-else>Keys of <bdi>{{ visibleText(activeCategoryLabel) }}</bdi>, newest first</template>
					</p>
					<p v-if="listMode" class="rb-dsb-note" data-test="ds-browser-list-mode">This read lists the whole category: the keys are shown for reference</p>
					<div
						v-if="keyRows.length"
						class="rb-dsb-list"
						:role="keyPickable ? 'listbox' : 'list'"
						:aria-label="keyListLabel"
						data-test="ds-browser-key-list"
						@keydown="onKeyListKey"
					>
						<div
							v-for="(r, i) in keyRows"
							:key="r.id"
							class="rb-dsb-option rb-dsb-key"
							:class="{ disabled: !r.view.usable, pickable: keyPickable }"
							:role="keyPickable ? 'option' : 'listitem'"
							:aria-selected="keyPickable ? 'false' : undefined"
							:aria-disabled="keyPickable && !r.view.usable ? 'true' : undefined"
							:tabindex="keyPickable ? (i === keyFocus ? 0 : -1) : undefined"
							:data-index="i"
							data-test="ds-browser-key"
							:data-usable="r.view.usable ? 'true' : 'false'"
							@click="pickKey(r.view, i)"
						>
							<div class="rb-dsb-key-head">
								<span class="rb-dsb-name rb-dsb-mono"><bdi>{{ visibleText(r.view.key) }}</bdi></span>
								<span v-if="r.view.keyTruncated" class="rb-dsb-tag" data-test="ds-browser-key-truncated">{{ KEY_CUT_TAG }}</span>
							</div>
							<div class="rb-dsb-meta">
								<template v-if="r.view.edited">
									<time :datetime="r.view.edited.utc" :title="`UTC ${r.view.edited.utc}`" data-test="ds-browser-edited">
										Edited {{ agoText(r.view.edited.ms, now) }} · {{ r.view.edited.local }}
									</time>
									<span class="rb-dsb-utc" data-test="ds-browser-edited-utc">UTC {{ r.view.edited.utc }}</span>
								</template>
								<span v-else data-test="ds-browser-edited">{{ NO_EDITED_TEXT }}</span>
								<span data-test="ds-browser-size">{{ r.view.sizeText }}</span>
								<span data-test="ds-browser-kind">{{ r.view.kindText }}</span>
							</div>
							<DatastoreHiddenValue v-if="r.view.hidden" :reason="r.view.hidden.reason" :size-text="r.view.hidden.sizeText" />
							<pre v-else-if="r.view.preview" class="rb-dsb-preview" data-test="ds-browser-preview"><bdi>{{ visibleText(r.view.preview) }}</bdi></pre>
							<p v-if="r.view.previewTruncated" class="rb-dsb-note" data-test="ds-browser-preview-cut">{{ PREVIEW_CUT_TEXT }}</p>
							<p v-if="keyPickable && !r.view.usable && r.view.problem" class="rb-dsb-problem" data-test="ds-browser-key-problem">
								{{ visibleText(r.view.problem) }}
							</p>
							<span v-if="keyPickable && r.view.usable" class="rb-dsb-use" aria-hidden="true" data-test="ds-browser-use-hint">
								<Icon name="carbon:arrow-right" :size="12" />
								{{ blockMode ? "Use this key" : "Use in a read block" }}
							</span>
						</div>
					</div>
					<p v-else-if="!keysLoading && !keysFailure && keysRead" class="rb-dsb-empty rb-dsb-text" data-test="ds-browser-no-keys">
						No key of this category was listed
					</p>
					<span v-if="keysLoading" class="rb-dsb-loading" data-test="ds-browser-keys-loading">
						<Icon name="carbon:circle-dash" :size="12" class="rb-dsb-spin" />
						Loading keys
					</span>
					<p v-for="(n, j) in keyNotes" :key="j" class="rb-dsb-note" data-test="ds-browser-page-note">{{ visibleText(n) }}</p>
					<BrowseFailureBlock v-if="keysFailure" :failure="keysFailure" scope="keys" />
					<button
						v-if="more && nextCursor && !keysLoading && !keysFailure"
						type="button"
						class="rb-dsb-btn rb-dsb-more"
						data-test="ds-browser-more"
						@click="loadKeys(false)"
					>
						Load more
					</button>
				</div>
			</template>
		</div>
	</section>
</template>

<script setup lang="ts">
import type { PropType } from "vue"
import type { BrowseFailure, BrowseKey, BrowsePurpose, CategoriesView, KeyRowView } from "./shuffleDatastoreBrowse"
// SB-17D: a read-only browse of this customer's Shuffle datastore: its categories (with how many of the newest keys
// each holds), then a category's keys page by page (newest first), each with when it was edited, its size, its kind and
// a short preview. On the Apps page (`browse`) a key is picked to use it in a datastore read block; in a datastore
// block's config (`read`, `write`, `delete`) a category or key picked fills the block's typed value. Asked only once
// opened, and never without a customer; nothing is written and Shuffle is never called from here (the server's GET
// routes only). Every string is Shuffle's: a text node through visibleText, inside <bdi>, never markup.
import type { CatalogHandle } from "./useCatalog"
import { computed, defineComponent, h, nextTick, onBeforeUnmount, ref, useId, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { SHUFFLE_CUSTOMER_WHERE, shuffleShared } from "./catalog"
import DatastoreHiddenValue from "./DatastoreHiddenValue.vue"
import { isOrgUnconfirmed, SHUFFLE_DATASTORE_TYPE } from "./shuffle"
import { categoryProblem } from "./shuffleDatastore"
import {
	agoText,
	browseCategoriesCache,
	browseCategoryOf,
	browseFailure,
	categoriesView,
	categoryLabel,
	categoryOptions,
	countsNoteText,
	isCanceled,
	KEY_CUT_TAG,
	keyRowView,
	keysPage,
	NO_EDITED_TEXT,
	pageNotes,
	PREVIEW_CUT_TEXT,
	tooLargeText,
	WRITE_KEYS_HEADING
} from "./shuffleDatastoreBrowse"
import { visibleText } from "./untrustedText"
import { REQUEST_TIMEOUT_MS } from "./useCatalog"

const props = withDefaults(
	defineProps<{
		catalog: CatalogHandle
		purpose: BrowsePurpose
		/** A datastore block's typed category (blank: copilot); undefined on the Apps page, which picks its own. */
		category?: string | null
		/** Whether a key can be picked (false: a bound key, or a read listing its category: shown for reference). */
		keyPickable?: boolean
		/** A read listing its whole category. */
		listMode?: boolean
		/** Opens the Start block's run inputs, where the customer is set; null: not offered. */
		openRunInputs?: (() => void) | null
	}>(),
	{ category: undefined, keyPickable: true, listMode: false, openRunInputs: null }
)
const emit = defineEmits<{
	(e: "use", key: string, category: string): void
	(e: "pick-category", name: string): void
}>()

/** How long a typed category waits before its keys are listed. */
const CATEGORY_DEBOUNCE_MS = 400
const uid = `rb-dsb-${useId()}`

const open = ref(false)
const cats = ref<CategoriesView | null>(null)
const catsLoading = ref(false)
const catsFailure = ref<BrowseFailure | null>(null)
/** The Apps page's picked category (block config: the block's own, below). */
const localCategory = ref<string | null>(null)
/** Block config: the block's typed category once it settled and passes the local check; null otherwise. */
const blockCategory = ref<string | null>(null)
interface KeyRow {
	id: string
	row: BrowseKey
}
const rows = ref<KeyRow[]>([])
const keysLoading = ref(false)
const keysFailure = ref<BrowseFailure | null>(null)
const keysRead = ref(false)
const nextCursor = ref<string | null>(null)
const more = ref(false)
/** The category the rows shown were listed for (the server's name for it). */
const rowsCategory = ref("")
const notes = ref({ skipped: 0, depthNote: null as string | null, categoryNote: null as string | null, endNote: null as string | null, pageNote: null as string | null, orderNote: null as string | null })
/** SB-1D: the server said the org is shared (a 409): its text, for this customer only. */
const sharedFor = ref<{ code: string; text: string } | null>(null)
const now = ref(Date.now())
const retryAt = ref<number | null>(null)
/** The rate limit a wait is for: shown again where a request is held back until the wait ends. */
const rateFailure = ref<BrowseFailure | null>(null)
const catFocus = ref(0)
const keyFocus = ref(0)
let pageNo = 0
let catGen = 0
let keyGen = 0
let catCtl: AbortController | null = null
let keyCtl: AbortController | null = null
let tick: ReturnType<typeof setInterval> | null = null
let debounce: ReturnType<typeof setTimeout> | null = null

const blockMode = computed(() => props.purpose !== "browse")
const customer = computed(() => props.catalog.shuffleCustomer.value)
const sharedText = computed(() => (sharedFor.value && sharedFor.value.code === customer.value ? sharedFor.value.text : null))
/** Why the catalogue already says the datastore blocks can't be used for this customer (nothing is asked then). */
const catalogueReason = computed<string | null>(() => {
	const entry = props.catalog.model.value.byKey.get(`node:${SHUFFLE_DATASTORE_TYPE.read}`)
	return entry && entry.available === false ? entry.unavailableReason || "Shuffle can't be used for this customer" : null
})
/** SB-14D: Shuffle couldn't confirm the org's family: asking again may help. */
const catalogueRetry = computed(() => isOrgUnconfirmed(catalogueReason.value))
const activeCategory = computed(() => (blockMode.value ? blockCategory.value : localCategory.value))
const catOptions = computed(() => (cats.value ? categoryOptions(cats.value.categories, props.purpose, cats.value.countsAvailable) : []))
/** The active category as the list names it (Shuffle's uncategorised `default`: "default (no category)"). */
const activeCategoryLabel = computed(() => categoryLabel(activeCategory.value ?? "", cats.value?.categories))
const keyRows = computed<{ id: string; view: KeyRowView }[]>(() =>
	rows.value.map(r => ({ id: r.id, view: keyRowView(r.row, props.purpose, rowsCategory.value || activeCategory.value || "") }))
)
const keyNotes = computed(() => pageNotes(notes.value))
/** RB-25: the counts note from what the read says it counted (every key, or the newest N), not a fixed sentence. */
const countsNote = computed(() => (cats.value ? countsNoteText(cats.value) : null))
const toggleHint = computed(() =>
	blockMode.value
		? "Pick a category or key the customer's Shuffle workflows already keep (read only)"
		: "Browse the keys this customer's Shuffle workflows keep (read only)"
)
const noCustomerText = `Pick a customer to browse its Shuffle datastore: ${SHUFFLE_CUSTOMER_WHERE}`
const noCategoriesText = computed(() =>
	props.purpose === "write"
		? "No category a datastore write may use was listed"
		: props.purpose === "delete"
			? "No category a datastore delete may use was listed"
			: "No category was listed"
)
const hiddenCategoriesText = computed(() => {
	const n = cats.value?.hiddenCategories ?? 0
	return `${n.toLocaleString()} ${n === 1 ? "category isn't" : "categories aren't"} listed: ${n === 1 ? "its name" : "their names"} would show something secret-looking`
})
const categoryListLabel = computed(() => (blockMode.value ? "Datastore categories: pick one to use it in this block" : "Datastore categories: pick one to list its keys"))
const keyListLabel = computed(() => {
	const cat = visibleText(activeCategoryLabel.value)
	if (!props.keyPickable) return `Keys of ${cat}`
	return blockMode.value ? `Keys of ${cat}: pick one to use it in this block` : `Keys of ${cat}: pick one to use it in a read block`
})
const waitLeft = computed(() => (retryAt.value === null ? 0 : Math.max(0, Math.ceil((retryAt.value - now.value) / 1000))))

const REQUEST = { keepOnNavigation: true, timeout: REQUEST_TIMEOUT_MS }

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

/** A failure as it is kept: a shared org recorded for this customer, a rate limit's wait started. */
function noteFailure(err: unknown, code: string): BrowseFailure {
	const f = browseFailure(err)
	if (f.kind === "shared") {
		sharedFor.value = { code, text: f.message }
		// every surface follows: the catalogue is read again unless its status already says shared
		if (!shuffleShared(props.catalog.sources.value.shuffle)) props.catalog.reload("shuffle")
	}
	if (f.kind === "rate_limited" && f.retryAfterSeconds !== null) {
		startWait(f.retryAfterSeconds)
		rateFailure.value = f
	}
	return f.kind === "too_large" ? { ...f, message: tooLargeText(f.message) } : f
}
/** A 2xx answer that still says `success: false`: its message, as a retryable failure. */
function answerFailure(data: unknown): BrowseFailure | null {
	if (!data || typeof data !== "object" || (data as { success?: unknown }).success !== false) return null
	const msg = (data as { message?: unknown }).message
	return { kind: "failed", message: typeof msg === "string" && msg.trim() ? msg : "this customer's Shuffle datastore could not be read", retryable: true, retryAfterSeconds: null }
}

// --- the categories ---------------------------------------------------------------------------------------------------

async function loadCategories(force: boolean): Promise<void> {
	const code = customer.value
	if (!code || catalogueReason.value || sharedText.value) return
	const cache = browseCategoriesCache(props.catalog)
	const kept = cache.get(code)
	if (kept && !force) {
		cats.value = kept
		return
	}
	// Shuffle is rate-limiting this org: nothing more is asked before the wait ends (Try again then)
	if (waitLeft.value > 0) {
		catsFailure.value = rateFailure.value
		return
	}
	catCtl?.abort()
	const ctl = new AbortController()
	catCtl = ctl
	const g = ++catGen
	catsLoading.value = true
	catsFailure.value = null
	try {
		const res = await Api.playbooks.shuffleDatastoreCategories(code, { ...REQUEST, signal: ctl.signal })
		if (g !== catGen || customer.value !== code) return
		const data: unknown = res?.data
		const failed = answerFailure(data)
		if (failed) {
			catsFailure.value = failed
			return
		}
		const view = categoriesView(data)
		cache.set(code, view)
		cats.value = view
		clearWait()
	} catch (err) {
		if (isCanceled(err) || g !== catGen || customer.value !== code) return
		catsFailure.value = noteFailure(err, code)
	} finally {
		if (g === catGen) catsLoading.value = false
	}
}
function refreshCategories() {
	if (catsLoading.value || waitLeft.value > 0) return
	loadCategories(true)
}

// --- the keys ---------------------------------------------------------------------------------------------------------

function resetKeys() {
	keyCtl?.abort()
	keyCtl = null
	keyGen++
	rows.value = []
	nextCursor.value = null
	more.value = false
	keysLoading.value = false
	keysFailure.value = null
	keysRead.value = false
	rowsCategory.value = ""
	pageNo = 0
	keyFocus.value = 0
	notes.value = { skipped: 0, depthNote: null, categoryNote: null, endNote: null, pageNote: null, orderNote: null }
}

/** One page of the active category's keys; `reset` starts again from the first page (the opaque cursor dropped). */
async function loadKeys(reset: boolean): Promise<void> {
	const code = customer.value
	const category = activeCategory.value
	if (!code || !category || catalogueReason.value || sharedText.value) return
	if (reset) resetKeys()
	// Shuffle is rate-limiting this org: another category picked meanwhile isn't asked for either; its first page is
	// read on Try again, once the wait ends
	if (waitLeft.value > 0) {
		keysFailure.value = rateFailure.value
		return
	}
	keyCtl?.abort()
	const ctl = new AbortController()
	keyCtl = ctl
	const g = ++keyGen
	const cursor = reset ? null : nextCursor.value
	keysLoading.value = true
	keysFailure.value = null
	try {
		const res = await Api.playbooks.shuffleDatastoreKeys(code, category, { cursor }, { ...REQUEST, signal: ctl.signal })
		if (g !== keyGen || customer.value !== code || activeCategory.value !== category) return
		const data: unknown = res?.data
		const failed = answerFailure(data)
		if (failed) {
			keysFailure.value = failed
			return
		}
		const page = keysPage(data)
		const n = pageNo++
		// no de-duplication: a key edited while paging can be listed twice (the order note says so)
		rows.value = [...rows.value, ...page.rows.map((row, i) => ({ id: `${n}-${i}`, row }))]
		if (page.category) rowsCategory.value = page.category
		nextCursor.value = page.nextCursor
		more.value = page.more
		keysRead.value = true
		now.value = Date.now()
		const prev = notes.value
		notes.value = {
			skipped: prev.skipped + page.skipped,
			depthNote: page.depthNote ?? prev.depthNote,
			categoryNote: prev.categoryNote ?? page.categoryNote,
			endNote: page.endNote,
			pageNote: page.pageNote,
			orderNote: prev.orderNote ?? page.orderNote
		}
		clearWait()
	} catch (err) {
		if (isCanceled(err) || g !== keyGen || customer.value !== code) return
		keysFailure.value = noteFailure(err, code)
	} finally {
		if (g === keyGen) keysLoading.value = false
	}
}

// --- what a failure offers --------------------------------------------------------------------------------------------

function retry(scope: "categories" | "keys") {
	if (waitLeft.value > 0) return
	if (scope === "categories") {
		loadCategories(true)
		return
	}
	// a failed "Load more" asks for the same page again; a failed first page starts again
	loadKeys(!rows.value.length)
}
function startAgain() {
	loadKeys(true)
}

/** One failure's text and its one action (Retry, a countdown, or Start again), as text nodes. */
const BrowseFailureBlock = defineComponent({
	name: "BrowseFailureBlock",
	props: {
		failure: { type: Object as PropType<BrowseFailure>, required: true },
		scope: { type: String as PropType<"categories" | "keys">, required: true }
	},
	setup(p) {
		return () => {
			const f = p.failure
			const calm = f.kind === "unconfirmed" || f.kind === "rate_limited" || f.kind === "cursor_invalid" || f.kind === "no_shuffle"
			const children = [h("span", { class: "rb-dsb-text", "data-test": "ds-browser-failure-text" }, visibleText(f.message))]
			if (f.kind === "cursor_invalid") {
				children.push(h("button", { type: "button", class: "rb-dsb-btn", "data-test": "ds-browser-start-again", onClick: startAgain }, "Start again"))
			} else if (f.kind === "rate_limited") {
				const left = waitLeft.value
				// the seconds are aria-hidden, so the live region isn't read every tick: a screen reader hears the wait
				// start (the text above) and its end ("You can try again", added once)
				children.push(
					h(
						"button",
						{
							type: "button",
							class: "rb-dsb-btn",
							"aria-disabled": left > 0 ? "true" : undefined,
							"data-test": "ds-browser-retry",
							onClick: () => retry(p.scope)
						},
						left > 0 ? ["Try again", h("span", { "aria-hidden": "true", "data-test": "ds-browser-retry-wait" }, ` in ${left} s`)] : "Try again"
					)
				)
				if (left <= 0) children.push(h("span", { class: "rb-dsb-sr", "data-test": "ds-browser-wait-over" }, "You can try again"))
			} else if (f.retryable) {
				children.push(h("button", { type: "button", class: "rb-dsb-btn", "data-test": "ds-browser-retry", onClick: () => retry(p.scope) }, "Try again"))
			}
			return h(
				"div",
				{ class: ["rb-dsb-failure", calm ? "calm" : "error"], role: calm ? "status" : "alert", "data-test": "ds-browser-failure", "data-kind": f.kind },
				children
			)
		}
	}
})

function clearDebounce() {
	if (debounce) clearTimeout(debounce)
	debounce = null
}

// --- picking --------------------------------------------------------------------------------------------------------

function pickCategory(name: string, i: number) {
	catFocus.value = i
	if (blockMode.value) {
		emit("pick-category", name)
		// listed at once, without waiting for the typed value's pause
		clearDebounce()
		blockCategory.value = name
		return
	}
	localCategory.value = name
}
function pickKey(view: KeyRowView, i: number) {
	if (!props.keyPickable) return
	keyFocus.value = i
	if (!view.usable) return
	emit("use", view.key, rowsCategory.value || activeCategory.value || "")
}

function pickAt(which: "cat" | "key", i: number) {
	if (which === "cat") {
		const opt = catOptions.value[i]
		if (opt) pickCategory(opt.value, i)
		return
	}
	const r = keyRows.value[i]
	if (r) pickKey(r.view, i)
}

/** Roving focus in a listbox: ↑/↓/Home/End move, Enter or Space picks. */
function onListKey(e: KeyboardEvent, which: "cat" | "key") {
	const list = e.currentTarget instanceof HTMLElement ? e.currentTarget : null
	if (!list) return
	const options = Array.from(list.children).filter((el): el is HTMLElement => el instanceof HTMLElement && el.dataset.index !== undefined)
	if (!options.length) return
	const focus = which === "cat" ? catFocus : keyFocus
	const current = Math.min(focus.value, options.length - 1)
	let next: number
	switch (e.key) {
		case "ArrowDown":
			next = Math.min(options.length - 1, current + 1)
			break
		case "ArrowUp":
			next = Math.max(0, current - 1)
			break
		case "Home":
			next = 0
			break
		case "End":
			next = options.length - 1
			break
		case "Enter":
		case " ":
			e.preventDefault()
			pickAt(which, current)
			return
		default:
			return
	}
	e.preventDefault()
	focus.value = next
	nextTick(() => options[next]?.focus())
}

function onKeyListKey(e: KeyboardEvent) {
	if (props.keyPickable) onListKey(e, "key")
}

// --- when to ask --------------------------------------------------------------------------------------------------------

function toggle() {
	open.value = !open.value
	if (open.value) loadCategories(false)
}

/** Block config: the typed category, once it passes the local check (else nothing is listed: its note says why). */
function settleBlockCategory(text: string | null | undefined) {
	const write = props.purpose === "write" || props.purpose === "delete"
	// RB-25: a blank category reads the server's default category once the categories answer said one
	blockCategory.value = categoryProblem(text ?? "", write) === null ? browseCategoryOf(text, cats.value?.defaultCategory) : null
}
watch(
	() => props.category,
	text => {
		if (!blockMode.value) return
		clearDebounce()
		debounce = setTimeout(settleBlockCategory, CATEGORY_DEBOUNCE_MS, text)
	}
)
// another kind of block with the same typed text (a read's category a write refuses): checked again at once, no pause
watch(
	() => props.purpose,
	() => {
		if (!blockMode.value) return
		clearDebounce()
		settleBlockCategory(props.category)
	}
)
if (blockMode.value) settleBlockCategory(props.category)
// RB-25: once the categories answer names the server's default category, a blank typed category follows it
watch(
	() => cats.value?.defaultCategory,
	() => {
		if (blockMode.value && !(props.category ?? "").trim()) settleBlockCategory(props.category)
	}
)

// the keys follow the active category while open (another category: its first page)
watch([open, activeCategory], ([isOpen, category], [, before]) => {
	if (!isOpen || !category) return
	if (category !== before || (!rows.value.length && !keysLoading.value && !keysFailure.value)) loadKeys(true)
})

// another customer: everything read for the last one goes (its categories kept for none but the current customer)
watch(customer, code => {
	catCtl?.abort()
	catCtl = null
	catGen++
	resetKeys()
	cats.value = null
	catsLoading.value = false
	catsFailure.value = null
	localCategory.value = null
	catFocus.value = 0
	clearWait()
	const cache = browseCategoriesCache(props.catalog)
	for (const k of Array.from(cache.keys())) {
		if (k !== code) cache.delete(k)
	}
	if (open.value) {
		loadCategories(false)
		if (activeCategory.value) loadKeys(true)
	}
})

onBeforeUnmount(() => {
	catCtl?.abort()
	keyCtl?.abort()
	catGen++
	keyGen++
	clearDebounce()
	stopTick()
})
</script>

<style scoped lang="scss">
.rb-dsb {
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
.rb-dsb-toggle {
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
.rb-dsb-hint {
	font-size: 11.5px;
	font-weight: 500;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-dsb-body,
.rb-dsb-section {
	display: flex;
	flex-direction: column;
	gap: 6px;
	min-width: 0;
}
.rb-dsb-head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 6px;
}
.rb-dsb-title {
	margin: 0;
	font-size: 12px;
	font-weight: 700;
	color: var(--rb-fg);
	overflow-wrap: anywhere;
}
.rb-dsb-text,
.rb-dsb-note,
.rb-dsb-problem,
.rb-dsb-empty {
	margin: 0;
	min-width: 0;
	overflow-wrap: anywhere;
	white-space: pre-wrap;
	font-size: 12px;
	line-height: 1.45;
}
.rb-dsb-note,
.rb-dsb-empty {
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-dsb-problem {
	font-size: 11.5px;
	color: var(--rb-ink-warning);
}
.rb-dsb-no-customer,
.rb-dsb-notice {
	display: flex;
	flex-direction: column;
	align-items: flex-start;
	gap: 6px;
}
.rb-dsb-notice {
	color: var(--rb-ink-warning);
}
.rb-dsb-list {
	display: flex;
	flex-direction: column;
	gap: 4px;
	max-height: 50vh; /* rb-cap: scrolls inside */
	overflow-y: auto;
	min-width: 0;
}
.rb-dsb-option {
	display: flex;
	flex-direction: column;
	gap: 3px;
	padding: 6px 8px;
	border: 1px solid var(--rb-line);
	border-radius: 8px;
	min-width: 0;
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-dsb-cat {
	flex-direction: row;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 2px 8px;
	cursor: pointer;
	&:hover,
	&.selected {
		border-color: var(--primary-color);
	}
	&.selected {
		background: color-mix(in srgb, var(--primary-color) var(--rb-tint), transparent);
	}
}
.rb-dsb-key.pickable {
	cursor: pointer;
	&:hover:not(.disabled) {
		border-color: var(--primary-color);
	}
	&.disabled {
		cursor: default;
		background: var(--rb-sunken);
	}
}
.rb-dsb-key-head {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 2px 8px;
	min-width: 0;
}
.rb-dsb-name {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 12.5px;
	font-weight: 700;
	color: var(--rb-fg);
}
.rb-dsb-mono {
	font-family: var(--font-family-mono);
	word-break: break-all;
}
.rb-dsb-seen,
.rb-dsb-meta {
	font-size: 11.5px;
	color: var(--rb-fg-2);
	font-variant-numeric: tabular-nums;
}
.rb-dsb-meta {
	display: flex;
	flex-wrap: wrap;
	gap: 2px 10px;
	min-width: 0;
	overflow-wrap: anywhere;
}
.rb-dsb-tag {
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
.rb-dsb-preview {
	margin: 0;
	padding: 6px 8px;
	border-radius: 6px;
	background: var(--rb-sunken);
	color: var(--rb-fg);
	font-family: var(--font-family-mono);
	font-size: 11.5px;
	line-height: 1.45;
	white-space: pre-wrap;
	word-break: break-all;
	min-width: 0;
}
.rb-dsb-use {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	font-size: 11.5px;
	font-weight: 600;
	color: var(--rb-ink-primary);
}
.rb-dsb-failure {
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
/* rendered by BrowseFailureBlock (a child component: its inner elements carry no scope id) */
.rb-dsb-failure :deep(.rb-dsb-text) {
	margin: 0;
	min-width: 0;
	overflow-wrap: anywhere;
	white-space: pre-wrap;
}
.rb-dsb-failure :deep(.rb-dsb-sr) {
	position: absolute;
	width: 1px;
	height: 1px;
	padding: 0;
	margin: -1px;
	border: 0;
	overflow: hidden; /* rb-clip: sr-only, hides no readable text (its one short sentence is announced, never shown) */
	clip: rect(0, 0, 0, 0);
}
.rb-dsb-btn,
.rb-dsb-failure :deep(.rb-dsb-btn) {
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
.rb-dsb-more {
	align-self: flex-start;
}
.rb-dsb-loading {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-dsb-spin {
	animation: rb-dsb-spin 1.2s linear infinite;
}
@keyframes rb-dsb-spin {
	to {
		transform: rotate(360deg);
	}
}
@media (prefers-reduced-motion: reduce) {
	.rb-dsb-spin {
		animation: none;
	}
}
</style>
