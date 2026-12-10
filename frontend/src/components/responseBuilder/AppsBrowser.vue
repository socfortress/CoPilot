<template>
	<div class="rb-apps" :class="{ 'doc-open': !!docKey, 'page': isPage }" @dblclick="onRootDblclick">
		<div class="rb-apps-head" :inert="!!docKey || undefined">
			<!-- DE-10: the Apps page's header already counts this app's actions; the search box says how many it searches -->
			<div v-if="isPage" class="rb-apps-title">
				<span>{{ visibleText(scopedApp?.label || "") }}</span>
			</div>
			<div v-else class="rb-apps-title">
				<span>Apps &amp; Actions</span>
				<span class="rb-apps-total">· {{ total.toLocaleString() }} actions in {{ model.apps.length.toLocaleString() }} apps</span>
			</div>
			<n-input
				ref="searchRef"
				v-model:value="query"
				size="small"
				clearable
				:placeholder="searchPlaceholder"
				:input-props="{ 'aria-label': searchLabel }"
				@keydown="onSearchKey"
			>
				<template #prefix><Icon name="carbon:search" :size="14" /></template>
			</n-input>

			<div class="rb-apps-controls">
				<div class="rb-seg" role="group" aria-label="List by">
					<button type="button" :aria-pressed="view.mode === 'app' ? 'true' : 'false'" @click="setMode('app')">By app</button>
					<button type="button" :aria-pressed="view.mode === 'action' ? 'true' : 'false'" @click="setMode('action')">By action</button>
				</div>
				<div class="rb-seg" role="group" aria-label="Descriptions">
					<span class="rb-seg-label">Descriptions</span>
					<button
						v-for="d in descriptionModes"
						:key="d.value"
						type="button"
						:aria-pressed="view.descriptions === d.value ? 'true' : 'false'"
						@click="setDescriptions(d.value)"
					>
						{{ d.label }}
					</button>
				</div>
			</div>

			<div class="rb-facets" role="group" aria-label="Filters">
				<!-- DE-10: the chips say what they count: every action in scope, or (a search or a chip active) the matches -->
				<span v-if="anyFacetChip" class="rb-facets-scope" data-test="facets-scope">{{ facetsScopeLabel }}</span>
				<template v-for="os in OS_ORDER" :key="os">
					<button
						v-if="counts.os[os] || facets.os.includes(os)"
						type="button"
						class="rb-facet"
						:aria-pressed="facets.os.includes(os) ? 'true' : 'false'"
						@click="toggleOs(os)"
					>
						{{ os }} · {{ counts.os[os].toLocaleString() }}
					</button>
				</template>
				<template v-for="r in RISK_ORDER" :key="r">
					<button
						v-if="counts.risk[r] || facets.risk.includes(r)"
						type="button"
						class="rb-facet"
						:aria-pressed="facets.risk.includes(r) ? 'true' : 'false'"
						@click="toggleRisk(r)"
					>
						{{ riskWordFor(r, effectiveScope?.id ?? null) }} · {{ counts.risk[r].toLocaleString() }}
					</button>
				</template>
				<button
					v-if="favourites.length || facets.favouritesOnly"
					type="button"
					class="rb-facet"
					:aria-pressed="facets.favouritesOnly ? 'true' : 'false'"
					@click="facets.favouritesOnly = !facets.favouritesOnly"
				>
					<Icon name="carbon:star-filled" :size="11" />
					Favourites only · {{ counts.favourites.toLocaleString() }}
				</button>
				<button
					v-if="anyUnavailable"
					type="button"
					class="rb-facet"
					:aria-pressed="facets.availableOnly ? 'true' : 'false'"
					@click="facets.availableOnly = !facets.availableOnly"
				>
					Available only · {{ counts.available.toLocaleString() }}
				</button>
			</div>

			<div v-if="filtering" class="rb-apps-count">
				<span>Showing {{ hits.length.toLocaleString() }} of {{ total.toLocaleString() }}</span>
				<button type="button" class="rb-link" @click="clearFilters">Clear filters</button>
			</div>

			<div v-if="addAfterLabel && !isPage && !picking" class="rb-add-after">
				<span>Adding after <strong>{{ visibleText(addAfterLabel) }}</strong></span>
				<button type="button" class="rb-icon" aria-label="Add as a new root block instead" title="Add as a new root block instead" @click="emit('clear-add-after')">
					<Icon name="carbon:close" :size="13" />
				</button>
			</div>

			<div v-if="!isPage && !picking" class="rb-strip" role="group" aria-label="Block types">
				<button
					v-for="t in shownTiles"
					:key="t.id"
					type="button"
					class="rb-tile"
					:class="`cat-${t.cat}`"
					:disabled="!tileEnabled(t)"
					:title="t.title"
					@click="onTileClick($event, t)"
				>
					<Icon :name="t.icon" :size="15" />
					<span>{{ t.label }}</span>
				</button>
			</div>
		</div>

		<div v-if="!model.apps.length" class="rb-apps-empty" :inert="!!docKey || undefined">
			<template v-if="nodeTypesError">
				<span>Couldn't load the blocks: {{ visibleText(nodeTypesError) }}</span>
				<button type="button" class="rb-link" @click="catalog.reload('nodeTypes')">
					<Icon name="carbon:renew" :size="12" />
					Retry
				</button>
			</template>
			<span v-else>Loading apps and actions</span>
		</div>
		<div v-else-if="!rows.length" class="rb-apps-empty" :inert="!!docKey || undefined">
			<span>Nothing matches. Try fewer words, or</span>
			<button type="button" class="rb-link" @click="clearFilters">clear the filters</button>
		</div>

		<div v-else class="rb-apps-list" :inert="!!docKey || undefined">
			<n-virtual-list
				v-if="virtual"
				ref="vlRef"
				class="rb-apps-vlist"
				:items="rows"
				key-field="key"
				:item-size="32"
				item-resizable
				role="list"
				aria-label="Apps and actions"
				@scroll="onVirtualScroll"
			>
				<template #default="{ item }">
					<div class="rb-apps-item" role="listitem" :data-row-app="rowAppId(item)" :data-row-kind="item.kind" :data-row-key="item.key">
						<CatalogRow v-bind="rowProps(item)" v-on="rowEvents" @select="(e: CatalogEntry, d: number) => onSelect(e, d, item.key)" />
					</div>
				</template>
			</n-virtual-list>
			<div v-if="virtual && overlayRow" class="rb-apps-overlay">
				<CatalogRow v-bind="rowProps(overlayRow)" v-on="rowEvents" @select="(e: CatalogEntry, d: number) => onSelect(e, d, overlayRow?.key ?? null)" />
			</div>
			<!-- each app is its own group, so its sticky header scrolls away with the app's last row -->
			<div v-if="!virtual" ref="plainRef" class="rb-apps-plain" role="list" aria-label="Apps and actions">
				<div v-for="group in plainGroups" :key="group.key" class="rb-apps-group" role="none" :data-group-key="group.key">
					<div
						v-for="row in group.rows"
						:key="row.key"
						class="rb-apps-item"
						role="listitem"
						:class="{ sticky: row.kind === 'app' }"
						:data-row-app="rowAppId(row)"
						:data-row-kind="row.kind"
						:data-row-key="row.key"
					>
						<CatalogRow v-bind="rowProps(row)" v-on="rowEvents" @select="(e: CatalogEntry, d: number) => onSelect(e, d, row.key)" />
					</div>
				</div>
			</div>
		</div>

		<!-- an action's documentation, over the list: Back (or Esc) brings the list back as it was -->
		<div v-if="docKey" class="rb-apps-doc rb-doc-scroll" :class="{ arming: !!armedKey }" @keydown.esc.stop="closeDoc()">
			<ActionDoc
				v-if="docEntry"
				ref="docRef"
				show-back
				:entry="docEntry"
				:app="appsById.get(docEntry.appId) ?? null"
				:favourite="favourites.includes(docEntry.key)"
				:add-after-label
				@back="closeDoc()"
				@add="e => finish(e, 'root')"
				@add-after="e => finish(e, 'after')"
				@star="onStar"
			/>
			<div v-else class="rb-apps-doc-gone">
				<button type="button" class="rb-link" @click="closeDoc()">
					<Icon name="carbon:arrow-left" :size="12" />
					Back
				</button>
				<span>{{ docAppLoading ? "Loading the list" : "This action is no longer listed" }}</span>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
// The Apps & Actions browser (SOAR_BUILDER_DESIGN.md sections 4.3-4.4): every app with its status, and
// every action it offers (each CoPilot Action, each Velociraptor artifact, each shell and quarantine
// action, each playbook, each block), searchable by name, real identifier, description and parameter,
// filtered by OS and risk, listed by app or A to Z. "+", Enter or a double-click adds an action's preset
// block; dragging drops it on the canvas. Nothing is cut: names and identifiers wrap.
import type { BrowserRow, CatalogEntry, CatalogOs, CatalogRisk, FacetSelection, SourceKey } from "./catalog"
import type { DescriptionMode, ViewMode, ViewPrefs } from "./prefs"
import type { AddWhere } from "./useBlockPlacement"
import type { CatalogHandle } from "./useCatalog"
import { NInput, NVirtualList, useMessage } from "naive-ui"
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import ActionDoc from "./ActionDoc.vue"
import {
	applyFacets,
	appOpen,
	browserRows,
	facetCounts,
	facetsActive,
	OS_ORDER,
	queryTokens,
	RISK_ORDER,
	riskWordFor,
	searchCatalog,
	unreadMatches,
	VIRTUAL_ROWS
} from "./catalog"
import CatalogRow from "./CatalogRow.vue"
import { FAVOURITES_FULL_TEXT, readViewPrefs, writeViewPrefs } from "./prefs"
import { SHUFFLE_APP_ID } from "./shuffle"
import { isCategoryAppId } from "./shuffleCategories"
import { visibleText } from "./untrustedText"

interface BlockTile {
	id: string
	label: string
	icon: string
	cat: string
	title: string
	/** focus the search, open an app, or add a block type */
	action: "search" | "app" | "block"
	target?: string
}

const props = withDefaults(
	defineProps<{
		catalog: CatalogHandle
		/** The selected block's label: a new block is added after it. */
		addAfterLabel?: string | null
		/** `pane` (the editor's left pane) or `page` (one app's list on the Apps page). */
		density?: "pane" | "page"
		/** On the Apps page (or pick mode): the app whose actions are listed. */
		scopeAppId?: string | null
		/** On the Apps page: the action whose documentation is open (its row reads selected). */
		activeKey?: string | null
		/** Pick mode (D15 "Change action"): choosing a row emits `pick` instead of adding a block. */
		pick?: boolean
		/** SH11: opens the Start block's run inputs (a Shuffle status naming no customer offers it); null: not offered. */
		openRunInputs?: (() => void) | null
	}>(),
	{ addAfterLabel: null, density: "pane", scopeAppId: null, activeKey: null, pick: false, openRunInputs: null }
)

const emit = defineEmits<{
	/** `where`: after the selected block (`default`, "Add after"), or a new root ("Add to playbook"). */
	(e: "add", entry: CatalogEntry, where: AddWhere): void
	(e: "select", entry: CatalogEntry): void
	(e: "clear-add-after"): void
	/** Pick mode: the chosen entry (D15 "Change action"). */
	(e: "pick", entry: CatalogEntry): void
}>()

/** A single click opens the documentation after this long, unless a second click makes it a double-click. */
const OPEN_DELAY_MS = 250
/** After a click opens the documentation, a slow second click still counts as the row's double-click. */
const ARMING_MS = 400

const BLOCK_TILES: BlockTile[] = [
	{ id: "action", label: "Action", icon: "carbon:search", cat: "investigate", title: "Search every action", action: "search" },
	{ id: "playbook", label: "Playbook", icon: "carbon:flow", cat: "playbook", title: "Show the playbooks", action: "app", target: "playbooks" },
	{ id: "utility", label: "Utility", icon: "carbon:function", cat: "logic", title: "Show the utilities", action: "app", target: "utilities" },
	{ id: "filter", label: "Filter", icon: "carbon:filter", cat: "logic", title: "Add a Filter block", action: "block", target: "filter" },
	{ id: "decision", label: "Decision", icon: "carbon:branch", cat: "logic", title: "Add a Decision block", action: "block", target: "decision" },
	{ id: "format", label: "Format", icon: "carbon:string-integer", cat: "logic", title: "Add a Format block", action: "block", target: "format" },
	{ id: "prompt", label: "Prompt", icon: "carbon:help", cat: "prompt", title: "Add a Prompt block", action: "block", target: "prompt" },
	// SH2: shown only while the Shuffle app is offered; it opens the app, whose Workflows section comes first
	{
		id: "shuffle",
		label: "Shuffle workflow",
		icon: "carbon:flow-connection",
		cat: "investigate",
		title: "Show the customer's Shuffle workflows",
		action: "app",
		target: SHUFFLE_APP_ID
	}
]

let message: ReturnType<typeof useMessage> | null = null
try {
	message = useMessage()
} catch {
	message = null
}

const isPage = computed(() => props.density === "page")
/** Pick mode (D15): the browser scopes to one app and emits `pick` instead of adding a block. */
const picking = computed(() => props.pick === true)
/** Whether the list is scoped to a single app — the Apps page or pick mode. */
const scopedView = computed(() => isPage.value || picking.value)
const descriptionModes = computed<{ value: DescriptionMode; label: string }[]>(() => [
	{ value: "off", label: "Off" },
	{ value: "short", label: isPage.value ? "3 lines" : "2 lines" },
	{ value: "full", label: "Full" }
])

const searchRef = ref<InstanceType<typeof NInput> | null>(null)
const docRef = ref<InstanceType<typeof ActionDoc> | null>(null)
const vlRef = ref<InstanceType<typeof NVirtualList> | null>(null)
const plainRef = ref<HTMLElement | null>(null)
const query = ref("")
/** The query the list follows: typing waits 120 ms, clearing applies at once (Clear filters, a tile). */
const debounced = ref("")
let debounceTimer: ReturnType<typeof setTimeout> | undefined
watch(
	query,
	q => {
		clearTimeout(debounceTimer)
		if (!q.trim()) {
			debounced.value = q
			return
		}
		debounceTimer = setTimeout(() => {
			debounced.value = q
		}, 120)
	},
	{ flush: "sync" }
)
onBeforeUnmount(() => clearTimeout(debounceTimer))
const facets = reactive<FacetSelection>({ os: [], risk: [], favouritesOnly: false, availableOnly: false })
const view = ref<ViewPrefs>(readViewPrefs(props.catalog.user.value))
/** Apps opened or collapsed by hand during the current search; forgotten when the search changes. */
const searchOpen = ref<Record<string, boolean>>({})
const selectedKey = ref<string | null>(null)
const descOpen = ref<Set<string>>(new Set())
/** SH4: the Shuffle workflow rows showing every step (kept here: the virtual list recycles rows). */
const stepsOpen = ref<Set<string>>(new Set())
const overlayAppId = ref<string | null>(null)

const model = computed(() => props.catalog.model.value)
const favourites = computed(() => props.catalog.favourites.value)
const recents = computed(() => props.catalog.recents.value)
const appsById = computed(() => new Map(model.value.apps.map(a => [a.id, a])))
/** The Apps page's one app (null in the pane, which lists them all). */
const scopedApp = computed(() => (isPage.value && props.scopeAppId ? (appsById.value.get(props.scopeAppId) ?? null) : null))
/** The single app a scoped view (Apps page or pick mode) lists, driving `listed` and `rows`. */
const effectiveScope = computed(() => (scopedView.value && props.scopeAppId ? (appsById.value.get(props.scopeAppId) ?? null) : null))
const listed = computed(() => (scopedView.value ? (effectiveScope.value?.entries ?? []) : model.value.entries))
const total = computed(() => listed.value.length)
const searchPlaceholder = computed(() =>
	isPage.value
		? `Search ${total.value.toLocaleString()} actions in ${visibleText(scopedApp.value?.label || "")}`
		: `Search ${total.value.toLocaleString()} actions — name, artifact, description, parameter`
)
const searchLabel = computed(() =>
	isPage.value ? `Search the actions of ${visibleText(scopedApp.value?.label || "")}` : "Search apps and actions"
)
const nodeTypesError = computed(() => props.catalog.sources.value.nodeTypes.error)
const tokens = computed(() => queryTokens(debounced.value))
const searched = computed(() => searchCatalog(listed.value, debounced.value))
const hits = computed(() => applyFacets(searched.value, facets, favourites.value))
const counts = computed(() => facetCounts(searched.value, facets, favourites.value))
const filtering = computed(() => tokens.value.length > 0 || facetsActive(facets))
const anyUnavailable = computed(() => listed.value.some(e => !e.available) || facets.availableOnly)
// DE-10: what the chips' numbers count. With a search typed or a chip picked they count only the matches (each
// group narrowed by the others), so the label says "Matching", never "All actions"; with no chip shown, no label.
const facetsScopeLabel = computed(() => {
	if (filtering.value) return effectiveScope.value ? "Matching in this app:" : "Matching across apps:"
	return effectiveScope.value ? "All actions in this app:" : "Across apps:"
})
const anyFacetChip = computed(
	() =>
		OS_ORDER.some(os => counts.value.os[os] > 0 || facets.os.includes(os))
		|| RISK_ORDER.some(r => counts.value.risk[r] > 0 || facets.risk.includes(r))
		|| favourites.value.length > 0
		|| facets.favouritesOnly
		|| anyUnavailable.value
)
const overrides = computed(() => (filtering.value ? searchOpen.value : view.value.openApps))

const rows = computed<BrowserRow[]>(() =>
	browserRows(effectiveScope.value ? [effectiveScope.value] : scopedView.value ? [] : model.value.apps, hits.value, {
		mode: view.value.mode,
		filtering: filtering.value,
		isOpen: (app, shown) => appOpen(app, shown, overrides.value, filtering.value),
		favourites: favourites.value,
		recents: recents.value,
		byKey: model.value.byKey,
		scoped: scopedView.value,
		query: tokens.value
	})
)
const virtual = computed(() => rows.value.length > VIRTUAL_ROWS)
/** The plain list's groups: one per app (its header, sections and rows), one per pin, and any rows before. */
const plainGroups = computed(() => {
	const groups: { key: string; rows: BrowserRow[] }[] = []
	let cur: { key: string; rows: BrowserRow[] } | null = null
	for (const row of rows.value) {
		if (!cur || row.kind === "app" || row.kind === "pin") {
			cur = { key: `g:${row.key}`, rows: [] }
			groups.push(cur)
		}
		cur.rows.push(row)
	}
	return groups
})
const overlayRow = computed(() => (overlayAppId.value ? rows.value.find(r => r.key === `app:${overlayAppId.value}`) || null : null))

watch(
	() => props.catalog.user.value,
	user => {
		view.value = readViewPrefs(user)
	}
)
watch(
	() => tokens.value.join(" "),
	() => {
		searchOpen.value = {}
	}
)
// a new search or filter starts at the top of the list (unless a tile cleared it to show an app)
let skipTopScroll = false
watch([() => tokens.value.join(" "), () => JSON.stringify(facets)], () => {
	if (skipTopScroll) {
		skipTopScroll = false
		return
	}
	nextTick(() => {
		if (plainRef.value) plainRef.value.scrollTop = 0
		vlRef.value?.scrollTo({ index: 0 })
	})
})

// the Apps page reads the pane's list preferences but never writes them
function saveView() {
	if (!isPage.value) writeViewPrefs(props.catalog.user.value, view.value)
}
function setMode(mode: ViewMode) {
	view.value = { ...view.value, mode }
	saveView()
}
function setDescriptions(descriptions: DescriptionMode) {
	view.value = { ...view.value, descriptions }
	saveView()
}
function toggleOs(os: CatalogOs) {
	facets.os = facets.os.includes(os) ? facets.os.filter(o => o !== os) : [...facets.os, os]
}
function toggleRisk(r: CatalogRisk) {
	facets.risk = facets.risk.includes(r) ? facets.risk.filter(x => x !== r) : [...facets.risk, r]
}
function clearFilters() {
	query.value = ""
	facets.os = []
	facets.risk = []
	facets.favouritesOnly = false
	facets.availableOnly = false
}
function onSearchKey(e: KeyboardEvent) {
	if (e.key === "Escape" && query.value) {
		e.stopPropagation()
		query.value = ""
	}
}

function setOpen(appId: string, open: boolean) {
	if (filtering.value) {
		searchOpen.value = { ...searchOpen.value, [appId]: open }
		return
	}
	view.value = { ...view.value, openApps: { ...view.value.openApps, [appId]: open } }
	saveView()
}
function toggleApp(appId: string) {
	const app = appsById.value.get(appId)
	if (!app) return
	// SB-25D: an unread app a search names counts as a hit, as browserRows counts it
	const shown = hits.value.filter(h => h.entry.appId === appId).length + (filtering.value ? unreadMatches(app, true, tokens.value).length : 0)
	setOpen(appId, !appOpen(app, shown, overrides.value, filtering.value))
}

function rowAppId(row: BrowserRow): string {
	if (row.kind === "app" || row.kind === "status") return row.app.id
	if (row.kind === "section" || row.kind === "entry") return row.appId
	return ""
}

function rowProps(row: BrowserRow) {
	const isEntry = row.kind === "entry"
	const app = isEntry ? appsById.value.get(row.appId) : undefined
	return {
		row,
		tokens: tokens.value,
		filtering: filtering.value,
		descMode: view.value.descriptions,
		descLines: (isPage.value ? 3 : 2) as 2 | 3,
		draggable: !isPage.value && !picking.value,
		selected: isEntry && row.entry.key === (isPage.value ? props.activeKey : selectedKey.value),
		descOpen: isEntry && descOpen.value.has(row.entry.key),
		stepsOpen: isEntry && stepsOpen.value.has(row.entry.key),
		favourite: isEntry && favourites.value.includes(row.entry.key),
		showApp: isEntry && (view.value.mode === "action" || row.pinned),
		appLabel: app?.label,
		appIcon: app?.icon,
		openRunInputs: props.openRunInputs ?? null
	}
}

// --- the documentation over the list (the pane only; the Apps page shows it beside the list) -------
const docKey = ref<string | null>(null)
/** The entry the documentation was opened from: Back puts the focus on its row again. */
const openerKey = ref<string | null>(null)
/**
 * The list row (data-row-key) it was opened from. Favourites and Recently used repeat an entry's row above its
 * app, with the same data-entry-key: Back must go to the copy that was clicked, not the first in the list.
 */
const openerRowKey = ref<string | null>(null)
const docAppId = ref<string | null>(null)
/** Opened by a click: a second click within ARMING_MS still adds, as a double-click of the row. */
const armedKey = ref<string | null>(null)
let pendingTimer: ReturnType<typeof setTimeout> | undefined
let armTimer: ReturnType<typeof setTimeout> | undefined
const docEntry = computed(() => (docKey.value ? (model.value.byKey.get(docKey.value) ?? null) : null))
const docAppLoading = computed(() => {
	const app = docAppId.value ? appsById.value.get(docAppId.value) : undefined
	return !!app && app.status === "loading"
})

function disarm() {
	clearTimeout(armTimer)
	armedKey.value = null
}
function openDoc(entry: CatalogEntry, byPointer = false, rowKey: string | null = null) {
	clearTimeout(pendingTimer)
	disarm()
	docKey.value = entry.key
	openerKey.value = entry.key
	openerRowKey.value = rowKey
	docAppId.value = entry.appId
	if (byPointer) {
		armedKey.value = entry.key
		armTimer = setTimeout(disarm, ARMING_MS)
	}
	nextTick(() => docRef.value?.focus())
}
function listRoot(): HTMLElement | null | undefined {
	return virtual.value ? vlRef.value?.getScrollContent() : plainRef.value
}
/** The opener's row: the very copy that was clicked, else (that copy gone) the first row of the entry. */
function openerRow(entryKey: string | null, rowKey: string | null): HTMLElement | undefined {
	const root = listRoot()
	if (!root || !entryKey) return undefined
	if (rowKey) {
		const wrapper = Array.from(root.querySelectorAll<HTMLElement>("[data-row-key]")).find(el => el.dataset.rowKey === rowKey)
		const row = wrapper?.querySelector<HTMLElement>("[data-entry-key]")
		if (row && row.dataset.entryKey === entryKey) return row
	}
	return Array.from(root.querySelectorAll<HTMLElement>("[data-entry-key]")).find(el => el.dataset.entryKey === entryKey)
}
function closeDoc(refocus = true) {
	clearTimeout(pendingTimer)
	disarm()
	if (!docKey.value) return
	const opener = openerKey.value
	const openerRowKeyNow = openerRowKey.value
	docKey.value = null
	if (!refocus) return
	nextTick(() => {
		// the list kept its scroll position under the doc: focusing must not move it
		const row = openerRow(opener, openerRowKeyNow)
		if (row) row.focus({ preventScroll: true })
		else searchRef.value?.focus()
	})
}
/** The one funnel every add/pick passes through: pick mode emits `pick`, else `add` with the right where. */
function finish(entry: CatalogEntry, where: AddWhere = "default") {
	selectedKey.value = entry.key
	if (picking.value) emit("pick", entry)
	else emit("add", entry, where)
}

/** A pointer-opened documentation's second click lands on the browser itself: it adds, as the row's double-click. */
function onRootDblclick() {
	const key = armedKey.value
	if (!key) return
	const entry = model.value.byKey.get(key)
	closeDoc()
	if (entry?.available) finish(entry, "default")
}

function onSelect(entry: CatalogEntry, detail = 0, rowKey: string | null = null) {
	selectedKey.value = entry.key
	emit("select", entry)
	if (isPage.value) return
	if (!detail) {
		openDoc(entry, false, rowKey)
	} else if (detail === 1) {
		clearTimeout(pendingTimer)
		pendingTimer = setTimeout(openDoc, OPEN_DELAY_MS, entry, true, rowKey)
	} else {
		clearTimeout(pendingTimer)
	}
}
function onAdd(entry: CatalogEntry) {
	clearTimeout(pendingTimer)
	finish(entry, "default")
}
function onStar(key: string) {
	if (!props.catalog.toggleFavourite(key)) message?.warning(FAVOURITES_FULL_TEXT)
}
function onToggleDesc(key: string) {
	const next = new Set(descOpen.value)
	if (next.has(key)) next.delete(key)
	else next.add(key)
	descOpen.value = next
}
function onToggleSteps(key: string) {
	const next = new Set(stepsOpen.value)
	if (next.has(key)) next.delete(key)
	else next.add(key)
	stepsOpen.value = next
}
function onRetry(key: SourceKey) {
	props.catalog.reload(key)
}

const rowEvents = {
	"toggle-app": toggleApp,
	retry: onRetry,
	add: onAdd,
	star: onStar,
	"toggle-desc": onToggleDesc,
	"toggle-steps": onToggleSteps
}

/** The tiles shown: the Shuffle one only while the Shuffle app is offered. */
const shownTiles = computed(() => BLOCK_TILES.filter(t => t.id !== "shuffle" || appsById.value.has(SHUFFLE_APP_ID)))

/**
 * SH2: the customer's Shuffle is read only when it is wanted: its app opened (or the Apps page or a picker scoped
 * to it), a search typed (so it is searched with the rest), or By action listing every action. A customer
 * change asks again; `load` does nothing when the answer is already in for that customer.
 */
const shuffleWanted = computed(() => {
	if (!appsById.value.has(SHUFFLE_APP_ID)) return false
	// SH10: an "any tool" app lists the labels of this customer's chosen tools, read with the same catalogue
	if (props.scopeAppId === SHUFFLE_APP_ID || isCategoryAppId(props.scopeAppId)) return true
	if (debounced.value.trim()) return true
	if (view.value.mode === "action" && !scopedView.value) return true
	return rows.value.some(r => r.kind === "app" && (r.app.id === SHUFFLE_APP_ID || isCategoryAppId(r.app.id)) && r.open)
})
watch(
	[shuffleWanted, () => props.catalog.shuffleCustomer.value],
	([wanted]) => {
		if (wanted) props.catalog.load("shuffle")
	},
	{ immediate: true }
)

function tileEnabled(t: BlockTile): boolean {
	if (t.action === "search") return true
	if (t.action === "app") return !!t.target && appsById.value.has(t.target)
	return !!t.target && !!model.value.byKey.get(`node:${t.target}`)?.available
}

function focusSearch() {
	closeDoc(false)
	searchRef.value?.focus()
}

/** Opens an app and scrolls its header to the top of the list, clearing a search or filter that hides it. */
function scrollToApp(appId: string) {
	if (!appsById.value.has(appId)) return
	closeDoc(false)
	if (filtering.value) {
		skipTopScroll = true
		clearFilters()
	}
	if (view.value.mode !== "app") setMode("app")
	setOpen(appId, true)
	nextTick(() => {
		const key = `app:${appId}`
		if (virtual.value) {
			const index = rows.value.findIndex(r => r.key === key)
			if (index >= 0) vlRef.value?.scrollTo({ index })
			return
		}
		const items = plainRef.value ? Array.from(plainRef.value.querySelectorAll<HTMLElement>("[data-row-key]")) : []
		items.find(el => el.dataset.rowKey === key)?.scrollIntoView({ block: "start" })
	})
}

// A double-click sends two clicks first: only the first acts (a keyboard press has detail 0).
function onTileClick(e: MouseEvent, t: BlockTile) {
	if (!e.detail || e.detail <= 1) onTile(t)
}
function onTile(t: BlockTile) {
	if (t.action === "search") {
		focusSearch()
		return
	}
	if (t.action === "app") {
		if (t.target) scrollToApp(t.target)
		return
	}
	const entry = t.target ? model.value.byKey.get(`node:${t.target}`) : undefined
	if (entry?.available) onAdd(entry)
}

// In the virtual list CSS can't keep a header stuck, so the header of the app at the top is drawn over it.
let scrollFrame = 0
function onVirtualScroll() {
	if (scrollFrame) return
	scrollFrame = requestAnimationFrame(() => {
		scrollFrame = 0
		const container = vlRef.value?.getScrollContainer()
		const content = vlRef.value?.getScrollContent()
		if (!container || !content) return
		const top = container.getBoundingClientRect().top
		const items = Array.from(content.querySelectorAll<HTMLElement>("[data-row-key]"))
		const first = items.find(el => el.getBoundingClientRect().bottom > top + 1)
		const appId = first?.dataset.rowApp || null
		const isHeaderAtTop = first?.dataset.rowKind === "app" && first.getBoundingClientRect().top >= top - 1
		overlayAppId.value = !appId || isHeaderAtTop || view.value.mode !== "app" ? null : appId
	})
}
watch(virtual, v => {
	if (!v) overlayAppId.value = null
})

/** Scrolls an action's row into view (the Apps page, after a deep link or Back and Forward). */
function reveal(key: string) {
	if (virtual.value) {
		const index = rows.value.findIndex(r => r.key === key)
		if (index >= 0) vlRef.value?.scrollTo({ index })
		return
	}
	const items = plainRef.value ? Array.from(plainRef.value.querySelectorAll<HTMLElement>("[data-row-key]")) : []
	items.find(el => el.dataset.rowKey === key)?.scrollIntoView?.({ block: "center" })
}

/** Scrolls an action's row into view and puts the keyboard focus on it (the Apps page, after the doc's Back). */
function focusRow(key: string) {
	reveal(key)
	nextTick(() => {
		const row = openerRow(key, null)
		if (row) row.focus({ preventScroll: true })
		else searchRef.value?.focus()
	})
}

onBeforeUnmount(() => {
	clearTimeout(pendingTimer)
	clearTimeout(armTimer)
})

defineExpose({ focusSearch, scrollToApp, reveal, focusRow })
</script>

<style scoped lang="scss">
.rb-apps {
	position: relative;
	display: flex;
	flex-direction: column;
	flex: 1;
	min-height: 0;
	min-width: 0;
	color: var(--rb-fg);
	background: var(--rb-surface);
	/* the documentation covers the list, which stays mounted (its search, filters and scroll kept) */
	&.doc-open > .rb-apps-head,
	&.doc-open > .rb-apps-list,
	&.doc-open > .rb-apps-empty {
		visibility: hidden;
	}
}
.rb-apps-doc {
	position: absolute;
	inset: 0;
	z-index: 3;
	overflow-y: auto;
	background: var(--rb-surface);
	&.arming {
		pointer-events: none;
	}
}
.rb-apps-doc-gone {
	display: flex;
	flex-direction: column;
	align-items: flex-start;
	gap: 8px;
	padding: 14px 12px;
	font-size: 12.5px;
	color: var(--rb-fg-2);
}
.rb-apps-head {
	display: flex;
	flex-direction: column;
	gap: 8px;
	padding: 10px 12px;
	border-bottom: 1px solid var(--rb-line);
}
.rb-apps-title {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 4px 6px;
	font-size: 14px;
	font-weight: 700;
	.rb-apps-total {
		font-size: 12px;
		font-weight: 500;
		color: var(--rb-fg-2);
		font-variant-numeric: tabular-nums;
	}
}
.rb-apps-controls {
	display: flex;
	flex-wrap: wrap;
	gap: 6px 10px;
}
.rb-seg {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 2px;
	padding: 2px;
	border: 1px solid var(--rb-line);
	border-radius: 7px;
	background: var(--rb-sunken);
	.rb-seg-label {
		padding: 0 4px 0 6px;
		font-size: 11px;
		font-weight: 600;
		color: var(--rb-fg-2);
	}
	button {
		padding: 2px 8px;
		border: none;
		border-radius: 5px;
		background: transparent;
		color: var(--rb-fg-2);
		font-size: 12px;
		font-weight: 600;
		cursor: pointer;
		&[aria-pressed="true"] {
			background: var(--rb-surface);
			color: var(--rb-fg);
			box-shadow: var(--rb-card-shadow);
		}
		&:hover:not([aria-pressed="true"]):not(:disabled):not([aria-disabled="true"]) {
			color: var(--rb-fg);
			background: var(--rb-hover);
		}
		&:focus-visible {
			outline: 2px solid var(--primary-color);
			outline-offset: 1px;
		}
	}
}
.rb-facets {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px;
}
.rb-facets-scope {
	font-size: 11.5px;
	font-weight: 600;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-facet {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	padding: 1px 9px;
	border: 1px solid var(--rb-line);
	border-radius: 999px;
	background: var(--rb-surface);
	color: var(--rb-fg-2);
	font-size: 11.5px;
	font-weight: 600;
	font-variant-numeric: tabular-nums;
	cursor: pointer;
	&:hover {
		border-color: var(--primary-color);
	}
	&[aria-pressed="true"] {
		border-color: var(--primary-color);
		color: var(--rb-ink-primary);
		background: color-mix(in srgb, var(--primary-color) var(--rb-tint), var(--rb-surface));
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-apps-count,
.rb-add-after {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 8px;
	font-size: 12px;
	color: var(--rb-fg-2);
	font-variant-numeric: tabular-nums;
}
.rb-add-after {
	align-self: flex-start;
	padding: 2px 4px 2px 10px;
	border: 1px solid var(--primary-color);
	border-radius: 999px;
	color: var(--rb-ink-primary);
	background: color-mix(in srgb, var(--primary-color) 8%, var(--rb-surface));
	strong {
		overflow-wrap: break-word;
	}
}
.rb-link {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	padding: 0;
	border: none;
	background: transparent;
	color: var(--rb-ink-primary);
	font-size: 12px;
	font-weight: 600;
	cursor: pointer;
	&:hover {
		text-decoration: underline;
	}
}
.rb-icon {
	display: inline-flex;
	align-items: center;
	padding: 2px;
	border: none;
	border-radius: 999px;
	background: transparent;
	color: inherit;
	cursor: pointer;
	&:hover {
		background: var(--rb-hover);
	}
}
.rb-strip {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
}
.rb-tile {
	display: inline-flex;
	align-items: center;
	gap: 5px;
	padding: 3px 8px;
	border: 1px solid var(--rb-line);
	border-radius: 7px;
	background: var(--rb-surface);
	color: var(--rb-fg);
	font-size: 12px;
	font-weight: 500;
	cursor: pointer;
	--tile: var(--rb-cat-investigate);
	&.cat-logic {
		--tile: var(--rb-cat-logic);
	}
	&.cat-prompt {
		--tile: var(--rb-cat-prompt);
	}
	&.cat-playbook {
		--tile: var(--rb-cat-playbook);
	}
	:deep(.n-icon) {
		color: var(--tile);
	}
	&:hover:not(:disabled) {
		border-color: var(--primary-color);
	}
	&:disabled {
		cursor: not-allowed;
		opacity: 0.5;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
}
.rb-apps-empty {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	padding: 14px 12px;
	font-size: 12.5px;
	color: var(--rb-fg-2);
	overflow-wrap: break-word;
}
.rb-apps-list {
	position: relative;
	display: flex;
	flex-direction: column;
	flex: 1;
	min-height: 0;
}
.rb-apps-plain {
	flex: 1;
	min-height: 0;
	overflow-y: auto;
}
.rb-apps-vlist {
	flex: 1;
	min-height: 0;
	height: 100%;
}
.rb-apps-item.sticky {
	/* bounded by its .rb-apps-group: the next app's header takes its place */
	position: sticky;
	top: 0;
	z-index: 1;
}
.rb-apps-overlay {
	position: absolute;
	top: 0;
	left: 0;
	right: 0;
	z-index: 2;
	box-shadow: var(--rb-card-shadow);
}
</style>
