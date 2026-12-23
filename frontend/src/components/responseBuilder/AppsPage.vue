<template>
	<div ref="rootRef" class="rb-ap" :class="{ wide, 'narrow': narrow, 'has-app': !!app }">
		<!-- before the blocks arrive -->
		<div v-if="!model.apps.length" class="rb-ap-empty">
			<template v-if="nodeTypesError">
				<span>Couldn't load the blocks: {{ visibleText(nodeTypesError) }}</span>
				<button type="button" class="rbc-btn rbc-btn--s rb-ap-link" @click="catalog.reload('nodeTypes')">
					<Icon name="carbon:renew" :size="12" />
					Retry
				</button>
			</template>
			<span v-else>Loading apps and actions</span>
		</div>

		<template v-else>
			<!-- 1: every app, by state (board A7's left column); alone when the page is too narrow for an app beside it -->
			<nav v-if="showNav" class="rb-ap-nav" aria-label="Apps" data-test="ap-nav">
				<div class="rbc-tabs rbc-tabs--sm rb-ap-tabs" role="tablist" aria-label="Apps">
					<button
						v-for="(t, i) in tabs"
						:id="`${uid}-tab-${t.id}`"
						:key="t.id"
						:ref="el => setTabRef(el, i)"
						type="button"
						role="tab"
						class="rbc-tab rb-ap-tab"
						:aria-selected="tab === t.id ? 'true' : 'false'"
						:aria-controls="showOverview ? `${uid}-nav ${uid}-grid` : `${uid}-nav`"
						:tabindex="tab === t.id ? 0 : -1"
						@click="tab = t.id"
						@keydown="onTabKey($event, i)"
					>
						{{ t.label }}
						<span class="rbc-cnt rbc-cnt--n">{{ t.count.toLocaleString() }}</span>
					</button>
				</div>
				<div class="rb-ap-nav-find">
					<label class="rbc-inp rb-ap-nav-search">
						<Icon name="carbon:search" :size="14" />
						<input v-model="appQuery" type="search" placeholder="Search apps" aria-label="Search apps" data-test="ap-nav-search" />
					</label>
				</div>
				<div :id="`${uid}-nav`" class="rb-ap-nav-list">
					<!-- the overview: what the page holds, and the way back from an app -->
					<button
						type="button"
						class="rb-ap-nav-row rb-ap-back"
						:class="{ on: !app }"
						:aria-current="!app ? 'true' : undefined"
						data-test="ap-nav-all"
						@click="backToApps"
					>
						<span class="rbc-tile rbc-cat-playbook"><Icon name="carbon:catalog" :size="15" /></span>
						<span class="rb-ap-nav-text">
							<span class="rb-ap-nav-name">All apps</span>
							<span class="rb-ap-nav-sub">
								{{ model.entries.length.toLocaleString() }} actions in {{ model.apps.length.toLocaleString() }} apps
							</span>
						</span>
					</button>
					<p v-if="!tabApps.length" class="rb-ap-nav-empty">{{ emptyTabText }}</p>
					<p v-else-if="!shownSections.length" class="rb-ap-nav-empty">No app matches</p>
					<div v-for="sec in shownSections" :key="sec.id" class="rb-ap-nav-section" :data-nav-section="sec.id">
						<div v-if="sec.title" class="rbc-th rb-ap-nav-th" :title="sec.subtitle">{{ sec.title }} · {{ sec.apps.length.toLocaleString() }}</div>
						<!-- SH10: the "any tool" apps need this customer's Shuffle read first: one line says why -->
						<p v-if="sec.notice" class="rb-ap-nav-note" role="status" data-test="nav-any-tool-notice">
							<span>{{ visibleText(sec.notice) }}</span>
							<button v-if="anyToolAction" type="button" class="rbc-btn rbc-btn--s" data-test="nav-any-tool-load" @click="onAnyToolAction">
								<Icon :name="anyToolAction.kind === 'run_inputs' ? 'carbon:play-filled-alt' : 'carbon:renew'" :size="12" />
								{{ visibleText(anyToolAction.label) }}
							</button>
						</p>
						<template v-else>
							<button
								v-for="a in sec.apps"
								:key="a.id"
								type="button"
								class="rb-ap-nav-row"
								:class="{ on: a.id === app?.id }"
								:aria-current="a.id === app?.id ? 'true' : undefined"
								:data-app-nav="a.id"
								@click="openApp(a.id)"
							>
								<span class="rbc-tile rbc-cat-playbook"><Icon :name="a.icon" :size="15" /></span>
								<span class="rb-ap-nav-text">
									<span class="rb-ap-nav-name">{{ visibleText(a.label) }}</span>
									<span class="rb-ap-nav-sub">{{ navSub(a) }}</span>
								</span>
								<span class="rbc-tag rb-ap-state" :class="stateOf(a).cls" :title="visibleText(a.statusText)">
									<Icon v-if="a.status === 'loading'" name="carbon:circle-dash" :size="12" class="rb-ap-spin" />
									{{ stateOf(a).word }}
								</span>
							</button>
						</template>
					</div>
				</div>
			</nav>

			<!-- 2 (no app chosen): the overview, every app as a card with what it offers and its status -->
			<div v-if="showOverview" class="rb-ap-grid-page">
				<p v-if="appId" class="rb-ap-notice" role="status">
					<Icon name="carbon:information" :size="13" />
					<span>No app called {{ visibleText(appId) }}</span>
				</p>
				<h2 class="rb-ap-title">
					Apps &amp; Actions
					<span class="rb-ap-sub">· {{ model.entries.length.toLocaleString() }} actions in {{ model.apps.length.toLocaleString() }} apps</span>
				</h2>
				<div :id="`${uid}-grid`" role="tabpanel" :aria-labelledby="`${uid}-tab-${tab}`">
					<p v-if="!tabApps.length" class="rb-ap-empty">{{ emptyTabText }}</p>
					<p v-else-if="!shownSections.length" class="rb-ap-empty">No app matches</p>
					<template v-else>
						<section v-for="sec in shownSections" :key="sec.id" class="rb-ap-section" :data-section="sec.id">
							<h3 v-if="sec.title" class="rb-ap-section-title">
								{{ sec.title }}
								<!-- its count: with one line in place of its cards, the tabs' counts would not add up otherwise -->
								<span class="rb-ap-sub">· {{ sec.apps.length.toLocaleString() }} · {{ sec.subtitle }}</span>
							</h3>
							<!-- SH10: the "any tool" apps need this customer's Shuffle read first: one line says why, never ten cards -->
							<p v-if="sec.notice" class="rb-ap-notice rb-ap-any-notice" role="status" data-test="any-tool-notice">
								<Icon name="carbon:information" :size="13" />
								<span>{{ visibleText(sec.notice) }}</span>
								<button v-if="anyToolAction" type="button" class="rbc-btn rbc-btn--s rb-ap-link" data-test="any-tool-load" @click="onAnyToolAction">
									<Icon :name="anyToolAction.kind === 'run_inputs' ? 'carbon:play-filled-alt' : 'carbon:renew'" :size="12" />
									{{ visibleText(anyToolAction.label) }}
								</button>
							</p>
							<div v-else class="rb-ap-grid" role="list">
								<div v-for="a in sec.apps" :key="a.id" class="rb-ap-card" role="listitem" :data-app-card="a.id">
									<button type="button" class="rb-ap-card-main" @click="openApp(a.id)">
										<span class="rb-ap-card-head">
											<span class="rbc-tile rbc-cat-playbook"><Icon :name="a.icon" :size="15" /></span>
											<span class="rb-ap-card-name">{{ visibleText(a.label) }}</span>
											<span v-if="appCountKnown(a)" class="rb-ap-card-count">{{ a.entries.length.toLocaleString() }}</span>
											<span class="rbc-tag rb-ap-state" :class="stateOf(a).cls">{{ stateOf(a).word }}</span>
										</span>
										<span v-if="a.description" class="rb-ap-card-desc">{{ visibleText(a.description) }}</span>
										<span v-if="cardRiskCounts(a.entries).length" class="rb-ap-risks">
											<span v-for="r in cardRiskCounts(a.entries)" :key="r.risk" class="rbc-tag rb-ap-risk" :class="`risk-${r.risk}`">
												{{ r.risk === "unknown" ? RISK_UNKNOWN_WORD : riskWordFor(r.risk, a.id) }} · {{ r.count.toLocaleString() }}
											</span>
										</span>
										<span v-if="breakdownText(a)" class="rb-ap-breakdown">{{ visibleText(breakdownText(a)) }}</span>
									</button>
									<div class="rb-ap-status" :class="`st-${a.status}`">
										<Icon v-if="a.status === 'loading'" name="carbon:circle-dash" :size="12" class="rb-ap-spin" />
										<span v-else class="rbc-dot rb-ap-dot" />
										<span class="rb-ap-status-text">{{ visibleText(a.statusText) }}</span>
										<button v-if="a.retry" type="button" class="rbc-btn rbc-btn--s rb-ap-retry" @click="retry(a.retry)">
											<Icon name="carbon:renew" :size="12" />
											Retry
										</button>
										<button v-if="a.needsCustomer" type="button" class="rbc-btn rbc-btn--s rb-ap-retry" data-test="ap-open-run-inputs" @click="openRunInputs">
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

			<!-- 2 and 3 (an app chosen): its actions, and the selected action's documentation beside them -->
			<div v-if="app" class="rb-ap-split" :class="{ narrow, 'has-doc': narrow && !!entry }">
				<main class="rb-ap-app">
					<div class="rb-ap-app-head">
						<button v-if="!showNav" type="button" class="rbc-btn rbc-btn--q rbc-btn--s rb-ap-back" @click="backToApps">
							<Icon name="carbon:arrow-left" :size="13" />
							All apps
						</button>
						<div class="rb-ap-app-title">
							<span class="rbc-tile rbc-tile--lg rbc-cat-playbook"><Icon :name="app.icon" :size="18" /></span>
							<div class="rb-ap-app-names">
								<h2 ref="appTitleRef" tabindex="-1">{{ visibleText(app.label) }}</h2>
								<!-- the app's own count; the list below heads itself "Actions · N" -->
								<span v-if="appCountKnown(app)" class="rb-ap-sub">{{ app.entries.length.toLocaleString() }} actions{{ templatesText(app) }}</span>
							</div>
							<span class="rbc-tag rb-ap-state" :class="stateOf(app).cls" data-test="ap-app-state">
								<Icon v-if="app.status === 'loading'" name="carbon:circle-dash" :size="12" class="rb-ap-spin" />
								{{ stateOf(app).word }}
							</span>
						</div>
						<!-- the status in words: a notice while the app needs setup (with what can be done about it), a line otherwise -->
						<div v-if="statusShown" class="rb-ap-status" :class="[`st-${app.status}`, needsSetup ? 'rbc-al rbc-al--warn' : 'plain']">
							<Icon v-if="needsSetup" name="carbon:warning-alt" :size="16" class="rbc-al-icon" />
							<span class="rbc-x rb-ap-status-text">{{ visibleText(app.statusText) }}</span>
							<button v-if="app.retry" type="button" class="rbc-btn rbc-btn--s rb-ap-retry" @click="retry(app.retry)">
								<Icon name="carbon:renew" :size="12" />
								Retry
							</button>
							<button v-if="app.needsCustomer" type="button" class="rbc-btn rbc-btn--s rb-ap-retry" data-test="ap-open-run-inputs" @click="openRunInputs">
								<Icon name="carbon:play-filled-alt" :size="12" />
								Open Start · run inputs
							</button>
							<!-- a connector CoPilot holds isn't set up: where that is done (a new tab: the editor keeps its unsaved work) -->
							<a
								v-if="connectorsHref"
								class="rbc-btn rbc-btn--s rb-ap-connectors"
								:href="connectorsHref"
								target="_blank"
								rel="noopener noreferrer"
								data-test="ap-open-connectors"
							>
								<Icon name="carbon:arrow-right" :size="13" />
								Open Connectors
							</a>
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

					<div class="rb-ap-list" :inert="(narrow && !!entry) || undefined">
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
				</main>
				<PaneResizeHandle v-if="!narrow" :pane label="Resize the documentation" />
				<aside
					v-if="!narrow || entry"
					class="rb-ap-doc rb-doc-scroll"
					:style="narrow ? undefined : { width: `${pane.effectiveWidth.value}px` }"
					aria-label="Documentation"
				>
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
							<button v-if="app.retry" type="button" class="rbc-btn rbc-btn--s rb-ap-retry" @click="retry(app.retry)">
								<Icon name="carbon:renew" :size="12" />
								Retry
							</button>
						</template>
						<span v-else-if="action">{{ visibleText(app.label) }} has no action {{ visibleText(action) }}</span>
						<span v-else>Choose an action to read its documentation</span>
					</div>
				</aside>
			</div>
		</template>
	</div>
</template>

<script setup lang="ts">
// The Apps page (SOAR_BUILDER_DESIGN.md section 2.6, `?view=apps`; the Console board A7), three columns: every
// app under All apps | Ready | Needs setup with a search (left); the chosen app, its status in words and its
// actions (middle); the chosen action's documentation, resizable (right). With no app chosen the middle is the
// overview: every app as a card with what it offers by risk and its status. Narrower than three columns, the
// list of apps, the app and the documentation take turns (each with its way back).
// It reads the URL's app and action through its props and says what the analyst picks through events: the builder
// owns the route, and "Add to playbook" places the block in the editor. Nothing here is cut, and every API string
// is a text node.
import type { AppBucket, CatalogApp, CatalogEntry, SourceKey } from "./catalog"
import type { AddWhere } from "./useBlockPlacement"
import type { CatalogHandle } from "./useCatalog"
import { useElementSize } from "@vueuse/core"
import { useMessage } from "naive-ui"
import { computed, inject, nextTick, ref, useId, watch } from "vue"
import { routerKey } from "vue-router"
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
/** From this width the three columns show together; below it the list of apps and an app take turns. */
const WIDE = 1000
/** The list of apps (board A7: 300px), and the least the middle column keeps beside the documentation. */
const NAV_WIDTH = 300
const MAIN_MIN = 340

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
/** "Search apps": the tab's apps whose name holds every word typed. */
const appQuery = ref("")
const shownApps = computed(() => {
	const words = appQuery.value.toLowerCase().split(/\s+/).filter(Boolean)
	if (!words.length) return tabApps.value
	return tabApps.value.filter(a => {
		const label = a.label.toLowerCase()
		return words.every(w => label.includes(w))
	})
})
/** An app's state in a word (the board's tag): Ready or Needs setup as the tabs count it, Loading while it is read. */
function stateOf(a: CatalogApp): { word: string; cls: string } {
	if (a.status === "loading") return { word: "Loading", cls: "" }
	return appBucket(a) === "ready" ? { word: "Ready", cls: "rbc-tag--ok" } : { word: "Needs setup", cls: "rbc-tag--warn" }
}
/** Under an app's name in the list: how many actions it holds, or (not known yet) its status. */
function navSub(a: CatalogApp): string {
	if (!appCountKnown(a)) return visibleText(a.statusText)
	const n = a.entries.length
	return `${n.toLocaleString()} ${n === 1 ? "action" : "actions"}`
}
/** " · used by 6 templates": the built-in templates with a block of this app; nothing when none does, or none is known. */
function templatesText(a: CatalogApp): string {
	const n = a.templateCount ?? 0
	return n > 0 ? ` · used by ${n.toLocaleString()} ${n === 1 ? "template" : "templates"}` : ""
}
const needsSetup = computed(() => !!app.value && app.value.status !== "loading" && appBucket(app.value) === "needs_setup")
/** The status is said in words unless the tag already says all of it ("Ready"). */
const statusShown = computed(() => {
	const a = app.value
	if (!a) return false
	return needsSetup.value || !!a.retry || !!a.needsCustomer || visibleText(a.statusText) !== stateOf(a).word
})
const router = inject(routerKey, null)
/**
 * "Open Connectors": only when the status is CoPilot's own "Not configured" (a connector of the deployment is missing or
 * unverified: set up under Platform → Connectors). A Shuffle status (no customer, a shared org) is not a connector's.
 */
const connectorsHref = computed<string | null>(() => {
	const a = app.value
	if (!a || a.status !== "not_configured" || a.needsCustomer || a.sharedReason) return null
	if (a.id === SHUFFLE_APP_ID || isCategoryAppId(a.id)) return null
	if (!visibleText(a.statusText).startsWith("Not configured")) return null
	return router?.resolve({ path: "/connectors" }).href ?? "/connectors"
})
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
const shownSections = computed<AppSection[]>(() => {
	const plain = shownApps.value.filter(a => !isCategoryAppId(a.id))
	const anyTool = shownApps.value.filter(a => isCategoryAppId(a.id))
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

const { width: pageWidth } = useElementSize(rootRef)
/** Room for the three columns (a width not measured yet counts as wide). */
const wide = computed(() => pageWidth.value === 0 || pageWidth.value >= WIDE)
/** Too narrow for an app's list beside its documentation: they take turns. */
const narrow = computed(() => pageWidth.value > 0 && pageWidth.value < NARROW)
/** The list of apps shows beside an app only when wide; with no app chosen it is the page. */
const showNav = computed(() => wide.value || !app.value)
/** The overview cards fill the middle while no app is chosen (wide only: narrower, the list of apps is the page). */
const showOverview = computed(() => !app.value && wide.value)
// the documentation's width (board A7: 340px), dragged from its left edge; the middle column keeps MAIN_MIN
const pane = usePaneWidth(() => props.catalog.user.value, pageWidth, {
	key: "appsDocWidth",
	def: 340,
	min: 300,
	max: 720,
	direction: -1,
	reserved: () => (wide.value ? NAV_WIDTH : 0) + MAIN_MIN
})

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
	// no overview (the page is the list of apps): the app's row in the list
	const row = Array.from(rootRef.value?.querySelectorAll<HTMLElement>("[data-app-nav]") ?? []).find(el => el.dataset.appNav === id)
	if (button) button.focus()
	else if (row) row.focus()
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
/* ---- the page: three columns on the page's ground (board A7) */
.rb-ap {
	display: flex;
	min-height: 0;
	min-width: 0;
	color: var(--rb-fg);
	background: var(--rb-body);
	font-size: 13px;
	line-height: 1.35;
}
.rb-ap-empty {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	margin: 0;
	padding: 16px;
	font-size: 12px;
	color: var(--rb-fg-2);
	overflow-wrap: break-word;
}

/* ---- 1: the apps */
.rb-ap-nav {
	display: flex;
	flex-direction: column;
	flex: 0 0 300px;
	min-width: 0;
	min-height: 0;
	background: var(--rb-pane);
	border-right: 1px solid var(--rb-hair);
}
/* alone on the page (too narrow for an app beside it): the list takes the width */
.rb-ap:not(.wide) .rb-ap-nav {
	flex: 1 1 auto;
	border-right: none;
}
.rb-ap-tab {
	font-variant-numeric: tabular-nums;
}
.rb-ap-nav-find {
	flex: none;
	padding: 12px;
	border-bottom: 1px solid var(--rb-hair);
}
.rb-ap-nav-search input[type="search"] {
	appearance: none;
}
.rb-ap-nav-list {
	flex: 1 1 auto;
	min-height: 0;
	overflow-y: auto;
	scrollbar-width: thin;
	scrollbar-color: var(--rb-line) transparent;
}
.rb-ap-nav-row {
	display: flex;
	align-items: center;
	gap: 8px;
	width: 100%;
	min-height: 44px;
	padding: 6px 12px;
	border: none;
	border-bottom: 1px solid var(--rb-hair);
	background: transparent;
	color: inherit;
	font: inherit;
	text-align: left;
	cursor: pointer;
	&:hover {
		background: var(--rb-fill);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: -2px;
	}
	/* the chosen app: tinted, and an edge the colour doesn't carry alone (aria-current says it too) */
	&.on {
		background: color-mix(in srgb, var(--primary-color) 9%, transparent);
		box-shadow: inset 2px 0 0 var(--primary-color);
	}
}
.rb-ap-nav-text {
	display: flex;
	flex-direction: column;
	flex: 1 1 0;
	min-width: 0;
}
.rb-ap-nav-name {
	font-weight: 600;
	overflow-wrap: anywhere;
}
.rb-ap-nav-sub {
	font-size: 11px;
	color: var(--rb-fg-3);
	overflow-wrap: anywhere;
	font-variant-numeric: tabular-nums;
}
.rb-ap-state {
	max-width: 50%;
	flex: 0 1 auto;
	overflow-wrap: anywhere;
}
.rb-ap-nav-th {
	overflow-wrap: anywhere;
}
.rb-ap-nav-empty,
.rb-ap-nav-note {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	margin: 0;
	padding: 10px 12px;
	border-bottom: 1px solid var(--rb-hair);
	font-size: 12px;
	line-height: 1.4;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	> span {
		min-width: 0;
	}
}

/* ---- 2 (no app chosen): the overview */
.rb-ap-grid-page {
	flex: 1 1 0;
	min-width: 0;
	min-height: 0;
	padding: 16px;
	overflow-y: auto;
	scrollbar-width: thin;
	scrollbar-color: var(--rb-line) transparent;
}
.rb-ap-notice {
	display: flex;
	align-items: flex-start;
	gap: 8px;
	margin: 0 0 12px;
	padding: 9px 10px;
	border: 1px solid color-mix(in srgb, var(--warning-color) 32%, transparent);
	border-radius: var(--rb-r);
	font-size: 12px;
	line-height: 1.4;
	color: var(--rb-fg);
	background: color-mix(in srgb, var(--warning-color) 9%, transparent);
	overflow-wrap: anywhere;
	> :first-child {
		flex: none;
		margin-top: 2px;
		color: var(--rb-ink-warning);
	}
	> span {
		min-width: 0;
	}
}
.rb-ap-title {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 4px 8px;
	margin: 0 0 12px;
	font: 600 16px/1.3 var(--rb-disp);
}
.rb-ap-sub {
	font: 400 12px/1.35 var(--font-family);
	color: var(--rb-fg-2);
	font-variant-numeric: tabular-nums;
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
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-fg-2);
	overflow-wrap: break-word;
	.rb-ap-sub {
		font-size: 11px;
		color: var(--rb-fg-3);
	}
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
	border: 1px solid var(--rb-hair);
	border-radius: var(--rb-r);
	background: var(--rb-raise);
	box-shadow: var(--rb-card-shadow);
	&:hover {
		border-color: var(--rb-line);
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
	font: inherit;
	text-align: left;
	cursor: pointer;
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 3px;
		border-radius: var(--rb-rs);
	}
}
.rb-ap-card-head {
	display: flex;
	align-items: center;
	gap: 8px;
	min-width: 0;
}
.rb-ap-card-name {
	flex: 1 1 0;
	min-width: 0;
	overflow-wrap: anywhere;
	font-weight: 600;
}
.rb-ap-card-count {
	flex: none;
	font-size: 11px;
	color: var(--rb-fg-3);
	font-variant-numeric: tabular-nums;
}
.rb-ap-card-desc,
.rb-ap-app-desc {
	min-width: 0;
	overflow-wrap: break-word;
	white-space: pre-wrap;
	font-size: 12px;
	line-height: 1.45;
	color: var(--rb-fg-2);
}
.rb-ap-app-desc {
	margin: 0;
}
.rb-ap-risks {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
}
.rb-ap-risk {
	font-variant-numeric: tabular-nums;
	color: var(--rb-ink-info);
	background: color-mix(in srgb, var(--info-color) 20%, transparent);
	&.risk-write {
		color: var(--rb-ink-primary);
		background: color-mix(in srgb, var(--primary-color) 14%, transparent);
	}
	&.risk-change {
		color: var(--rb-ink-error);
		background: color-mix(in srgb, var(--error-color) 16%, transparent);
	}
	&.risk-prompt,
	&.risk-unknown {
		color: var(--rb-ink-warning);
		background: color-mix(in srgb, var(--warning-color) 14%, transparent);
	}
	&.risk-playbook {
		color: var(--rb-fg-2);
		background: var(--rb-fill);
	}
}
.rb-ap-breakdown {
	min-width: 0;
	margin: 0;
	overflow-wrap: break-word;
	font-size: 11px;
	line-height: 1.4;
	color: var(--rb-fg-2);
	font-variant-numeric: tabular-nums;
}
.rb-ap-status {
	display: flex;
	align-items: center;
	flex-wrap: wrap;
	gap: 4px 8px;
	min-width: 0;
	font-size: 12px;
	line-height: 1.4;
	color: var(--rb-fg-2);
	.rb-ap-status-text {
		flex: 1 1 8em;
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.rb-ap-dot {
		width: 7px;
		height: 7px;
		margin-top: 5px;
		align-self: flex-start;
	}
	&.st-ready .rb-ap-dot {
		background: var(--success-color);
	}
	&.st-simulated .rb-ap-dot,
	&.st-degraded .rb-ap-dot {
		background: var(--warning-color);
	}
	&.st-not_configured .rb-ap-dot,
	&.st-error .rb-ap-dot {
		background: var(--error-color);
	}
	&.st-degraded,
	&.st-not_configured {
		color: var(--rb-ink-warning);
	}
	&.st-error {
		color: var(--rb-ink-error);
	}
	/* the app's setup notice (board A7): the status in the foreground ink, on the notice's own tint */
	&.rbc-al {
		align-items: flex-start;
		font-size: 13px;
		color: var(--rb-fg);
		.rb-ap-status-text {
			font-weight: 600;
		}
	}
}
.rb-ap-connectors {
	text-decoration: none;
}
.rb-ap-note {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	margin: 0;
	overflow-wrap: break-word;
	font-size: 12px;
	line-height: 1.4;
	color: var(--rb-fg-2);
	> :first-child {
		flex: none;
		margin-top: 2px;
	}
}
.rb-ap-retry,
.rb-ap-link {
	font-weight: 600;
}

/* ---- 2 and 3 (an app chosen): the app, and an action's documentation */
.rb-ap-split {
	position: relative;
	display: flex;
	flex: 1 1 0;
	min-height: 0;
	min-width: 0;
}
.rb-ap-app {
	display: flex;
	flex-direction: column;
	flex: 1 1 0;
	min-height: 0;
	min-width: 0;
	overflow-y: auto;
	scrollbar-width: thin;
	scrollbar-color: var(--rb-line) transparent;
}
.rb-ap-app-head {
	display: flex;
	flex-direction: column;
	flex: none;
	gap: 8px;
	padding: 16px 16px 14px;
}
.rb-ap-back {
	align-self: flex-start;
}
/* the list's first row is a row like the others: `.rb-ap-back` only names what it does */
.rb-ap-nav-row.rb-ap-back {
	align-self: auto;
}
.rb-ap-app-title {
	display: flex;
	align-items: center;
	gap: 12px;
	min-width: 0;
	h2 {
		align-self: flex-start;
		min-width: 0;
		max-width: 100%;
		margin: 0;
		overflow-wrap: anywhere;
		font: 600 16px/1.3 var(--rb-disp);
		&:focus-visible {
			outline: 2px solid var(--primary-color);
			outline-offset: 2px;
		}
	}
}
.rb-ap-app-names {
	display: flex;
	flex-direction: column;
	flex: 1 1 0;
	gap: 2px;
	min-width: 0;
}
.rb-ap-list {
	display: flex;
	flex-direction: column;
	flex: 1 0 auto;
	min-width: 0;
	min-height: 320px;
	border-top: 1px solid var(--rb-hair);
}
/* narrow, with a doc open: the app stays mounted under it (its search and scroll kept) */
.rb-ap-split.has-doc .rb-ap-app {
	position: absolute;
	inset: 0;
	visibility: hidden;
}
.rb-ap-doc {
	flex: none;
	min-width: 0;
	min-height: 0;
	overflow-y: auto;
	scrollbar-width: thin;
	scrollbar-color: var(--rb-line) transparent;
	background: var(--rb-pane);
	border-left: 1px solid var(--rb-hair);
}
.rb-ap-split.narrow .rb-ap-doc {
	flex: 1 1 auto;
	border-left: none;
}
.rb-ap-doc-empty {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	padding: 16px 12px;
	font-size: 12px;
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
