<template>
	<div ref="rootRef" class="rb-ap">
		<!-- before the blocks arrive -->
		<div v-if="!model.apps.length" class="rb-ap-empty">
			<template v-if="nodeTypesError">
				<span>Couldn't load the blocks: {{ visibleText(nodeTypesError) }}</span>
				<button type="button" class="rb-ap-link" @click="catalog.reload('nodeTypes')">
					<Icon name="carbon:renew" :size="12" />
					Retry
				</button>
			</template>
			<span v-else>Loading apps and actions</span>
		</div>

		<!-- the app grid -->
		<div v-else-if="!app" class="rb-ap-grid-page">
			<p v-if="appId" class="rb-ap-notice" role="status">
				<Icon name="carbon:information" :size="13" />
				<span>No app called {{ visibleText(appId) }}</span>
			</p>
			<h2 class="rb-ap-title">
				Apps &amp; Actions
				<span class="rb-ap-sub">· {{ model.entries.length.toLocaleString() }} actions in {{ model.apps.length.toLocaleString() }} apps</span>
			</h2>
			<div class="rb-ap-tabs" role="tablist" aria-label="Apps">
				<button
					v-for="(t, i) in tabs"
					:id="`${uid}-tab-${t.id}`"
					:key="t.id"
					:ref="el => setTabRef(el, i)"
					type="button"
					role="tab"
					class="rb-ap-tab"
					:aria-selected="tab === t.id ? 'true' : 'false'"
					:aria-controls="`${uid}-grid`"
					:tabindex="tab === t.id ? 0 : -1"
					@click="tab = t.id"
					@keydown="onTabKey($event, i)"
				>
					{{ t.label }} ({{ t.count.toLocaleString() }})
				</button>
			</div>
			<div :id="`${uid}-grid`" role="tabpanel" :aria-labelledby="`${uid}-tab-${tab}`">
				<p v-if="!tabApps.length" class="rb-ap-empty">{{ emptyTabText }}</p>
				<template v-else>
					<section v-for="sec in tabSections" :key="sec.id" class="rb-ap-section" :data-section="sec.id">
						<h3 v-if="sec.title" class="rb-ap-section-title">
							{{ sec.title }}
							<span class="rb-ap-sub">· {{ sec.subtitle }}</span>
						</h3>
						<!-- SH10: the "any tool" apps need this customer's Shuffle read first: one line says why, never ten cards -->
						<p v-if="sec.notice" class="rb-ap-notice rb-ap-any-notice" role="status" data-test="any-tool-notice">
							<Icon name="carbon:information" :size="13" />
							<span>{{ visibleText(sec.notice) }}</span>
							<button v-if="anyToolAction" type="button" class="rb-ap-link" data-test="any-tool-load" @click="onAnyToolAction">
								<Icon :name="anyToolAction.kind === 'run_inputs' ? 'carbon:play-filled-alt' : 'carbon:renew'" :size="12" />
								{{ visibleText(anyToolAction.label) }}
							</button>
						</p>
						<div v-else class="rb-ap-grid" role="list">
							<div v-for="a in sec.apps" :key="a.id" class="rb-ap-card" role="listitem" :data-app-card="a.id">
								<button type="button" class="rb-ap-card-main" @click="openApp(a.id)">
									<span class="rb-ap-card-head">
										<span class="rb-ap-tile"><Icon :name="a.icon" :size="18" /></span>
										<span class="rb-ap-card-name">{{ visibleText(a.label) }}</span>
										<span v-if="appCountKnown(a)" class="rb-ap-card-count">· {{ a.entries.length.toLocaleString() }}</span>
									</span>
									<span v-if="a.description" class="rb-ap-card-desc">{{ visibleText(a.description) }}</span>
									<span v-if="cardRiskCounts(a.entries).length" class="rb-ap-risks">
										<span v-for="r in cardRiskCounts(a.entries)" :key="r.risk" class="rb-ap-risk" :class="`risk-${r.risk}`">
											{{ r.risk === "unknown" ? RISK_UNKNOWN_WORD : riskWordFor(r.risk, a.id) }} · {{ r.count.toLocaleString() }}
										</span>
									</span>
									<span v-if="breakdownText(a)" class="rb-ap-breakdown">{{ visibleText(breakdownText(a)) }}</span>
								</button>
								<div class="rb-ap-status" :class="`st-${a.status}`">
									<Icon v-if="a.status === 'loading'" name="carbon:circle-dash" :size="12" class="rb-ap-spin" />
									<span v-else class="rb-ap-dot" />
									<span class="rb-ap-status-text">{{ visibleText(a.statusText) }}</span>
									<button v-if="a.retry" type="button" class="rb-ap-retry" @click="retry(a.retry)">
										<Icon name="carbon:renew" :size="12" />
										Retry
									</button>
									<button v-if="a.needsCustomer" type="button" class="rb-ap-retry" data-test="ap-open-run-inputs" @click="openRunInputs">
										<Icon name="carbon:play-filled-alt" :size="12" />
										Open Start · run inputs
									</button>
								</div>
								<ShuffleRunsBlocked v-if="a.warning" :text="a.warning" />
								<div v-for="(note, n) in a.notes" :key="n" class="rb-ap-note">
									<Icon name="carbon:information" :size="12" />
									<span>{{ visibleText(note) }}</span>
								</div>
							</div>
						</div>
					</section>
				</template>
			</div>
		</div>

		<!-- one app: its actions on the left, the selected action's documentation on the right -->
		<div v-else class="rb-ap-app">
			<div class="rb-ap-app-head">
				<button type="button" class="rb-ap-back" @click="backToApps">
					<Icon name="carbon:arrow-left" :size="14" />
					All apps
				</button>
				<div class="rb-ap-app-title">
					<span class="rb-ap-tile"><Icon :name="app.icon" :size="18" /></span>
					<h2 ref="appTitleRef" tabindex="-1">{{ visibleText(app.label) }}</h2>
					<!-- DE-10: every count says what it counts: this app's actions here, the facets' chips say theirs -->
					<span v-if="appCountKnown(app)" class="rb-ap-sub">· {{ app.entries.length.toLocaleString() }} actions in this app</span>
				</div>
				<div class="rb-ap-status" :class="`st-${app.status}`">
					<Icon v-if="app.status === 'loading'" name="carbon:circle-dash" :size="12" class="rb-ap-spin" />
					<span v-else class="rb-ap-dot" />
					<span class="rb-ap-status-text">{{ visibleText(app.statusText) }}</span>
					<button v-if="app.retry" type="button" class="rb-ap-retry" @click="retry(app.retry)">
						<Icon name="carbon:renew" :size="12" />
						Retry
					</button>
					<button v-if="app.needsCustomer" type="button" class="rb-ap-retry" data-test="ap-open-run-inputs" @click="openRunInputs">
						<Icon name="carbon:play-filled-alt" :size="12" />
						Open Start · run inputs
					</button>
				</div>
				<!-- RB-16: when the inventory was read, a stale copy said plainly, and an admin's "Re-read from source" -->
				<CatalogFreshness v-if="freshnessSource" :catalog :source="freshnessSource" />
				<ShuffleRunsBlocked v-if="app.warning" :text="app.warning" live />
				<div v-for="(note, n) in appHeadNotes" :key="n" class="rb-ap-note">
					<Icon name="carbon:information" :size="12" />
					<span>{{ visibleText(note) }}</span>
				</div>
				<p v-if="app.description" class="rb-ap-app-desc">{{ visibleText(app.description) }}</p>
				<!-- SH10: an "any tool" app: the tool this customer's Shuffle chose, and what its labels come from -->
				<p v-for="(line, n) in anyToolLines" :key="`any${n}`" class="rb-ap-note" data-test="any-tool-banner">
					<Icon name="carbon:information" :size="12" />
					<span>{{ visibleText(line) }}</span>
				</p>
				<p v-if="breakdownText(app)" class="rb-ap-breakdown">By group: {{ visibleText(breakdownText(app)) }}</p>
				<!-- SH8: Shuffle's whole public library, beside the apps already in the customer's Shuffle -->
				<ShuffleLibrary v-if="app.id === SHUFFLE_APP_ID" :catalog :open-run-inputs @jump="onLibraryJump" />
				<!-- SB-17D: this customer's Shuffle datastore, read only: a key picked is used in a datastore read block -->
				<ShuffleDatastoreBrowser
					v-if="app.id === SHUFFLE_APP_ID"
					:catalog
					purpose="browse"
					:open-run-inputs
					@use="(key: string, category: string) => emit('use-datastore-key', key, category)"
				/>
				<!-- SB-28D: this customer's Shuffle notifications (failed runs, app errors), read only, asked only once opened -->
				<ShuffleNotifications
					v-if="app.id === SHUFFLE_APP_ID"
					mode="browse"
					:customer="shuffleCustomer"
					:shared-text="notifSharedText"
					:open-run-inputs
				/>
				<p v-if="app.id === SHUFFLE_APP_ID && libraryNote" class="rb-ap-note" role="status" data-test="shuffle-library-jump-note">
					<Icon name="carbon:information" :size="12" />
					<span>{{ visibleText(libraryNote) }}</span>
				</p>
			</div>

			<div ref="splitRef" class="rb-ap-split" :class="{ narrow, 'has-doc': narrow && !!entry }">
				<div
					class="rb-ap-list"
					:style="narrow ? undefined : { width: `${pane.effectiveWidth.value}px` }"
					:inert="(narrow && !!entry) || undefined"
				>
					<!-- SH11: the app's head already offers "Open Start · run inputs"; the list beside it says why without a second button -->
					<AppsBrowser
						ref="browserRef"
						:catalog
						density="page"
						:scope-app-id="app.id"
						:active-key="entry?.key ?? null"
						:open-run-inputs="null"
						@select="onListSelect"
						@add="onListAdd"
					/>
				</div>
				<PaneResizeHandle v-if="!narrow" :pane label="Resize the list of actions" />
				<div v-if="!narrow || entry" class="rb-ap-doc rb-doc-scroll">
					<ActionDoc
						v-if="entry"
						ref="docRef"
						:entry
						:app
						:show-back="narrow"
						:favourite="catalog.favourites.value.includes(entry.key)"
						:add-after-label
						@back="onDocBack"
						@add="e => emit('add', e, 'root')"
						@add-after="e => emit('add', e, 'after')"
						@star="onStar"
					/>
					<div v-else class="rb-ap-doc-empty">
						<template v-if="action && app.status === 'loading'">
							<Icon name="carbon:circle-dash" :size="13" class="rb-ap-spin" />
							<span>Loading {{ visibleText(app.label) }}'s actions</span>
						</template>
						<template v-else-if="action && app.status === 'error'">
							<span>{{ visibleText(app.statusText) }}</span>
							<button v-if="app.retry" type="button" class="rb-ap-retry" @click="retry(app.retry)">
								<Icon name="carbon:renew" :size="12" />
								Retry
							</button>
						</template>
						<span v-else-if="action">{{ visibleText(app.label) }} has no action {{ visibleText(action) }}</span>
						<span v-else>Choose an action to read its documentation</span>
					</div>
				</div>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
// The Apps page (SOAR_BUILDER_DESIGN.md section 2.6, `?view=apps`): every app as a card with its status
// and what it offers by risk, under All apps | Ready | Needs setup; then one app's actions in a resizable
// list beside the selected action's documentation. It reads the URL's app and action through its props
// and says what the analyst picks through events: the builder owns the route, and "Add to playbook"
// places the block in the editor. Nothing here is cut, and every API string is a text node.
import type { AppBucket, CatalogApp, CatalogEntry, SourceKey } from "./catalog"
import type { AddWhere } from "./useBlockPlacement"
import type { CatalogHandle } from "./useCatalog"
import { useElementSize } from "@vueuse/core"
import { useMessage } from "naive-ui"
import { computed, nextTick, ref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import ActionDoc from "./ActionDoc.vue"
import AppsBrowser from "./AppsBrowser.vue"
import {
	anyToolIdleText,
	appBucket,
	appCountKnown,
	appTabCounts,
	breakdownText,
	cardRiskCounts,
	CATEGORIES_UNREAD,
	entryRef,
	findEntry,
	RISK_UNKNOWN_WORD,
	riskWordFor,
	shuffleCategoryViews,
	shuffleShared
} from "./catalog"
import { headNotes } from "./catalogFreshness"
import CatalogFreshness from "./CatalogFreshness.vue"
import PaneResizeHandle from "./PaneResizeHandle.vue"
import { FAVOURITES_FULL_TEXT } from "./prefs"
import { SHARED_ORG_TEXT, SHUFFLE_APP_ID } from "./shuffle"
import { categoryKeyOfApp, isCategoryAppId, labelResolution } from "./shuffleCategories"
import ShuffleDatastoreBrowser from "./ShuffleDatastoreBrowser.vue"
import ShuffleLibrary from "./ShuffleLibrary.vue"
import ShuffleNotifications from "./ShuffleNotifications.vue"
import ShuffleRunsBlocked from "./ShuffleRunsBlocked.vue"
import { visibleText } from "./untrustedText"
import { usePaneWidth } from "./usePaneWidth"

const props = withDefaults(
	defineProps<{
		catalog: CatalogHandle
		/** The app the URL names (null: the grid). */
		appId: string | null
		/** The action the URL names: an identifier, or a key when the app has two of that identifier. */
		action: string | null
		/** The selected block's label in the editor: "Add after" puts the new block after it. */
		addAfterLabel?: string | null
	}>(),
	{ addAfterLabel: null }
)

const emit = defineEmits<{
	(e: "open-app", id: string | null): void
	(e: "open-action", ref: string | null): void
	(e: "add", entry: CatalogEntry, where: AddWhere): void
	/** SH11: open the Start block's run inputs in the editor (a Shuffle status naming no customer offers it). */
	(e: "open-run-inputs"): void
	/** SB-17D: a datastore key picked in the Shuffle app's datastore browser, to use in a datastore read block. */
	(e: "use-datastore-key", key: string, category: string): void
}>()

/** Below this width the list and the documentation take turns (the documentation with Back). */
const NARROW = 760

type Tab = "all" | AppBucket

let message: ReturnType<typeof useMessage> | null = null
try {
	message = useMessage()
} catch {
	message = null
}

const uid = `rb-ap-${useId()}`
const tab = ref<Tab>("all")
const tabRefs: (HTMLElement | null)[] = []
const splitRef = ref<HTMLElement | null>(null)
const browserRef = ref<InstanceType<typeof AppsBrowser> | null>(null)
const rootRef = ref<HTMLElement | null>(null)
const appTitleRef = ref<HTMLElement | null>(null)
const docRef = ref<InstanceType<typeof ActionDoc> | null>(null)
/**
 * Where the keyboard focus goes once the route has moved (the element that had it is gone or made inert):
 * the documentation, an action's row, the app's title, or the card of the app just left.
 */
type PendingFocus = { kind: "doc" } | { kind: "row"; key: string } | { kind: "title" } | { kind: "card"; id: string }
const pendingFocus = ref<PendingFocus | null>(null)
/** The action the list itself just chose: no need to scroll the list to it. */
const ownKey = ref<string | null>(null)

const model = computed(() => props.catalog.model.value)
/** SB-28D: the customer the Shuffle notifications are read for (the catalogue's Shuffle customer). */
const shuffleCustomer = computed(() => props.catalog.shuffleCustomer.value)
/**
 * SB-28D: what the catalogue already says of a shared org: the notifications route refuses any shared org (even one the
 * server lets blocks use), so the section says so without asking.
 */
const notifSharedText = computed(() => {
	const shared = shuffleShared(props.catalog.sources.value.shuffle)
	if (!shared) return null
	return shared.usable ? SHARED_ORG_TEXT : shared.text
})
const nodeTypesError = computed(() => props.catalog.sources.value.nodeTypes.error)
const app = computed(() => (props.appId ? (model.value.apps.find(a => a.id === props.appId) ?? null) : null))
const entry = computed<CatalogEntry | null>(() => (app.value ? findEntry(model.value, app.value.id, props.action) : null))
// RB-16: the two catalogues read from a source CoPilot caches (an admin may re-read them): CoPilot Actions and Shuffle
const freshnessSource = computed<"actions" | "shuffle" | null>(() => {
	if (app.value?.id === "copilot_actions") return "actions"
	if (app.value?.id === SHUFFLE_APP_ID) return "shuffle"
	return null
})
// RB-16: the stale CoPilot Actions reason is said once on the head, by the freshness row (with when it was read)
const appHeadNotes = computed(() => headNotes(app.value?.notes ?? [], freshnessSource.value, props.catalog.sources.value.actions.data))
const counts = computed(() => appTabCounts(model.value.apps))
const tabs = computed<{ id: Tab; label: string; count: number }[]>(() => [
	{ id: "all", label: "All apps", count: counts.value.all },
	{ id: "ready", label: "Ready", count: counts.value.ready },
	{ id: "needs_setup", label: "Needs setup", count: counts.value.needs_setup }
])
const tabApps = computed(() => (tab.value === "all" ? model.value.apps : model.value.apps.filter(a => appBucket(a) === tab.value)))
/**
 * SH10: why the "any tool" apps can't be listed yet (this customer's Shuffle not read, unavailable, or its tool
 * choices unreadable); null once they can.
 */
const anyToolNotice = computed<string | null>(() => {
	const shuffle = model.value.apps.find(a => a.id === SHUFFLE_APP_ID)
	if (!shuffle) return null
	// idle: the Shuffle app's own "Open to load" text would point at an app the analyst isn't looking at
	if (shuffle.status === "idle") return anyToolIdleText(props.catalog.shuffleCustomer.value)
	// SB-1: a shared org: the server's fixed text, once for the section; a failed refresh says why Try again is offered
	if (shuffle.sharedReason) {
		const refreshError = shuffle.retry ? props.catalog.sources.value.shuffle?.error : null
		return refreshError ? `${shuffle.sharedReason}. Couldn't refresh: ${refreshError}` : shuffle.sharedReason
	}
	if (shuffle.status !== "ready" && shuffle.status !== "degraded") return shuffle.statusText
	return shuffleCategoryViews(props.catalog.sources.value.shuffle) ? null : CATEGORIES_UNREAD
})
/**
 * The notice's button: open Start's run inputs (no customer yet), read this customer's Shuffle (first time), or again
 * after a failure.
 */
const anyToolAction = computed<{ label: string; kind: "load" | "reload" | "run_inputs" } | null>(() => {
	const shuffle = model.value.apps.find(a => a.id === SHUFFLE_APP_ID)
	const customer = props.catalog.shuffleCustomer.value
	if (!shuffle) return null
	if (!customer) return shuffle.needsCustomer ? { label: "Open Start · run inputs", kind: "run_inputs" } : null
	if (shuffle.status === "loading") return null
	if (shuffle.status === "idle") return { label: `Load ${customer}'s tools`, kind: "load" }
	// SB-1: asking again about a shared org gives the same answer: no "Try again" (unless a refresh itself failed)
	if (shuffle.sharedReason && !shuffle.retry) return null
	if (!anyToolNotice.value) return null
	return { label: "Try again", kind: "reload" }
})
function openRunInputs() {
	emit("open-run-inputs")
}
function onAnyToolAction() {
	const kind = anyToolAction.value?.kind
	if (kind === "run_inputs") openRunInputs()
	else if (kind === "reload") props.catalog.reload("shuffle")
	else if (kind === "load") props.catalog.load("shuffle")
}
interface AppSection {
	id: "apps" | "any"
	title: string
	subtitle: string
	apps: CatalogApp[]
	notice: string | null
}
/** The tab's apps: CoPilot's and Shuffle's first, then the "any tool" apps under their own heading. */
const tabSections = computed<AppSection[]>(() => {
	const plain = tabApps.value.filter(a => !isCategoryAppId(a.id))
	const anyTool = tabApps.value.filter(a => isCategoryAppId(a.id))
	const out: AppSection[] = []
	if (plain.length) out.push({ id: "apps", title: "", subtitle: "", apps: plain, notice: null })
	if (anyTool.length) {
		out.push({
			id: "any",
			title: "Any tool",
			subtitle: "the tool each customer's Shuffle chose for the category runs it",
			apps: anyTool,
			notice: anyToolNotice.value
		})
	}
	return out
})
/** SH10: inside an "any tool" app, the tool this customer's Shuffle chose, and where its labels come from. */
const anyToolLines = computed<string[]>(() => {
	const key = categoryKeyOfApp(app.value?.id)
	if (!key) return []
	const view = shuffleCategoryViews(props.catalog.sources.value.shuffle)?.find(v => v.key === key)
	if (!view) return []
	const out: string[] = []
	if (view.appId && view.appInstalled) {
		out.push(`This customer's Shuffle chose ${view.appName ?? view.appId} for ${view.display}`)
		if (!view.labels.some(l => !l.extra)) out.push(`Shuffle lists no labels for ${view.display}; only the chosen tool's own labels appear here`)
	} else {
		// no usable tool: say that, not something about a chosen tool that doesn't exist
		out.push(labelResolution(view, null).text)
	}
	return out
})
/** SH11: every app is in exactly one of Ready and Needs setup, so an empty tab needs no "see All apps". */
const emptyTabText = computed(() => (tab.value === "ready" ? "No app is ready yet" : "Every app is set up"))

const { width: splitWidth } = useElementSize(splitRef)
const narrow = computed(() => splitWidth.value > 0 && splitWidth.value < NARROW)
const pane = usePaneWidth(() => props.catalog.user.value, splitWidth, { key: "appsListWidth", def: 420, reserved: 360 })

function setTabRef(el: unknown, i: number) {
	tabRefs[i] = el instanceof HTMLElement ? el : null
}
function onTabKey(e: KeyboardEvent, i: number) {
	const last = tabs.value.length - 1
	let next = -1
	if (e.key === "ArrowRight") next = i === last ? 0 : i + 1
	else if (e.key === "ArrowLeft") next = i === 0 ? last : i - 1
	else if (e.key === "Home") next = 0
	else if (e.key === "End") next = last
	if (next < 0) return
	e.preventDefault()
	tab.value = tabs.value[next].id
	nextTick(() => tabRefs[next]?.focus())
}

function retry(key: SourceKey) {
	props.catalog.reload(key)
}
function onStar(key: string) {
	if (!props.catalog.toggleFavourite(key)) message?.warning(FAVOURITES_FULL_TEXT)
}
function onListSelect(e: CatalogEntry) {
	const a = app.value
	if (!a) return
	ownKey.value = e.key
	// narrow: the list becomes inert under the documentation, so the focus moves into it
	if (narrow.value) pendingFocus.value = { kind: "doc" }
	emit("open-action", entryRef(a, e))
}
/** The list's own adds (its "+", Enter, double-click) make a new block: nothing on this page says what is selected in the editor. */
function onListAdd(e: CatalogEntry, where: AddWhere) {
	emit("add", e, where === "default" ? "root" : where)
}
/**
 * SH8: said while a library app marked installed has no action listed (the catalogue is read again), or once the
 * read is in and it still has none. Cleared by a jump that lands, another customer, or leaving the Shuffle app.
 */
const libraryNote = ref<string | null>(null)
/** Bumped by every jump (and a customer change): an older jump's reread never opens or says anything. */
let jumpGen = 0
/** SH8: the Shuffle app's first action of a library app (by its org id, else its exact name), opened and focused. */
function openLibraryApp(appId: string | null, name: string): boolean {
	const a = app.value
	if (!a || a.id !== SHUFFLE_APP_ID) return false
	const first =
		(appId ? a.entries.find(e => e.meta.shuffle?.appId === appId) : undefined)
		?? a.entries.find(e => e.meta.kind === "shuffle" && e.meta.shuffle?.appName === name)
	if (!first) return false
	libraryNote.value = null
	// the documentation can sit below the library (wide) or replace the list (narrow): the focus takes the analyst there
	pendingFocus.value = { kind: "doc" }
	if (entry.value?.key === first.key) nextTick(applyPendingFocus)
	else emit("open-action", entryRef(a, first))
	return true
}
/** SH8: an installed library app opens its first action; with none listed yet, once the catalogue is read again. */
async function onLibraryJump(appId: string | null, name: string) {
	const gen = ++jumpGen
	if (openLibraryApp(appId, name)) return
	const customer = props.catalog.shuffleCustomer.value
	libraryNote.value = `${name} has no action listed yet; reading this customer's Shuffle again`
	await props.catalog.reload("shuffle")
	if (gen !== jumpGen || props.catalog.shuffleCustomer.value !== customer || app.value?.id !== SHUFFLE_APP_ID) return
	if (openLibraryApp(appId, name)) return
	const err = props.catalog.sources.value.shuffle?.error ?? null
	libraryNote.value = err ? `Couldn't read this customer's Shuffle again: ${err}` : `${name} has no action listed in this customer's Shuffle`
}
// two sources, each compared by value: the model rebuilds while the catalogue is read again, and that is no change
watch(
	[() => props.catalog.shuffleCustomer.value, () => app.value?.id ?? null],
	() => {
		jumpGen++
		libraryNote.value = null
	}
)
function onDocBack() {
	if (entry.value) pendingFocus.value = { kind: "row", key: entry.value.key }
	emit("open-action", null)
}
function openApp(id: string) {
	pendingFocus.value = { kind: "title" }
	emit("open-app", id)
}
function backToApps() {
	if (app.value) pendingFocus.value = { kind: "card", id: app.value.id }
	emit("open-app", null)
}

function focusCard(id: string) {
	const card = Array.from(rootRef.value?.querySelectorAll<HTMLElement>("[data-app-card]") ?? []).find(el => el.dataset.appCard === id)
	const button = card?.querySelector<HTMLElement>(".rb-ap-card-main")
	if (button) button.focus()
	else tabRefs[tabs.value.findIndex(t => t.id === tab.value)]?.focus()
}
function applyPendingFocus() {
	const p = pendingFocus.value
	if (!p) return
	if (p.kind === "doc") {
		if (!entry.value) return
		pendingFocus.value = null
		docRef.value?.focus()
	} else if (p.kind === "row") {
		if (entry.value) return
		pendingFocus.value = null
		browserRef.value?.focusRow(p.key)
	} else if (p.kind === "title") {
		if (!app.value) return
		pendingFocus.value = null
		appTitleRef.value?.focus()
	} else {
		if (app.value) return
		pendingFocus.value = null
		focusCard(p.id)
	}
}
watch(
	() => [app.value?.id ?? null, entry.value?.key ?? null] as const,
	() => nextTick(applyPendingFocus),
	{ flush: "post" }
)

// a deep link, Back or Forward opens an action the list didn't choose: scroll the list to it
watch(
	() => entry.value?.key ?? null,
	key => {
		if (!key || key === ownKey.value) return
		ownKey.value = key
		nextTick(() => browserRef.value?.reveal(key))
	},
	{ immediate: true, flush: "post" }
)
</script>

<style scoped lang="scss">
.rb-ap {
	display: flex;
	flex-direction: column;
	min-height: 0;
	min-width: 0;
	overflow-y: auto;
	color: var(--rb-fg);
	background: var(--rb-surface);
}
.rb-ap-empty {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	padding: 16px;
	font-size: 12.5px;
	color: var(--rb-fg-2);
	overflow-wrap: break-word;
}
.rb-ap-grid-page {
	padding: 16px 20px 24px;
	min-width: 0;
}
.rb-ap-notice {
	display: flex;
	align-items: flex-start;
	gap: 6px;
	margin: 0 0 10px;
	padding: 6px 10px;
	border-radius: 8px;
	font-size: 12.5px;
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) var(--rb-tint), transparent);
	overflow-wrap: anywhere;
}
.rb-ap-title {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 4px 8px;
	margin: 0 0 10px;
	font-size: 18px;
	font-weight: 700;
}
.rb-ap-sub {
	font-size: 12.5px;
	font-weight: 500;
	color: var(--rb-fg-2);
	font-variant-numeric: tabular-nums;
}
.rb-ap-tabs {
	display: flex;
	flex-wrap: wrap;
	gap: 2px;
	margin-bottom: 14px;
	border-bottom: 1px solid var(--rb-line);
}
.rb-ap-tab {
	padding: 6px 12px;
	border: none;
	border-bottom: 2px solid transparent;
	background: transparent;
	color: var(--rb-fg-2);
	font-size: 13px;
	font-weight: 600;
	font-variant-numeric: tabular-nums;
	cursor: pointer;
	&[aria-selected="true"] {
		color: var(--rb-fg);
		border-bottom-color: var(--primary-color);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: -2px;
	}
}
.rb-ap-section + .rb-ap-section {
	margin-top: 18px;
}
.rb-ap-section-title {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 4px 8px;
	margin: 0 0 8px;
	font-size: 14px;
	font-weight: 700;
	overflow-wrap: break-word;
}
.rb-ap-any-notice {
	flex-wrap: wrap;
	align-items: center;
}
.rb-ap-grid {
	display: grid;
	grid-template-columns: repeat(auto-fill, minmax(min(260px, 100%), 1fr));
	gap: 12px;
}
.rb-ap-card {
	display: flex;
	flex-direction: column;
	gap: 6px;
	min-width: 0;
	padding: 12px;
	border: 1px solid var(--rb-line);
	border-radius: 10px;
	background: var(--rb-surface);
	box-shadow: var(--rb-card-shadow);
	&:hover {
		border-color: var(--primary-color);
	}
}
.rb-ap-card-main {
	display: flex;
	flex-direction: column;
	align-items: stretch;
	gap: 6px;
	min-width: 0;
	padding: 0;
	border: none;
	background: transparent;
	color: inherit;
	text-align: left;
	cursor: pointer;
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 3px;
		border-radius: 6px;
	}
}
.rb-ap-card-head {
	display: flex;
	align-items: center;
	flex-wrap: wrap;
	gap: 8px;
	min-width: 0;
}
.rb-ap-tile {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	flex-shrink: 0;
	width: 30px;
	height: 30px;
	border-radius: 7px;
	color: var(--rb-ink-primary);
	background: color-mix(in srgb, var(--primary-color) var(--rb-tint), transparent);
}
.rb-ap-card-name {
	min-width: 0;
	overflow-wrap: break-word;
	font-size: 14px;
	font-weight: 700;
}
.rb-ap-card-count {
	font-size: 12.5px;
	font-weight: 600;
	color: var(--rb-fg-2);
	font-variant-numeric: tabular-nums;
}
.rb-ap-card-desc,
.rb-ap-app-desc {
	min-width: 0;
	overflow-wrap: break-word;
	white-space: pre-wrap;
	font-size: 12.5px;
	line-height: 1.45;
	color: var(--rb-fg-2);
}
.rb-ap-app-desc {
	margin: 4px 0 0;
}
.rb-ap-risks {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
}
.rb-ap-risk {
	padding: 1px 7px;
	border-radius: 999px;
	font-size: 11px;
	font-weight: 600;
	font-variant-numeric: tabular-nums;
	color: var(--rb-ink-success);
	background: color-mix(in srgb, var(--success-color) var(--rb-tint), transparent);
	&.risk-write {
		color: var(--rb-ink-primary);
		background: color-mix(in srgb, var(--primary-color) var(--rb-tint), transparent);
	}
	&.risk-change {
		color: var(--rb-ink-error);
		background: color-mix(in srgb, var(--error-color) var(--rb-tint), transparent);
	}
	&.risk-prompt {
		color: var(--rb-ink-warning);
		background: color-mix(in srgb, var(--warning-color) var(--rb-tint), transparent);
	}
	&.risk-playbook {
		color: var(--rb-fg-2);
		background: var(--rb-sunken);
	}
	&.risk-unknown {
		color: var(--rb-ink-warning);
		background: color-mix(in srgb, var(--warning-color) var(--rb-tint), transparent);
	}
}
.rb-ap-breakdown {
	min-width: 0;
	margin: 0;
	overflow-wrap: break-word;
	font-size: 11.5px;
	color: var(--rb-fg-2);
	font-variant-numeric: tabular-nums;
}
.rb-ap-status {
	display: flex;
	align-items: center;
	flex-wrap: wrap;
	gap: 4px 6px;
	min-width: 0;
	font-size: 11.5px;
	color: var(--rb-fg-2);
	.rb-ap-dot {
		width: 7px;
		height: 7px;
		flex-shrink: 0;
		border-radius: 999px;
		background: var(--rb-fg-3);
	}
	.rb-ap-status-text {
		min-width: 0;
		overflow-wrap: break-word;
	}
	&.st-ready .rb-ap-dot {
		background: var(--success-color);
	}
	&.st-simulated .rb-ap-dot,
	&.st-degraded .rb-ap-dot {
		background: var(--warning-color);
	}
	&.st-degraded,
	&.st-not_configured {
		color: var(--rb-ink-warning);
	}
	&.st-not_configured .rb-ap-dot,
	&.st-error .rb-ap-dot {
		background: var(--error-color);
	}
	&.st-error {
		color: var(--rb-ink-error);
	}
}
.rb-ap-note {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	overflow-wrap: break-word;
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-ap-retry,
.rb-ap-link {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	padding: 0 6px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-surface);
	color: var(--rb-fg);
	font-size: 11.5px;
	font-weight: 600;
	cursor: pointer;
	&:hover {
		border-color: var(--primary-color);
	}
}

.rb-ap-app {
	display: flex;
	flex-direction: column;
	flex: 1;
	min-height: 0;
	min-width: 0;
}
.rb-ap-app-head {
	display: flex;
	flex-direction: column;
	gap: 4px;
	padding: 12px 16px;
	border-bottom: 1px solid var(--rb-line);
}
.rb-ap-back {
	align-self: flex-start;
	display: inline-flex;
	align-items: center;
	gap: 4px;
	padding: 2px 8px 2px 4px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-surface);
	color: var(--rb-fg);
	font-size: 12px;
	font-weight: 600;
	cursor: pointer;
	&:hover {
		border-color: var(--primary-color);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-ap-app-title {
	display: flex;
	align-items: center;
	flex-wrap: wrap;
	gap: 8px;
	min-width: 0;
	h2 {
		min-width: 0;
		margin: 0;
		overflow-wrap: break-word;
		font-size: 17px;
		font-weight: 700;
	}
}
.rb-ap-split {
	position: relative;
	display: flex;
	flex: 1;
	min-height: 480px;
	min-width: 0;
}
.rb-ap-list {
	display: flex;
	flex-direction: column;
	flex-shrink: 0;
	min-width: 0;
	min-height: 0;
	border-right: 1px solid var(--rb-line);
}
.rb-ap-split.narrow .rb-ap-list {
	flex: 1;
	border-right: none;
}
/* narrow, with a doc open: the list stays mounted under it (its search and scroll kept) */
.rb-ap-split.has-doc .rb-ap-list {
	position: absolute;
	inset: 0;
	visibility: hidden;
}
.rb-ap-doc {
	flex: 1;
	min-width: 0;
	min-height: 0;
	overflow-y: auto;
	background: var(--rb-surface);
}
.rb-ap-doc-empty {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	padding: 24px 16px;
	font-size: 13px;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-ap-spin {
	animation: rb-ap-spin 1.2s linear infinite;
}
@keyframes rb-ap-spin {
	to {
		transform: rotate(360deg);
	}
}
@media (prefers-reduced-motion: reduce) {
	.rb-ap-spin {
		animation: none;
	}
}
</style>
