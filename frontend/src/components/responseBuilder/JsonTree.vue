<script lang="ts">
// A block result as a JSON tree (SOAR_BUILDER_DESIGN.md sections 6.1 and 7.6). Children are built only
// when their container is open, containers past 200 items page behind "Show next" / "Show all", and
// every key and value is a text node made by the render function (hidden characters as ⟨U+XXXX⟩
// markers, never markup). Variants: "json" (the JSON tab, with its toolbar), "summary" (top-level
// keys as rows, long strings behind "Show all") and "inline" (a nested table cell's popover).
// SB-10: a `value` beside its record's own `value_redacted: true` (a Shuffle datastore entry the server hid) shows the
// "Value hidden" tag, its size and the server's reason in place of the marker, with no "Copy value".
import type { PropType, VNode } from "vue"
import type { Matcher, PathPart, SearchMatch } from "./resultShape"
import type { HiddenDatastoreValue } from "./shuffleDatastore"
import type { TruncatedNote } from "@/types/playbooks.d"
import { useClipboard } from "@vueuse/core"
import { computed, defineComponent, h, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, toRaw, watch } from "vue"
import { collapseLabel, needsCollapse } from "./blockView"
import DatastoreHiddenValue from "./DatastoreHiddenValue.vue"
import { downloadText, exportFileName } from "./resultExport"
import {
	ancestorKeys,
	countLabel,
	formatCount,
	isReachable,
	isRecord,
	keyText,
	listCutFor,
	listCutText,
	listNoteText,
	noteForPath,
	PAGE_SIZE,
	pageToInclude,
	pathKey,
	pretty,
	qualifiedDatapath,
	queryMatcher,
	resultCutOf,
	searchMatches
} from "./resultShape"
import { hiddenDatastoreValue, isDatastoreEntryPath } from "./shuffleDatastore"
import { keyNeedsQuotes, quotedText, visibleText } from "./untrustedText"

type Variant = "json" | "summary" | "inline"

const SEARCH_DEBOUNCE_MS = 200
const STATUS_MS = 2000

export default defineComponent({
	name: "JsonTree",
	props: {
		data: { type: null as unknown as PropType<unknown>, required: false },
		/** The datapath prefix: the block's name. */
		label: { type: String, default: "" },
		/** Where `data` sits in the block's output, for "Copy datapath" from a nested cell. */
		basePath: { type: Array as PropType<PathPart[]>, default: () => [] },
		variant: { type: String as PropType<Variant>, default: "json" },
		/** Containers above this depth start open. */
		initialDepth: { type: Number, default: 1 },
		/** A search to apply now (the hidden-characters banner's Find). */
		query: { type: String, default: "" },
		fileName: { type: String, default: "" },
		/** Lists the Table tab shows (pathKeys): the summary offers "Open as table" on them. */
		tableKeys: { type: Array as PropType<string[]>, default: () => [] },
		/** The block's own note that it cut a list (R46): shown beside the top-level list it names, summary variant only. */
		truncation: { type: Object as PropType<TruncatedNote | null>, default: null },
		/**
		 * SB-10: `data` is a Shuffle datastore block's output (or one for-each row's, under `basePath`): a `value` the
		 * server hid shows its tag, only where the server puts an entry (isDatastoreEntryPath). Off for every other block,
		 * so no other output can show a CoPilot "Value hidden" tag.
		 */
		datastoreEntries: { type: Boolean, default: false },
		/** The host already offers "Copy" for the whole result (the result pane's footer): the JSON toolbar leaves it out. */
		noCopyAll: { type: Boolean, default: false }
	},
	emits: ["open-table"],
	setup(props, { emit }) {
		const raw = computed(() => toRaw(props.data))
		// RB-29D: the result's own size cut, said beside the list it names (a for-each's `items`)
		const sizeCut = computed(() => resultCutOf(raw.value))
		const mode = ref<{ all: boolean; depth: number }>({ all: false, depth: props.initialDepth })
		const overrides = shallowRef(new Map<string, boolean>())
		const pages = shallowRef(new Map<string, number>())
		const openStrings = shallowRef(new Set<string>())
		const wrap = ref(true)
		const q = ref("")
		const applied = ref("")
		const matcher = computed<Matcher | null>(() => queryMatcher(applied.value))
		const matches = computed<SearchMatch[]>(() => (matcher.value ? searchMatches(raw.value, matcher.value) : []))
		const current = ref(0)
		const currentKey = computed(() => {
			const m = matches.value[current.value]
			return m ? pathKey(m.parts) : null
		})
		const status = ref("")
		const rootEl = ref<HTMLElement | null>(null)
		// The search box is uncontrolled: the tree's render never reads what is being typed, so a
		// keystroke re-renders nothing until the search applies.
		const searchEl = ref<HTMLInputElement | null>(null)
		const tableKeySet = computed(() => new Set(props.tableKeys))
		const { copy } = useClipboard({ legacy: true })
		let searchTimer: ReturnType<typeof setTimeout> | null = null
		let statusTimer: ReturnType<typeof setTimeout> | null = null

		function isOpen(key: string, depth: number): boolean {
			if (props.variant === "summary" && key === "[]") return true
			const o = overrides.value.get(key)
			if (o !== undefined) return o
			return mode.value.all || depth < mode.value.depth
		}

		function setOpen(key: string, open: boolean) {
			const next = new Map(overrides.value)
			next.set(key, open)
			overrides.value = next
		}

		function shownOf(key: string, n: number): number {
			return Math.min(n, pages.value.get(key) ?? PAGE_SIZE)
		}

		function setShown(key: string, n: number) {
			const next = new Map(pages.value)
			next.set(key, n)
			pages.value = next
		}

		function say(text: string) {
			status.value = text
			if (statusTimer) clearTimeout(statusTimer)
			statusTimer = setTimeout(() => {
				status.value = ""
			}, STATUS_MS)
		}

		async function copyText(text: string, done: string) {
			try {
				await copy(text)
				say(done)
			} catch {
				say("Couldn't copy, use Download")
			}
		}

		function copyValue(value: unknown) {
			void copyText(typeof value === "string" ? value : pretty(value), "Copied value")
		}

		function copyDatapath(parts: PathPart[]) {
			const full = [...props.basePath, ...parts]
			const note = isReachable(full) ? "" : ". The engine can't follow a key containing '.'"
			void copyText(qualifiedDatapath(props.label, full), `Copied datapath${note}`)
		}

		function reveal(i: number) {
			const m = matches.value[i]
			if (!m) return
			const keys = ancestorKeys(m.parts)
			const open = new Map(overrides.value)
			const shown = new Map(pages.value)
			keys.forEach((k, depth) => {
				open.set(k, true)
				shown.set(k, Math.max(shown.get(k) ?? PAGE_SIZE, pageToInclude(m.positions[depth] ?? 0)))
			})
			overrides.value = open
			pages.value = shown
			const target = pathKey(m.parts)
			void nextTick(() => {
				const rows = rootEl.value?.querySelectorAll<HTMLElement>("[data-path]") ?? []
				for (const el of rows) {
					if (el.dataset.path === target) {
						el.scrollIntoView?.({ block: "nearest" })
						break
					}
				}
			})
		}

		function step(by: number) {
			const n = matches.value.length
			if (!n) return
			current.value = (current.value + by + n) % n
			reveal(current.value)
		}

		function applyNow(text: string) {
			if (searchTimer) clearTimeout(searchTimer)
			q.value = text
			applied.value = text
			if (searchEl.value && searchEl.value.value !== text) searchEl.value.value = text
		}

		function onSearchInput(text: string) {
			q.value = text
			if (searchTimer) clearTimeout(searchTimer)
			searchTimer = setTimeout(() => {
				applied.value = q.value
			}, SEARCH_DEBOUNCE_MS)
		}

		watch(
			() => props.query,
			v => applyNow(v ?? ""),
			{ immediate: true }
		)
		// Immediate, so a tree mounted with a search already applied (Find, then a re-run) opens the
		// way to its first match too.
		watch(
			matches,
			() => {
				current.value = 0
				reveal(0)
			},
			{ immediate: true }
		)
		onMounted(() => {
			if (searchEl.value) searchEl.value.value = q.value
		})
		onBeforeUnmount(() => {
			if (searchTimer) clearTimeout(searchTimer)
			if (statusTimer) clearTimeout(statusTimer)
		})

		// --- rendering ----------------------------------------------------------------------------

		function highlighted(text: string): (VNode | string)[] {
			const m = matcher.value
			if (!m) return [text]
			return m.segments(text).map(s => (s.hit ? h("mark", { class: "jt-hit" }, s.text) : s.text))
		}

		function scalarNode(value: unknown, key: string): VNode {
			if (value === null || value === undefined) return h("span", { class: "jt-val jt-null" }, value === null ? "null" : "undefined")
			if (typeof value === "string") {
				if (props.variant === "summary") {
					if (value === "") return h("span", { class: "jt-val jt-empty" }, "(empty string)")
					const text = visibleText(value)
					if (needsCollapse(text)) {
						const open = openStrings.value.has(key)
						return h("span", { class: "jt-long" }, [
							h("span", { class: ["jt-val jt-str", { "jt-clamp": !open }] }, highlighted(text)),
							h(
								"button",
								{
									type: "button",
									class: "jt-more",
									"aria-expanded": String(open),
									onClick: () => {
										const next = new Set(openStrings.value)
										if (open) next.delete(key)
										else next.add(key)
										openStrings.value = next
									}
								},
								open ? "Show less" : collapseLabel(text)
							)
						])
					}
					return h("span", { class: "jt-val jt-str" }, highlighted(text))
				}
				// Escaped and quoted, so a value's own quote or line break can never fake another key.
				return h("span", { class: "jt-val jt-str" }, highlighted(quotedText(value)))
			}
			const cls = typeof value === "number" || typeof value === "bigint" || typeof value === "boolean" ? "jt-num" : "jt-str"
			return h("span", { class: ["jt-val", cls] }, highlighted(visibleText(String(value))))
		}

		/**
		 * SB-10: the `value` of a datastore entry the server hid (the entry at `parentParts` of a datastore block's
		 * output, carrying the server's flag and marker), else null.
		 */
		function hiddenOf(parent: unknown, name: PathPart, parentParts: PathPart[]): HiddenDatastoreValue | null {
			if (!props.datastoreEntries || name !== "value") return null
			return isDatastoreEntryPath([...props.basePath, ...parentParts]) ? hiddenDatastoreValue(parent) : null
		}

		/** A hidden value has no "Copy value": only its marker reached the browser. */
		function actionButtons(parts: PathPart[], value: unknown, key: string, hidden = false): VNode {
			const buttons: VNode[] = []
			if (!hidden) buttons.push(h("button", { type: "button", class: "jt-act", onClick: () => copyValue(value) }, "Copy value"))
			buttons.push(h("button", { type: "button", class: "jt-act", onClick: () => copyDatapath(parts) }, "Copy datapath"))
			if (props.variant === "summary" && Array.isArray(value) && tableKeySet.value.has(key)) {
				buttons.push(
					h(
						"button",
						{ type: "button", class: "jt-act jt-act-table", onClick: () => emit("open-table", key) },
						`Open as table (${formatCount(value.length)} rows)`
					)
				)
			}
			return h("span", { class: "jt-actions" }, buttons)
		}

		function moreButtons(key: string, shown: number, n: number): VNode | null {
			if (shown >= n) return null
			const rest = n - shown
			return h("div", { class: "jt-page" }, [
				h(
					"button",
					{ type: "button", class: "jt-page-btn", onClick: () => setShown(key, shown + PAGE_SIZE) },
					`Show next ${formatCount(Math.min(PAGE_SIZE, rest))} (of ${formatCount(n)})`
				),
				h("button", { type: "button", class: "jt-page-btn", onClick: () => setShown(key, n) }, `Show all ${formatCount(n)}`)
			])
		}

		function childGroup(value: unknown, parts: PathPart[], depth: number): VNode {
			const key = pathKey(parts)
			const rows: VNode[] = []
			if (Array.isArray(value)) {
				const n = value.length
				const shown = shownOf(key, n)
				for (let i = 0; i < shown; i++) rows.push(...entry(i, value[i], [...parts, i], depth + 1))
				const more = moreButtons(key, shown, n)
				if (more) rows.push(more)
			} else if (isRecord(value)) {
				const keys = Object.keys(value)
				const shown = shownOf(key, keys.length)
				for (let i = 0; i < shown; i++) rows.push(...entry(keys[i], value[keys[i]], [...parts, keys[i]], depth + 1, undefined, hiddenOf(value, keys[i], parts)))
				const more = moreButtons(key, shown, keys.length)
				if (more) rows.push(more)
			}
			return h("div", { class: "jt-children", role: "group" }, rows)
		}

		/**
		 * One row and, when it is an open container, its children. `name` null: the root (no key). `hidden`: a datastore
		 * value the server hid (SB-10), shown as its tag in place of the scalar.
		 */
		function entry(
			name: PathPart | null,
			value: unknown,
			parts: PathPart[],
			depth: number,
			label?: string,
			hidden: HiddenDatastoreValue | null = null
		): VNode[] {
			const key = pathKey(parts)
			const container = Array.isArray(value) || isRecord(value)
			const size = Array.isArray(value) ? value.length : isRecord(value) ? Object.keys(value).length : 0
			const open = container && size > 0 && isOpen(key, depth)
			const where = parts.length ? parts.map(String).join(".") : "output"
			const cells: (VNode | string)[] = []
			if (container && size > 0) {
				cells.push(
					h(
						"button",
						{
							type: "button",
							class: "jt-toggle",
							"aria-expanded": String(open),
							"aria-label": `${open ? "Collapse" : "Expand"} ${visibleText(where)}`,
							onClick: () => setOpen(key, !open)
						},
						open ? "▾" : "▸"
					)
				)
			} else {
				cells.push(h("span", { class: "jt-spacer", "aria-hidden": "true" }))
			}
			if (label !== undefined) {
				cells.push(h("span", { class: "jt-key jt-key-label" }, label), h("span", { class: "jt-colon" }, ": "))
			} else if (name !== null) {
				const text = typeof name === "string" && keyNeedsQuotes(name) ? quotedText(name) : visibleText(keyText(name))
				cells.push(
					h("span", { class: ["jt-key", { "jt-index": typeof name === "number" }] }, typeof name === "number" ? text : highlighted(text)),
					h("span", { class: "jt-colon" }, ": ")
				)
			}
			if (container) {
				cells.push(
					size > 0
						? h("button", { type: "button", class: "jt-chip", "aria-expanded": String(open), onClick: () => setOpen(key, !open) }, countLabel(value))
						: h("span", { class: "jt-chip jt-chip-empty" }, countLabel(value))
				)
			} else {
				cells.push(hidden ? h(DatastoreHiddenValue, { reason: hidden.reason, sizeText: hidden.sizeText }) : scalarNode(value, key))
			}
			if (props.variant === "summary" && Array.isArray(value)) {
				// A for-each's note on `items` also covers its `results`, cut in step.
				const cut = noteForPath(props.truncation, parts, raw.value)
				if (cut) cells.push(h("span", { class: "jt-cut", role: "note" }, listNoteText(cut, parts, value.length)))
				const size = listCutFor(sizeCut.value, parts)
				if (size) {
					cells.push(h("span", { class: "jt-cut", role: "note", "data-test": "jt-size-cut" }, listCutText(size, sizeCut.value?.limitText ?? "")))
				}
			}
			cells.push(actionButtons(parts, value, key, !!hidden && !container))
			const row = h("div", { class: ["jt-row", { "jt-current": currentKey.value === key }], "data-path": key }, cells)
			return open ? [row, childGroup(value, parts, depth)] : [row]
		}

		function toolbar(): VNode {
			const n = matches.value.length
			const countText = applied.value.trim() ? (n ? `${formatCount(current.value + 1)} of ${formatCount(n)} matches` : "No matches") : ""
			const level = (d: number) =>
				h(
					"button",
					{
						type: "button",
						class: "jt-tool",
						"aria-label": `Collapse to level ${d}`,
						onClick: () => {
							mode.value = { all: false, depth: d }
							overrides.value = new Map()
						}
					},
					String(d)
				)
			return h("div", { class: "jt-toolbar" }, [
				h(
					"button",
					{
						type: "button",
						class: "jt-tool",
						onClick: () => {
							mode.value = { all: true, depth: mode.value.depth }
							overrides.value = new Map()
						}
					},
					"Expand all"
				),
				h("span", { class: "jt-tool-group" }, [h("span", { class: "jt-tool-label" }, "Collapse to"), level(1), level(2), level(3)]),
				h(
					"button",
					{ type: "button", class: "jt-tool", "aria-pressed": String(wrap.value), onClick: () => (wrap.value = !wrap.value) },
					wrap.value ? "Wrap: on" : "Wrap: off"
				),
				h("span", { class: "jt-search" }, [
					h("input", {
						type: "search",
						class: "jt-search-input",
						placeholder: "Search keys and values",
						"aria-label": "Search keys and values",
						ref: searchEl,
						onInput: (e: Event) => onSearchInput((e.target as HTMLInputElement).value),
						onKeydown: (e: KeyboardEvent) => {
							if (e.key === "Enter") {
								e.preventDefault()
								if (applied.value !== q.value) applyNow(q.value)
								else step(e.shiftKey ? -1 : 1)
							} else if (e.key === "Escape" && (q.value || applied.value)) {
								// Clearing the search is all this Escape does: it never reaches the full
								// view's modal, which would close on it.
								e.stopPropagation()
								applyNow("")
							}
						}
					}),
					h("span", { class: "jt-count" }, countText),
					h("button", { type: "button", class: "jt-tool", "aria-label": "Previous match", disabled: !n, onClick: () => step(-1) }, "↑"),
					h("button", { type: "button", class: "jt-tool", "aria-label": "Next match", disabled: !n, onClick: () => step(1) }, "↓")
				]),
				props.noCopyAll
					? null
					: h("button", { type: "button", class: "jt-tool", onClick: () => void copyText(pretty(raw.value), "Copied the whole result") }, "Copy all"),
				h(
					"button",
					{
						type: "button",
						class: "jt-tool",
						onClick: () => downloadText(pretty(raw.value), props.fileName || exportFileName(props.label, "result", "json"), "application/json")
					},
					"Download .json"
				)
			])
		}

		// Its own component, so a "Copied" message re-renders this line and not the whole tree.
		const StatusLine = defineComponent({
			name: "JsonTreeStatus",
			setup: () => () => h("div", { class: "jt-status", role: "status", "aria-live": "polite" }, status.value)
		})

		return () => {
			const value = raw.value
			const body: VNode[] = []
			if (props.variant === "summary" && isRecord(value)) {
				const keys = Object.keys(value)
				const shown = shownOf("[]", keys.length)
				for (let i = 0; i < shown; i++) body.push(...entry(keys[i], value[keys[i]], [keys[i]], 1, undefined, hiddenOf(value, keys[i], [])))
				const more = moreButtons("[]", shown, keys.length)
				if (more) body.push(more)
			} else if (props.variant === "summary") {
				body.push(...entry(null, value, [], 0, "(output)"))
			} else {
				body.push(...entry(null, value, [], 0))
			}
			const children: VNode[] = []
			if (props.variant === "json") children.push(toolbar())
			children.push(h(StatusLine))
			children.push(h("div", { class: "jt-body" }, body))
			return h("div", { ref: rootEl, class: ["jt", `jt-${props.variant}`, { "jt-nowrap": !wrap.value }] }, children)
		}
	}
})
</script>

<style scoped lang="scss">
.jt {
	display: flex;
	flex-direction: column;
	gap: 6px;
	min-width: 0;
	font-size: 12px;
	color: var(--rb-fg);
}
.jt-toolbar {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
}
.jt-tool-group,
.jt-search {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px;
}
.jt-search {
	flex: 1 1 200px;
	min-width: 0;
}
.jt-tool-label,
.jt-count {
	font-size: 11px;
	color: var(--rb-fg-2);
	font-variant-numeric: tabular-nums;
}
/* the Console's small button (console.scss .rbc-btn--ter.rbc-btn--s): a filled 22px control */
.jt-tool,
.jt-page-btn {
	min-height: 22px;
	padding: 1px 8px;
	border: 1px solid transparent;
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	color: var(--rb-fg);
	font-family: var(--font-family);
	font-size: 12px;
	font-weight: 500;
	line-height: 1.2;
	cursor: pointer;
	&:hover:not(:disabled) {
		background: color-mix(in srgb, var(--rb-fg) 14%, transparent);
	}
	&:disabled {
		cursor: not-allowed;
		opacity: 0.42;
	}
	&[aria-pressed="true"] {
		color: var(--rb-ink-primary);
		background: color-mix(in srgb, var(--primary-color) 14%, transparent);
	}
}
.jt-search-input {
	flex: 1 1 140px;
	min-width: 120px;
	min-height: 22px;
	padding: 1px 8px;
	border: 1px solid transparent;
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	color: var(--rb-fg);
	font-family: var(--font-family);
	font-size: 12px;
	line-height: 1.45;
	&::placeholder {
		color: var(--rb-fg-3);
		opacity: 1;
	}
	&:focus {
		border-color: var(--primary-color);
		outline: none;
	}
}
.jt-status {
	font-size: 11px;
	color: var(--rb-fg-2);
	&:empty {
		display: none;
	}
}
.jt-body {
	min-width: 0;
	font-family: var(--rb-mono);
	font-size: 12px;
	line-height: 1.45;
}
.jt-nowrap .jt-body {
	overflow-x: auto;
}
.jt-row {
	display: flex;
	flex-wrap: wrap;
	align-items: flex-start;
	gap: 0 4px;
	min-width: 0;
	padding: 1px 2px;
	border-radius: var(--rb-rs);
	&:hover {
		background: var(--rb-fill);
	}
	&:hover .jt-actions,
	&:focus-within .jt-actions {
		opacity: 1;
	}
	&.jt-current {
		outline: 2px solid var(--primary-color);
		outline-offset: -1px;
	}
}
.jt-children {
	margin-left: 8px;
	padding-left: 10px;
	border-left: 1px solid var(--rb-hair);
}
.jt-toggle {
	flex-shrink: 0;
	width: 16px;
	padding: 0;
	border: none;
	background: transparent;
	color: var(--rb-fg-2);
	font-size: 12px;
	line-height: 1.45;
	cursor: pointer;
}
.jt-spacer {
	flex-shrink: 0;
	width: 16px;
}
.jt-key {
	min-width: 0;
	font-weight: 600;
	color: var(--rb-fg);
	white-space: pre-wrap;
	overflow-wrap: anywhere;
	&.jt-index {
		color: var(--rb-fg-2);
		font-weight: 400;
	}
	&.jt-key-label {
		font-style: italic;
		color: var(--rb-fg-2);
	}
}
.jt-colon {
	color: var(--rb-fg-2);
}
.jt-cut {
	margin-left: 6px;
	color: var(--rb-ink-warning);
	font-family: var(--font-family);
	font-size: 12px;
	font-weight: 600;
	font-variant-numeric: tabular-nums;
	overflow-wrap: anywhere;
}
.jt-val {
	min-width: 0;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
}
.jt-nowrap .jt-key,
.jt-nowrap .jt-val {
	white-space: pre;
	overflow-wrap: normal;
}
.jt-str {
	color: var(--rb-ink-success);
}
.jt-num {
	color: var(--rb-ink-info);
}
.jt-null,
.jt-empty {
	color: var(--rb-fg-2);
	font-style: italic;
}
.jt-long {
	display: inline-flex;
	flex-direction: column;
	align-items: flex-start;
	min-width: 0;
	flex: 1 1 240px;
}
.jt-clamp {
	display: block;
	max-height: calc(4 * 1.45em); /* rb-clamp: show-more */
	overflow: hidden; /* rb-clamp: show-more */
	mask-image: linear-gradient(to bottom, #000 70%, transparent);
}
.jt-more,
.jt-act {
	padding: 0 4px;
	border: none;
	border-radius: 4px;
	background: transparent;
	color: var(--rb-ink-primary);
	font-family: var(--font-family);
	font-size: 11px;
	font-weight: 600;
	cursor: pointer;
	&:hover {
		text-decoration: underline;
	}
}
.jt-actions {
	display: inline-flex;
	flex-wrap: wrap;
	gap: 2px;
	margin-left: 6px;
	opacity: 0.45;
}
.jt-chip {
	padding: 0 6px;
	border: 1px solid transparent;
	border-radius: var(--rb-rs);
	background: var(--rb-fill);
	color: var(--rb-fg-2);
	font-family: var(--rb-mono);
	font-size: 11px;
	line-height: 1.45;
	cursor: pointer;
	&.jt-chip-empty {
		cursor: default;
	}
}
.jt-page {
	display: flex;
	flex-wrap: wrap;
	gap: 6px;
	padding: 4px 0 4px 20px;
}
.jt-hit {
	background: color-mix(in srgb, var(--warning-color) 28%, transparent);
	color: inherit;
	border-radius: 2px;
}
.jt-toggle,
.jt-chip,
.jt-act,
.jt-more,
.jt-tool,
.jt-page-btn,
.jt-search-input {
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}
}
</style>
