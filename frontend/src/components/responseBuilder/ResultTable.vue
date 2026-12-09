<template>
	<div ref="box" class="rb-rt" :class="{ 'rt-nowrap': !wrap }">
		<div class="rt-fields" role="group" aria-label="Lists in this result">
			<button
				v-for="f in fields"
				:key="f.key"
				type="button"
				class="rt-field"
				:class="{ active: f.key === active?.key }"
				:aria-pressed="f.key === active?.key ? 'true' : 'false'"
				@click="emit('update:field', f.key)"
			>
				<span class="rt-field-name">{{ visibleText(f.label) }}</span>
				<span class="rt-field-count">({{ formatCount(f.count) }})</span>
			</button>
		</div>

		<div class="rt-toolbar">
			<n-popover trigger="click" placement="bottom-start" class="rb-scope rt-cols-pop">
				<template #trigger>
					<n-button size="small" secondary>{{ columnsButtonLabel(visibleCols.length, model.columns.length) }}</n-button>
				</template>
				<div class="rt-cols">
					<div class="rt-cols-actions">
						<n-button size="tiny" secondary @click="hidden = new Set()">All</n-button>
						<n-button size="tiny" secondary @click="hidden = new Set(model.columns)">None</n-button>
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
			<n-input v-model:value="search" size="small" clearable placeholder="Search rows" class="rt-search" />
			<label class="rt-switch">
				<n-switch v-model:value="wrap" size="small" />
				<span>Wrap</span>
			</label>
			<label class="rt-switch">
				<n-switch v-model:value="compact" size="small" />
				<span>Compact rows</span>
			</label>
		</div>

		<p v-if="cutText" class="rt-cut" role="note">{{ cutText }}</p>
		<p v-if="sizeCutText" class="rt-cut" role="note" data-test="rt-size-cut">{{ sizeCutText }}</p>
		<!-- SB-10: the server's reason, said once for every hidden value of this list (each cell shows its tag and size) -->
		<p v-if="hiddenNote" class="rt-hidden-note" role="note" data-test="rt-hidden-note">
			<Icon name="carbon:view-off" :size="12" />
			<span>{{ hiddenNote }}</span>
		</p>

		<n-data-table
			v-bind="frameProps"
			class="rt-table"
			:columns
			:data="viewRows"
			:row-key
			:single-line="false"
			:scroll-x
			:size="compact ? 'small' : 'medium'"
			:min-row-height="compact ? 28 : 36"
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
			<span class="rt-foot-actions">
				<n-button size="tiny" secondary @click="copyAs('csv')">Copy CSV</n-button>
				<n-button size="tiny" secondary @click="downloadAs('csv')">Download CSV</n-button>
				<n-button size="tiny" secondary @click="copyAs('json')">Copy JSON</n-button>
				<n-button size="tiny" secondary @click="downloadAs('json')">Download JSON</n-button>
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
import { NButton, NCheckbox, NDataTable, NInput, NPopover, NSwitch } from "naive-ui"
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

const props = defineProps<{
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
}>()
const emit = defineEmits<{ (e: "update:field", key: string): void }>()

const INDEX_KEY = "__index"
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
/** Each column's key by its place in the union of keys, so no key name can collide with ours. */
const colKeys = computed(() => new Map(model.value.columns.map((c, i) => [c, `c${i}`])))
const colByKey = computed(() => new Map(model.value.columns.map((c, i) => [`c${i}`, c])))

/** A width that fits the header and the first 50 cells, between 120 and 360 pixels. */
const initialWidths = computed(() => {
	const out = new Map<string, number>()
	const sample = model.value.rows.slice(0, 50) // rb-allow-slice: a width sample, every row is still shown
	const fit = (name: string, col: string | null) => {
		let longest = visibleText(name).length
		for (const r of sample) longest = Math.max(longest, Math.min(400, visibleText(cellText(cellValue(r, col))).length))
		return Math.min(360, Math.max(120, Math.round(longest * 7.5 + 24)))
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
	let sum = 64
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
			width: 64,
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
			minWidth: 80,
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
			minWidth: 80,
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
</script>

<style scoped lang="scss">
.rb-rt {
	display: flex;
	flex-direction: column;
	gap: 8px;
	min-width: 0;
	font-size: 12px;
	color: var(--rb-fg);
}
.rt-fields {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
}
.rt-field {
	display: inline-flex;
	flex-wrap: wrap;
	gap: 4px;
	padding: 3px 10px;
	border: 1px solid var(--rb-line);
	border-radius: 999px;
	background: var(--rb-surface);
	color: var(--rb-fg);
	font-family: var(--rb-mono);
	font-size: 12px;
	overflow-wrap: anywhere;
	cursor: pointer;
	&.active {
		border-color: var(--primary-color);
		background: color-mix(in srgb, var(--primary-color) var(--rb-tint), var(--rb-surface));
		color: var(--rb-ink-primary);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}
}
.rt-field-count {
	font-variant-numeric: tabular-nums;
	color: var(--rb-fg-2);
}
.rt-toolbar {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
}
.rt-search {
	flex: 1 1 200px;
	min-width: 160px;
}
.rt-switch {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	font-size: 12px;
	color: var(--rb-fg-2);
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
	border-radius: 4px;
	background: color-mix(in srgb, var(--warning-color) var(--rb-tint), var(--rb-surface));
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
	border-radius: 4px;
	background: var(--rb-sunken);
	color: var(--rb-fg-2);
	font-size: 12px;
	overflow-wrap: anywhere;
	> :first-child {
		flex-shrink: 0;
		margin-top: 2px;
	}
}
.rt-table {
	min-width: 0;
	font-size: 12px;
}
.rt-foot {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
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
	gap: 6px;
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
	padding: 0 8px;
	border: 1px solid var(--rb-line);
	border-radius: 999px;
	background: var(--rb-sunken);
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
