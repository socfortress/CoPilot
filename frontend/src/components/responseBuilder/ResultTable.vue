<template>
	<div ref="box" class="rb-rt" :class="{ 'rt-nowrap': !wrap, 'rt-compact': compact }">
		<div v-if="hasBar" class="rt-bar">
			<!-- which list of the result is shown, by its key and its count (one list: its name, still said; in the right
			     pane, with its tools). Always there when there is a choice of lists -->
			<div v-if="tools || fields.length > 1" class="rt-fields" role="group" aria-label="Lists in this result">
				<button
					v-for="f in fields"
					:key="f.key"
					type="button"
					class="rbc-btn rbc-btn--s rt-field"
					:class="{ active: f.key === active?.key, 'rbc-btn--on': f.key === active?.key }"
					:aria-pressed="f.key === active?.key ? 'true' : 'false'"
					@click="emit('update:field', f.key)"
				>
					<span class="rt-field-name">{{ visibleText(f.label) }}</span>
					<span class="rt-field-count">({{ formatCount(f.count) }})</span>
				</button>
			</div>

			<div v-if="tools" class="rt-toolbar">
				<n-popover trigger="click" placement="bottom-start" class="rb-scope rt-cols-pop">
					<template #trigger>
						<button type="button" class="rbc-btn rbc-btn--ter rbc-btn--s">{{ columnsButtonLabel(visibleCols.length, model.columns.length) }}</button>
					</template>
					<div class="rt-cols">
						<div class="rt-cols-actions">
							<button type="button" class="rbc-btn rbc-btn--ter rbc-btn--s" @click="hidden = new Set()">All</button>
							<button type="button" class="rbc-btn rbc-btn--ter rbc-btn--s" @click="hidden = new Set(model.columns)">None</button>
						</div>
						<n-input v-model:value="colFilter" size="small" clearable placeholder="Filter columns" />
						<div class="rt-cols-list" :style="COL_LIST_STYLE">
							<n-checkbox
								v-for="c in filteredCols"
								:key="c"
								:checked="!hidden.has(c)"
								@update:checked="(v: boolean) => toggleColumn(c, v)"
							>
								<span class="rt-col-name">{{ visibleText(c) }}</span>
							</n-checkbox>
							<span v-if="!filteredCols.length" class="rt-muted">No column matches</span>
						</div>
					</div>
				</n-popover>
				<n-input v-model:value="search" size="small" clearable placeholder="Search rows" class="rt-search">
					<template #prefix><Icon name="carbon:search" :size="14" /></template>
				</n-input>
				<button type="button" class="rbc-btn rbc-btn--ter rbc-btn--s" :class="{ 'rbc-btn--on': wrap }" :aria-pressed="wrap ? 'true' : 'false'" @click="wrap = !wrap">
					Wrap
				</button>
				<button
					type="button"
					class="rbc-btn rbc-btn--ter rbc-btn--s"
					:class="{ 'rbc-btn--on': compact }"
					:aria-pressed="compact ? 'true' : 'false'"
					@click="compact = !compact"
				>
					Compact rows
				</button>
			</div>

			<p v-if="cutText" class="rt-cut" role="note">{{ cutText }}</p>
			<p v-if="sizeCutText" class="rt-cut" role="note" data-test="rt-size-cut">{{ sizeCutText }}</p>
			<!-- SB-10: the server's reason, said once for every hidden value of this list (each cell shows its tag and size) -->
			<p v-if="hiddenNote" class="rt-hidden-note" role="note" data-test="rt-hidden-note">
				<Icon name="carbon:view-off" :size="12" />
				<span>{{ hiddenNote }}</span>
			</p>
		</div>

		<n-data-table
			v-bind="frameProps"
			class="rt-table"
			:columns
			:data="viewRows"
			:row-key
			:bordered="false"
			:single-line="false"
			:scroll-x
			:size="compact ? 'small' : 'medium'"
			:min-row-height="compact ? 28 : 34"
			@update:sorter="onSorter"
			@unstable-column-resize="onResize"
			@scroll="closePop()"
		/>

		<div class="rt-foot">
			<span class="rt-caption">{{ caption }}</span>
			<span v-if="reported" class="rt-note">
				The block reports {{ visibleText(reported.key) }} {{ formatCount(reported.value) }}; this list holds
				{{ formatCount(model.rows.length) }}
			</span>
			<!-- RB-7D: a for-each's last results row that is a per-run limit's note (the server never counts it as an item) -->
			<span v-if="capNote" class="rt-note" data-test="rt-cap-note">
				The row with index {{ capNote.index }} is the run's per-run limit, not an item: {{ visibleText(capNote.text) }}. It is
				not counted as a failed item.<template v-if="!capShown"> The search hides that row.</template>
			</span>
			<!-- a search or hidden columns go on applying with the tools closed: the way back is said beside the counts -->
			<button v-if="!tools && narrowed" type="button" class="rbc-btn rbc-btn--ter rbc-btn--s" data-test="rt-show-all" @click="showAll">Show all</button>
			<!-- "Download CSV" is the result's tab row command (ResultViewer calls downloadAs through the exposed handle) -->
			<span v-if="tools" class="rt-foot-actions">
				<button type="button" class="rbc-btn rbc-btn--q rbc-btn--s" @click="copyAs('csv')">Copy CSV</button>
				<button type="button" class="rbc-btn rbc-btn--q rbc-btn--s" @click="copyAs('json')">Copy JSON</button>
				<button type="button" class="rbc-btn rbc-btn--q rbc-btn--s" @click="downloadAs('json')">Download JSON</button>
			</span>
			<span class="rt-status" role="status" aria-live="polite">{{ status }}</span>
		</div>

		<n-popover
			:show="pop.show"
			:x="pop.x"
			:y="pop.y"
			trigger="manual"
			placement="bottom-start"
			class="rb-scope rt-cell-pop"
			:style="POP_STYLE"
			@clickoutside="closePop()"
		>
			<div ref="popBody" class="rt-pop-body" role="dialog" :aria-label="popLabel">
				<JsonTree
					v-if="pop.show"
					variant="inline"
					:data="pop.value"
					:initial-depth="2"
					:label
					:base-path="pop.basePath"
				/>
			</div>
		</n-popover>
	</div>
</template>

<script setup lang="ts">
import type { DataTableColumns, DataTableSortState } from "naive-ui"
import type { VNodeChild } from "vue"
import type { ListField, PathPart, SortOrder, TableRow } from "./resultShape"
import { refDebounced, useClipboard, useEventListener } from "@vueuse/core"
import { NCheckbox, NDataTable, NInput, NPopover } from "naive-ui"
import { computed, h, nextTick, reactive, ref, toRaw, useTemplateRef, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { usePinnedColumn } from "@/components/socManagement/composables/usePinnedColumn"
import { collapseLabel, needsCollapse } from "./blockView"
import Breakable from "./Breakable.vue"
import DatastoreHiddenValue from "./DatastoreHiddenValue.vue"
import JsonTree from "./JsonTree.vue"
import { capNoteAt } from "./loopStop"
import { downloadText, exportFileName, ITEM_COLUMN, viewCsv, viewJson } from "./resultExport"
import {
	BY_INDEX,
	cellText,
	cellValue,
	columnsButtonLabel,
	countLabel,
	filterRows,
	formatCount,
	listCutFor,
	listCutText,
	listNoteText,
	noteForPath,
	queryMatcher,
	reportedTotal,
	resultCutOf,
	sortRows,
	tableCaption,
	tableModel,
	truncationNote,
	valueAt
} from "./resultShape"
import { DATASTORE_VALUE_HIDDEN, hiddenDatastoreValue, hiddenReasonText, isDatastoreEntryPath } from "./shuffleDatastore"
import { visibleText } from "./untrustedText"

const props = withDefaults(
	defineProps<{
	data: unknown
	fields: ListField[]
	/** The block's name: datapaths and file names start with it. */
	label: string
	nodeId: string
	/** The table's height cap: rows scroll inside it, and virtual scroll reaches every one. */
	frameHeight: string
	/** The selected list (its pathKey). */
	field?: string | null
	/** SB-10: `data` is a Shuffle datastore block's output: an item the server hid shows its tag (isDatastoreEntryPath). */
	datastoreEntries?: boolean
	/**
	 * The table's tools: the list's name, Columns, Search, Wrap, Compact rows, and the copies under it. The right pane
	 * keeps them closed until asked (ResultViewer's "Table tools"), so the rows start under the views, as on the board.
	 */
	tools?: boolean
}>(),
	{ tools: true }
)
const emit = defineEmits<{ (e: "update:field", key: string): void }>()

const INDEX_KEY = "__index"
/** The Index column: wide enough for its header beside the sort glyph, on one line. */
const INDEX_WIDTH = 78
const ITEM_KEY = "__item"
const VIRTUAL_ROWS = 200
const VIRTUAL_CELLS = 6000
const COL_LIST_STYLE = { maxHeight: "50vh", overflowY: "auto" } as const // rb-cap: scrolls inside; every column listed
const POP_STYLE = { maxWidth: "min(720px, 90vw)", maxHeight: "60vh", overflow: "auto" } as const // rb-cap: the popover scrolls inside

const box = useTemplateRef<HTMLElement>("box")
const popBody = useTemplateRef<HTMLElement>("popBody")
const pinFirst = usePinnedColumn(box, 560)
const { copy } = useClipboard({ legacy: true })

/** The block's own note that it cut a list (R46), or null. */
const note = computed(() => truncationNote(toRaw(props.data)))
/** The list picked, else the first: the same default whether or not the block cut a list. */
const active = computed<ListField | null>(() => props.fields.find(f => f.key === props.field) ?? props.fields[0] ?? null)
const model = computed(() => tableModel(active.value ? valueAt(toRaw(props.data), active.value.parts) : null))
/** The note for the list on screen; a for-each's note on `items` also covers its `results`, cut in step. */
const cut = computed(() => (active.value ? noteForPath(note.value, active.value.parts, toRaw(props.data)) : null))
/** R46's note replaces the D06 inference for the list it names: never two notes. */
// RB-7D: the per-run limit's note when the list shown is a for-each's results and its last row is one
// (named by its index, which the Index column shows whatever the sort; "last" stops being true once sorted)
const capNote = computed(() => (active.value ? capNoteAt(toRaw(props.data), active.value.parts) : null))
/** RB-29D: the list on screen was cut to the stored result's size limit (a for-each's `items`), beside D21's note. */
const sizeCutText = computed(() => {
	const c = resultCutOf(toRaw(props.data))
	const list = c && active.value ? listCutFor(c, active.value.parts) : null
	return list && c ? listCutText(list, c.limitText) : ""
})
// RB-29D: a size cut that names the list on screen says it too, so the D06 inference is left out (never two notes)
const reported = computed(() =>
	active.value && !cut.value && !sizeCutText.value ? reportedTotal(toRaw(props.data), active.value) : null
)
const cutText = computed(() => (cut.value && active.value ? listNoteText(cut.value, active.value.parts, active.value.count) : ""))
/** SB-10: whether the list on screen is a datastore listing's items, where the server's hidden entries sit. */
const entryList = computed(() => !!props.datastoreEntries && !!active.value && isDatastoreEntryPath([...active.value.parts, 0]))
/** A row of that list whose value the server hid, else null. */
function hiddenRow(row: TableRow) {
	return entryList.value && row.rec ? hiddenDatastoreValue(row.rec) : null
}
const hiddenCountInList = computed(() => (entryList.value ? model.value.rows.filter(r => hiddenRow(r) !== null).length : 0))
const hiddenNote = computed(() => {
	const n = hiddenCountInList.value
	if (!n) return ""
	return `${formatCount(n)} ${n === 1 ? "value" : "values"} hidden. ${hiddenReasonText(DATASTORE_VALUE_HIDDEN)}.`
})

const hidden = ref(new Set<string>())
const colFilter = ref("")
const search = ref("")
const searchApplied = refDebounced(search, 200)
const wrap = ref(true)
const compact = ref(false)
const sort = ref<{ key: string | null; order: SortOrder }>({ key: null, order: false })
/** Widths the analyst set, by column name (not position), so a width follows its column. */
const widths = reactive(new Map<string, number>())
const openCells = ref(new Set<string>())
const status = ref("")
const pop = reactive<{ show: boolean; x: number; y: number; value: unknown; basePath: PathPart[]; cell: string; label: string }>({
	show: false,
	x: 0,
	y: 0,
	value: null,
	basePath: [],
	cell: "",
	label: ""
})
const popLabel = computed(() => visibleText(pop.label))
let popTrigger: HTMLElement | null = null
let lastClosed = { cell: "", at: 0 }
let statusTimer: ReturnType<typeof setTimeout> | null = null

const visibleCols = computed(() => model.value.columns.filter(c => !hidden.value.has(c)))
const filteredCols = computed(() => {
	const m = queryMatcher(colFilter.value)
	return m ? model.value.columns.filter(c => m.test(visibleText(c))) : model.value.columns
})
/** Whether anything sits above the table: its tools, a choice of lists, or a note about the list on screen. */
const hasBar = computed(() => props.tools || props.fields.length > 1 || !!cutText.value || !!sizeCutText.value || !!hiddenNote.value)
/** A search or a hidden column narrows the table. */
const narrowed = computed(() => !!search.value || hidden.value.size > 0)
function showAll() {
	search.value = ""
	hidden.value = new Set()
}
/** Each column's key by its place in the union of keys, so no key name can collide with ours. */
const colKeys = computed(() => new Map(model.value.columns.map((c, i) => [c, `c${i}`])))
const colByKey = computed(() => new Map(model.value.columns.map((c, i) => [`c${i}`, c])))

/** A width that fits the header (its sort glyph too) and the first 50 cells, between 72 and 360 pixels. */
const initialWidths = computed(() => {
	const out = new Map<string, number>()
	const sample = model.value.rows.slice(0, 50) // rb-allow-slice: a width sample, every row is still shown
	const fit = (name: string, col: string | null) => {
		const head = visibleText(name).length * 7 + 56
		let longest = 0
		for (const r of sample) longest = Math.max(longest, Math.min(400, visibleText(cellText(cellValue(r, col))).length))
		return Math.min(360, Math.max(72, Math.round(head), Math.round(longest * 7.5 + 24)))
	}
	model.value.columns.forEach((c, i) => out.set(`c${i}`, fit(c, c)))
	if (model.value.itemColumn) out.set(ITEM_KEY, fit(ITEM_COLUMN, null))
	return out
})
/** A table column key ("c3", Index, the item column) as the name its width is kept under. */
function widthName(key: string): string {
	const col = colByKey.value.get(key)
	return col === undefined ? `#${key}` : `=${col}`
}
function widthOf(key: string): number {
	return widths.get(widthName(key)) ?? initialWidths.value.get(key) ?? 160
}

const matcher = computed(() => queryMatcher(searchApplied.value))
const viewRows = computed<TableRow[]>(() => {
	const rows = filterRows(model.value.rows, visibleCols.value, model.value.itemColumn, matcher.value)
	const { key, order } = sort.value
	if (!key || !order) return rows
	if (key === INDEX_KEY) return sortRows(rows, BY_INDEX, order)
	if (key === ITEM_KEY) return sortRows(rows, null, order)
	const col = colByKey.value.get(key)
	return col === undefined ? rows : sortRows(rows, col, order)
})
/** Whether the cap's row is on screen (a search may hide it). */
const capShown = computed(() => {
	const at = capNote.value?.index
	return at === undefined || viewRows.value.some(r => r.i === at)
})
const caption = computed(() =>
	tableCaption(viewRows.value.length, model.value.rows.length, visibleCols.value.length, model.value.columns.length)
)
const frameProps = computed(() => ({
	maxHeight: props.frameHeight, // rb-cap: rows scroll inside; virtual scroll reaches every row
	virtualScroll: viewRows.value.length > VIRTUAL_ROWS || viewRows.value.length * visibleCols.value.length > VIRTUAL_CELLS
}))
const scrollX = computed(() => {
	let sum = INDEX_WIDTH
	for (const c of visibleCols.value) sum += widthOf(colKeys.value.get(c) ?? "")
	if (model.value.itemColumn) sum += widthOf(ITEM_KEY)
	return sum + 64
})

watch(
	() => active.value?.key,
	() => {
		hidden.value = new Set()
		colFilter.value = ""
		sort.value = { key: null, order: false }
		openCells.value = new Set()
		widths.clear()
		closePop()
	}
)

function rowKey(row: TableRow): number {
	return row.i
}

function toggleColumn(c: string, shown: boolean) {
	const next = new Set(hidden.value)
	if (shown) next.delete(c)
	else next.add(c)
	hidden.value = next
}

function onSorter(state: DataTableSortState | DataTableSortState[] | null) {
	const s = Array.isArray(state) ? state[0] : state
	sort.value = s && s.order ? { key: String(s.columnKey), order: s.order } : { key: null, order: false }
}

function onResize(_width: number, limited: number, column: { key?: string | number }) {
	if (column.key !== undefined) widths.set(widthName(String(column.key)), limited)
}

function say(text: string) {
	status.value = text
	if (statusTimer) clearTimeout(statusTimer)
	statusTimer = setTimeout(() => {
		status.value = ""
	}, 2500)
}

function closePop(returnFocus = false) {
	if (pop.show) lastClosed = { cell: pop.cell, at: Date.now() }
	pop.show = false
	if (returnFocus) popTrigger?.focus()
}

async function openCell(e: MouseEvent, row: TableRow, col: string | null) {
	const cell = `${row.i}:${col ?? ITEM_KEY}`
	if (lastClosed.cell === cell && Date.now() - lastClosed.at < 300) return
	const el = e.currentTarget as HTMLElement
	const rect = el.getBoundingClientRect()
	popTrigger = el
	const parts = active.value?.parts ?? []
	pop.value = cellValue(row, col)
	pop.basePath = col === null ? [...parts, row.i] : [...parts, row.i, col]
	pop.cell = cell
	pop.label = `${active.value?.label ?? "list"} ${row.i} · ${col ?? ITEM_COLUMN}`
	pop.x = rect.left
	pop.y = rect.bottom
	pop.show = true
	// Move focus into the popover, so its toggles and Copy buttons are reachable from the keyboard.
	await nextTick()
	await nextTick()
	popBody.value?.querySelector<HTMLElement>("button, [tabindex]:not([tabindex='-1'])")?.focus()
}

// Capture phase: Escape closes the popover and goes no further, so it never also closes the full
// view's modal (naive-ui closes a modal on an Escape that reaches the window).
useEventListener(
	document,
	"keydown",
	(e: KeyboardEvent) => {
		if (e.key === "Escape" && pop.show) {
			e.stopPropagation()
			closePop(true)
		}
	},
	{ capture: true }
)

function toggleCell(key: string) {
	const next = new Set(openCells.value)
	if (next.has(key)) next.delete(key)
	else next.add(key)
	openCells.value = next
}

function renderCell(row: TableRow, col: string | null): VNodeChild {
	const v = cellValue(row, col)
	if (v === undefined) return null
	// SB-10: a Shuffle datastore item the server hid shows the tag and size, never its marker (the reason: above the table)
	if (col === "value") {
		const hid = hiddenRow(row)
		if (hid) return h(DatastoreHiddenValue, { reason: hid.reason, sizeText: hid.sizeText, compact: true })
	}
	if (v === "") return h("span", { class: "rt-muted" }, "\"\"")
	if (v === null) return h("span", { class: "rt-null" }, "null")
	if (typeof v === "object") {
		return h(
			"button",
			{
				type: "button",
				class: "rt-chip",
				"aria-haspopup": "dialog",
				"aria-expanded": String(pop.show && pop.cell === `${row.i}:${col ?? ITEM_KEY}`),
				onClick: (e: MouseEvent) => void openCell(e, row, col)
			},
			countLabel(v)
		)
	}
	const text = visibleText(cellText(v))
	if (!needsCollapse(text)) return h("span", { class: "rt-text" }, text)
	const key = `${row.i}:${col ?? ITEM_KEY}`
	const open = openCells.value.has(key)
	return h("div", { class: "rt-long" }, [
		h("span", { class: ["rt-text", { "rt-clamp": !open }] }, text),
		h("button", { type: "button", class: "rt-more", "aria-expanded": String(open), onClick: () => toggleCell(key) }, open ? "Show less" : collapseLabel(text))
	])
}

function sortOrderOf(key: string): SortOrder {
	return sort.value.key === key ? sort.value.order : false
}

const columns = computed<DataTableColumns<TableRow>>(() => {
	void openCells.value
	const out: DataTableColumns<TableRow> = [
		{
			key: INDEX_KEY,
			title: "Index",
			width: INDEX_WIDTH,
			fixed: "left",
			sorter: true,
			sortOrder: sortOrderOf(INDEX_KEY),
			render: row => h("span", { class: "rt-idx" }, String(row.i))
		}
	]
	visibleCols.value.forEach((name, i) => {
		const key = colKeys.value.get(name) ?? name
		out.push({
			key,
			title: () => h(Breakable, { text: name, mono: true }),
			width: widthOf(key),
			minWidth: 72,
			resizable: true,
			sorter: true,
			sortOrder: sortOrderOf(key),
			fixed: i === 0 && pinFirst.value ? "left" : undefined,
			render: row => renderCell(row, name)
		})
	})
	if (model.value.itemColumn) {
		out.push({
			key: ITEM_KEY,
			title: () => h("span", { class: "rt-item-head", title: "This item is not an object" }, ITEM_COLUMN),
			width: widthOf(ITEM_KEY),
			minWidth: 72,
			resizable: true,
			sorter: true,
			sortOrder: sortOrderOf(ITEM_KEY),
			render: row => renderCell(row, null)
		})
	}
	return out
})

function exportText(kind: "csv" | "json"): string {
	return kind === "csv" ? viewCsv(model.value, viewRows.value, visibleCols.value) : viewJson(model.value, viewRows.value, visibleCols.value)
}

function rowsWord(n: number): string {
	return `${formatCount(n)} ${n === 1 ? "row" : "rows"}`
}

async function copyAs(kind: "csv" | "json") {
	try {
		await copy(exportText(kind))
		say(`Copied ${rowsWord(viewRows.value.length)} as ${kind.toUpperCase()}`)
	} catch {
		say("Couldn't copy, use Download")
	}
}

function downloadAs(kind: "csv" | "json") {
	const name = exportFileName(props.label || props.nodeId, active.value?.label ?? "list", kind)
	downloadText(exportText(kind), name, kind === "csv" ? "text/csv;charset=utf-8" : "application/json")
	say(`Downloaded ${rowsWord(viewRows.value.length)} as ${kind.toUpperCase()}`)
}

// The result's tab row holds "CSV" (ResultViewer): it downloads the rows on screen through this handle.
defineExpose({ downloadAs })
</script>

<style scoped lang="scss">
/* The board's table: a flush list under its tools. The tools and the foot keep the pane's 12px gutter; the rows run
   edge to edge (a 30px head in the header tint, 34px rows on hairlines, mono 12px cells). */
.rb-rt {
	display: flex;
	flex-direction: column;
	min-width: 0;
	font-size: 12px;
	color: var(--rb-fg);
}
.rt-bar {
	display: flex;
	flex-direction: column;
	gap: 8px;
	padding: 10px 12px;
}
.rt-fields {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
}
.rt-field {
	flex-wrap: wrap;
	max-width: 100%;
	font-family: var(--rb-mono);
	overflow-wrap: anywhere;
}
.rt-field-count {
	font-variant-numeric: tabular-nums;
	color: var(--rb-fg-2);
}
.rt-toolbar {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
}
.rt-search {
	flex: 1 1 140px;
	min-width: 120px;
	--n-height: 28px !important;
	--n-border-radius: var(--rb-r) !important;
	--n-color: var(--rb-fill) !important;
	--n-color-focus: var(--rb-fill) !important;
	--n-border: 1px solid transparent !important;
	--n-border-hover: 1px solid transparent !important;
	--n-border-focus: 1px solid var(--primary-color) !important;
	--n-box-shadow-focus: none !important;
	--n-font-size: 13px !important;
}
.rt-cols {
	display: flex;
	flex-direction: column;
	gap: 8px;
	min-width: 240px;
}
.rt-cols-actions {
	display: flex;
	gap: 6px;
}
.rt-cols-list {
	display: flex;
	flex-direction: column;
	gap: 4px;
}
.rt-col-name {
	font-family: var(--rb-mono);
	overflow-wrap: anywhere;
}
.rt-cut {
	margin: 0;
	padding: 4px 8px;
	border-left: 3px solid var(--warning-color);
	border-radius: var(--rb-rs);
	background: color-mix(in srgb, var(--warning-color) 9%, transparent);
	color: var(--rb-ink-warning);
	font-size: 12px;
	font-weight: 600;
	font-variant-numeric: tabular-nums;
	overflow-wrap: anywhere;
}
.rt-hidden-note {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	margin: 0;
	padding: 4px 8px;
	border-left: 3px solid var(--rb-line);
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	color: var(--rb-fg-2);
	font-size: 12px;
	overflow-wrap: anywhere;
	> :first-child {
		flex-shrink: 0;
		margin-top: 2px;
	}
}
.rt-bar + .rt-table {
	border-top: 1px solid var(--rb-hair);
}
.rt-table {
	min-width: 0;
	font-size: 12px;
	--n-font-size: 12px !important;
	--n-line-height: 1.45 !important;
	--n-border-color: var(--rb-hair) !important;
	--n-border-radius: 0 !important;
	--n-th-color: color-mix(in srgb, var(--rb-fg) 2.5%, var(--rb-pane)) !important;
	--n-th-color-hover: color-mix(in srgb, var(--rb-fg) 6%, var(--rb-pane)) !important;
	--n-th-color-sorting: color-mix(in srgb, var(--rb-fg) 6%, var(--rb-pane)) !important;
	--n-th-text-color: var(--rb-fg-2) !important;
	--n-th-font-weight: 600 !important;
	--n-th-padding: 6px 12px !important;
	--n-td-color: var(--rb-pane) !important;
	--n-td-color-hover: color-mix(in srgb, var(--rb-fg) 4%, var(--rb-pane)) !important;
	--n-td-color-sorting: var(--rb-pane) !important;
	--n-td-text-color: var(--rb-fg) !important;
	--n-td-padding: 8px 12px !important;
	--n-merged-th-color: var(--n-th-color) !important;
	--n-merged-td-color: var(--n-td-color) !important;
	:deep(.n-data-table-th) {
		font-size: 11px;
	}
	/* rows are separated by hairlines only (the board's list); a column's edge shows in the head, where it is resized */
	:deep(.n-data-table-td) {
		border-right-color: transparent;
	}
}
.rt-compact .rt-table {
	--n-td-padding: 4px 12px !important;
}
.rt-foot {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px 8px;
	padding: 8px 12px;
	font-size: 12px;
}
.rt-caption {
	font-weight: 600;
	font-variant-numeric: tabular-nums;
}
.rt-note,
.rt-status,
.rt-muted {
	color: var(--rb-fg-2);
}
.rt-foot-actions {
	display: inline-flex;
	flex-wrap: wrap;
	gap: 2px;
}
.rt-pop-body {
	min-width: 280px;
}
.rb-rt :deep(.rt-text) {
	display: block;
	font-family: var(--rb-mono);
	white-space: pre-wrap;
	overflow-wrap: anywhere;
}
.rb-rt.rt-nowrap :deep(.rt-text) {
	white-space: pre;
	overflow-wrap: normal;
	overflow-x: auto;
}
.rb-rt :deep(.rt-idx) {
	font-family: var(--rb-mono);
	font-variant-numeric: tabular-nums;
	color: var(--rb-fg-2);
}
.rb-rt :deep(.rt-muted) {
	font-family: var(--rb-mono);
	color: var(--rb-fg-2);
}
.rb-rt :deep(.rt-null) {
	font-family: var(--rb-mono);
	font-style: italic;
	color: var(--rb-fg-2);
}
.rb-rt :deep(.rt-item-head) {
	font-style: italic;
}
.rb-rt :deep(.rt-chip) {
	padding: 1px 7px;
	border: 1px solid transparent;
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	color: var(--rb-fg-2);
	font-family: var(--rb-mono);
	font-size: 11px;
	line-height: 1.45;
	cursor: pointer;
	&:hover {
		border-color: var(--primary-color);
		color: var(--rb-ink-primary);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}
}
.rb-rt :deep(.rt-long) {
	display: flex;
	flex-direction: column;
	align-items: flex-start;
	min-width: 0;
}
.rb-rt :deep(.rt-clamp) {
	max-height: calc(4 * 1.45em); /* rb-clamp: show-more */
	overflow: hidden; /* rb-clamp: show-more */
	mask-image: linear-gradient(to bottom, #000 70%, transparent);
}
.rb-rt :deep(.rt-more) {
	margin-top: 2px;
	padding: 0;
	border: none;
	background: transparent;
	color: var(--rb-ink-primary);
	font-family: var(--font-family);
	font-size: 11px;
	font-weight: 600;
	cursor: pointer;
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}
}
</style>
