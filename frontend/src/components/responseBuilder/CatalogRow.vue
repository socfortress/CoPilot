<template>
	<!-- an app's header: name, count, status (with Retry), notes and what it holds -->
	<div v-if="row.kind === 'app'" class="rb-cat-app" :data-app-header="row.app.id">
		<button
			type="button"
			class="rb-cat-app-toggle"
			:aria-expanded="row.open ? 'true' : 'false'"
			:aria-label="`${visibleText(row.app.label)}: ${countKnown ? countText : visibleText(row.app.statusText)}, ${row.open ? 'collapse' : 'expand'}`"
			@click="emit('toggle-app', row.app.id)"
		>
			<Icon name="carbon:chevron-right" :size="14" class="rb-cat-chevron" :class="{ open: row.open }" />
			<span class="rb-cat-tile"><Icon :name="row.app.icon" :size="15" /></span>
			<span class="rb-cat-app-name">{{ visibleText(row.app.label) }}</span>
			<span v-if="countKnown" class="rb-cat-app-count">· {{ countText }}</span>
		</button>
		<div class="rb-cat-app-status" :class="`st-${row.app.status}`">
			<Icon v-if="row.app.status === 'loading'" name="carbon:circle-dash" :size="12" class="rb-cat-spin" />
			<span v-else class="rb-cat-dot" />
			<span class="rb-cat-app-status-text">{{ visibleText(row.app.statusText) }}</span>
			<button v-if="row.app.retry" type="button" class="rb-cat-retry" @click="emit('retry', row.app.retry)">
				<Icon name="carbon:renew" :size="12" />
				Retry
			</button>
			<button
				v-if="row.app.needsCustomer && openRunInputs"
				type="button"
				class="rb-cat-retry"
				data-test="cat-open-run-inputs"
				@click.stop="openRunInputs()"
			>
				<Icon name="carbon:play-filled-alt" :size="12" />
				Open Start · run inputs
			</button>
		</div>
		<div v-if="row.app.warning" class="rb-cat-app-note rb-cat-app-warn" role="note">
			<Icon name="carbon:warning-alt-filled" :size="12" />
			<span>{{ visibleText(row.app.warning) }}</span>
		</div>
		<div v-for="(note, i) in row.app.notes" :key="i" class="rb-cat-app-note">
			<Icon name="carbon:information" :size="12" />
			<span>{{ visibleText(note) }}</span>
		</div>
		<div v-if="breakdown" class="rb-cat-app-breakdown">{{ visibleText(breakdown) }}</div>
	</div>

	<!-- Favourites / Recently used -->
	<div v-else-if="row.kind === 'pin'" class="rb-cat-pin">
		<Icon :name="row.icon" :size="13" />
		<span>{{ row.label }} · {{ row.count.toLocaleString() }}</span>
	</div>

	<!-- a group inside an app -->
	<!-- SB-25D: an app whose actions weren't read says so in place of its count (the note is a fixed text) -->
	<div v-else-if="row.kind === 'section' && row.note" class="rb-cat-section rb-cat-section--unread">
		<span class="rb-cat-section-text">
			{{ visibleText(row.label) }} · <span class="rb-cat-section-note" data-test="cat-actions-unread">{{ row.note }}</span>
		</span>
	</div>
	<div v-else-if="row.kind === 'section'" class="rb-cat-section">
		{{ visibleText(row.label) }} · {{ row.count.toLocaleString() }}
	</div>

	<!-- an open app with nothing to list yet -->
	<div v-else-if="row.kind === 'status'" class="rb-cat-status" :class="`st-${row.app.status}`">
		<!-- the icon stays beside its text however the text wraps; the buttons wrap below when narrow -->
		<span class="rb-cat-status-msg">
			<Icon :name="row.app.status === 'loading' ? 'carbon:circle-dash' : 'carbon:information'" :size="13" :class="{ 'rb-cat-spin': row.app.status === 'loading' }" />
			<span class="rb-cat-status-text">{{ statusRowText }}</span>
		</span>
		<button v-if="row.app.retry" type="button" class="rb-cat-retry" @click="emit('retry', row.app.retry)">
			<Icon name="carbon:renew" :size="12" />
			Retry
		</button>
		<button
			v-if="row.app.needsCustomer && openRunInputs"
			type="button"
			class="rb-cat-retry"
			data-test="cat-open-run-inputs"
			@click.stop="openRunInputs()"
		>
			<Icon name="carbon:play-filled-alt" :size="12" />
			Open Start · run inputs
		</button>
	</div>

	<!-- one action -->
	<div
		v-else-if="row.kind === 'entry'"
		class="rb-cat-row"
		:class="{ selected, unavailable: !entry.available }"
		role="group"
		tabindex="0"
		:aria-current="selected ? 'true' : undefined"
		:aria-labelledby="`${uid}-name ${uid}-ident`"
		:aria-describedby="describedBy"
		:draggable="draggable && entry.available ? 'true' : 'false'"
		:data-entry-key="entry.key"
		@dragstart="onDragStart"
		@click="onRowClick"
		@dblclick="onAdd"
		@keydown="onKeydown"
	>
		<span class="rb-cat-ico" :class="`cat-${entry.category}`"><Icon :name="rowIcon" :size="16" /></span>
		<div class="rb-cat-main">
			<div :id="`${uid}-name`" class="rb-cat-name">
				<template v-for="(seg, i) in nameSegments" :key="i">
					<mark v-if="seg.mark" class="rb-mark">{{ seg.text }}</mark>
					<template v-else>{{ seg.text }}</template>
				</template>
			</div>
			<div :id="`${uid}-ident`" class="rb-cat-ident"><Breakable :text="entry.identifier" mono :marks="tokens" /></div>
			<div v-if="showPath" class="rb-cat-path">{{ visibleText(pathText) }}</div>
			<!-- SH10/SH11: an "any tool" action: one line, what it resolves to for this customer now, or why it doesn't (the
			     credential, untrusted-output and sends-data facts are in its documentation) -->
			<div v-if="anyTool" class="rb-cat-anytool" :class="anyTool.resolved ? 'is-success' : 'is-warning'" data-test="cat-any-tool">
				<Icon :name="anyTool.resolved ? 'carbon:checkmark' : 'carbon:warning-alt'" :size="12" />
				<span class="rb-cat-anytool-text">
					<span :id="`${uid}-anytool`" data-test="cat-any-tool-status"><template v-if="anyTool.word"><span class="rb-cat-anytool-word">{{ anyTool.word }}</span>{{ " " }}</template>{{ visibleText(anyTool.text) }}</span>
					<button
						v-if="anyTool.retry"
						type="button"
						class="rb-cat-retry"
						draggable="false"
						data-test="cat-any-tool-retry"
						@click.stop="emit('retry', 'shuffle')"
						@dblclick.stop
					>
						<Icon name="carbon:renew" :size="12" />
						Retry
					</button>
				</span>
			</div>
			<template v-if="entry.description && descMode !== 'off'">
				<div
					ref="descRef"
					class="rb-cat-desc"
					:class="{
						'clamped': descMode === 'short' && !descOpen,
						'faded': descMode === 'short' && !descOpen && overflowing,
						'lines-3': descLines === 3
					}"
					v-text="visibleText(entry.description)"
				/>
				<button
					v-if="descMode === 'short' && (overflowing || descOpen)"
					type="button"
					class="rb-cat-more"
					:aria-expanded="descOpen ? 'true' : 'false'"
					draggable="false"
					@click.stop="emit('toggle-desc', entry.key)"
					@dblclick.stop
				>
					{{ descOpen ? "Less" : "More" }}
				</button>
			</template>
			<!-- SH4: what a Shuffle workflow runs: a one-line summary in the dense list, every step one click away (and
			     always whole in the documentation and the Configure pane) -->
			<div v-if="workflowSteps.length" class="rb-cat-steps" data-test="cat-steps-summary">
				<span class="rb-cat-steps-sum">{{ stepsSummaryText }}</span>
				<button
					type="button"
					class="rb-cat-more"
					:aria-expanded="stepsShown ? 'true' : 'false'"
					:aria-controls="`${uid}-steps`"
					draggable="false"
					data-test="cat-steps-toggle"
					@click.stop="toggleSteps"
					@dblclick.stop
				>
					{{ stepsShown ? "Hide steps" : "Show steps" }}
				</button>
			</div>
			<!-- SB-15: why the workflow needs approval (a User Input trigger, …): always shown, each line the server's text -->
			<ShuffleRiskReasons v-if="riskReasons.length" :reasons="riskReasons" dense />
			<!-- SBD-4: which of CoPilot's argument keys its steps send to an address, recipient, URL or header -->
			<ShuffleDestKeys :keys="destKeys" :whole="wholeArgument" dense />
			<ShuffleWorkflowSteps
				v-if="workflowSteps.length && stepsShown"
				:id="`${uid}-steps`"
				:steps="workflowSteps"
				:total="workflowTotal"
				dense
			/>
			<div :id="`${uid}-badges`" class="rb-cat-badges">
				<span v-for="b in badges" :key="b.key" class="rb-cat-badge" :class="`tone-${b.tone}`">
					<Icon :name="b.icon" :size="11" />
					{{ b.word }}
				</span>
				<span v-if="entry.os !== 'Any'" class="rb-cat-badge tone-muted">
					<Icon :name="osIcon" :size="11" />
					{{ entry.os }}
				</span>
				<span v-if="showApp && appLabel" class="rb-cat-badge tone-info">
					<Icon :name="appIcon || 'carbon:catalog'" :size="11" />
					{{ visibleText(appLabel) }}
				</span>
			</div>
			<div v-if="!entry.available" :id="`${uid}-unavailable`" class="rb-cat-unavailable">
				<Icon name="carbon:warning-alt" :size="12" />
				<span>Not available: {{ visibleText(entry.unavailableReason) }}</span>
			</div>
		</div>
		<div class="rb-cat-buttons">
			<button
				type="button"
				class="rb-cat-btn rb-cat-star"
				:class="{ on: favourite }"
				draggable="false"
				:aria-pressed="favourite ? 'true' : 'false'"
				:aria-label="favourite ? `Unstar ${visibleText(entry.displayName)}` : `Star ${visibleText(entry.displayName)}`"
				:title="favourite ? 'Unstar' : 'Star'"
				@click.stop="onStar"
				@dblclick.stop
			>
				<Icon :name="favourite ? 'carbon:star-filled' : 'carbon:star'" :size="15" />
			</button>
			<button
				type="button"
				class="rb-cat-btn rb-cat-add"
				draggable="false"
				:disabled="!entry.available"
				:aria-label="`Add ${visibleText(entry.displayName)} to the playbook`"
				:title="entry.available ? 'Add to the playbook' : `Not available: ${visibleText(entry.unavailableReason)}`"
				@click.stop="onAddClick"
				@dblclick.stop
			>
				<Icon name="carbon:add" :size="16" />
			</button>
		</div>
	</div>
</template>

<script setup lang="ts">
// One row of the Apps & Actions browser (SOAR_BUILDER_DESIGN.md section 4.4): an app's header, a pinned
// heading, a group heading, a loading line, or one action. An action shows its name and its real
// identifier in full, a description (two lines with More, or all of it), its badges, a star and "+".
// Every string from the API is a text node (visibleText / Breakable), never markup.
import type { BrowserRow, CatalogEntry, SourceKey } from "./catalog"
import type { DescriptionMode } from "./prefs"
import { useResizeObserver } from "@vueuse/core"
import { computed, nextTick, onMounted, ref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { iconFromOs } from "@/utils"
import { highlightSegments } from "./blockView"
import Breakable from "./Breakable.vue"
import { appCountKnown, breakdownText, ENTRY_MIME, rowBadges } from "./catalog"
import { stepsSummary } from "./shuffle"
import { unresolvedWording } from "./shuffleCategories"
import ShuffleDestKeys from "./ShuffleDestKeys.vue"
import ShuffleRiskReasons from "./ShuffleRiskReasons.vue"
import ShuffleWorkflowSteps from "./ShuffleWorkflowSteps.vue"
import { visibleText } from "./untrustedText"

const props = withDefaults(
	defineProps<{
		row: BrowserRow
		tokens?: string[]
		selected?: boolean
		descMode?: DescriptionMode
		descOpen?: boolean
		favourite?: boolean
		/** By action, or while searching: say which app and group an action is in. */
		showApp?: boolean
		filtering?: boolean
		appLabel?: string
		appIcon?: string
		/** Whether an action row can be dragged onto the canvas (not on the Apps page, which has none). */
		draggable?: boolean
		/** How many lines a collapsed description shows before "More". */
		descLines?: 2 | 3
		/** SH4: a Shuffle workflow's steps shown in full (kept by the list, so a recycled row keeps it); null: the row's own. */
		stepsOpen?: boolean | null
		/** SH11: opens the Start block's run inputs (where the customer is set); null where the editor can't (a picker). */
		openRunInputs?: (() => void) | null
	}>(),
	{
		tokens: () => [],
		selected: false,
		descMode: "short",
		descOpen: false,
		favourite: false,
		showApp: false,
		filtering: false,
		draggable: true,
		descLines: 2,
		stepsOpen: null,
		openRunInputs: null
	}
)

const emit = defineEmits<{
	(e: "toggle-app", appId: string): void
	(e: "retry", key: SourceKey): void
	/** `detail` is the click's count (1 a single click, 2 a double-click's second), 0 from a key. */
	(e: "select", entry: CatalogEntry, detail: number): void
	(e: "add", entry: CatalogEntry): void
	(e: "star", key: string): void
	(e: "toggle-desc", key: string): void
	(e: "toggle-steps", key: string): void
}>()

// Every template branch but the entry's reads `row`; this stand-in keeps the entry's bindings typed.
const PLACEHOLDER = { key: "", displayName: "", identifier: "", description: "", os: "Any", available: true } as CatalogEntry
const entry = computed<CatalogEntry>(() => (props.row.kind === "entry" ? props.row.entry : PLACEHOLDER))
// ids that name the row (its name and identifier) and describe it (its badges, why it is unavailable)
const uid = `rb-cat-${useId()}`
const descRef = ref<HTMLElement | null>(null)
const overflowing = ref(false)

const countText = computed(() => {
	if (props.row.kind !== "app") return ""
	const { shown, total } = props.row
	return props.filtering ? `${shown.toLocaleString()} / ${total.toLocaleString()}` : total.toLocaleString()
})
const countKnown = computed(() => props.row.kind !== "app" || appCountKnown(props.row.app))
/** A status row: under its app's header "Loading the list" or the status; By action, it names the app. */
const statusRowText = computed(() => {
	if (props.row.kind !== "status") return ""
	const { app, named } = props.row
	const state = app.status === "loading" ? (named ? "Loading" : "Loading the list") : visibleText(app.statusText)
	return named ? `${visibleText(app.label)}: ${state}` : state
})
const breakdown = computed(() => (props.row.kind === "app" ? breakdownText(props.row.app) : ""))
const nameSegments = computed(() => highlightSegments(visibleText(entry.value.displayName), props.tokens))
// SH11: an unresolved "any tool" row shows only its risk badge (the rest is in its documentation)
const badges = computed(() => (props.row.kind === "entry" ? rowBadges(entry.value) : []))
const workflowSteps = computed(() =>
	props.row.kind === "entry" && entry.value.meta.kind === "shuffle_workflow" ? (entry.value.meta.shuffle?.stepsDetail ?? []) : []
)
const workflowTotal = computed(() => entry.value.meta.shuffle?.steps ?? null)
const riskReasons = computed(() =>
	props.row.kind === "entry" && entry.value.meta.kind === "shuffle_workflow" ? (entry.value.meta.shuffle?.riskReasons ?? []) : []
)
// SBD-4: a workflow listing's `dest_keys` and `whole_argument_to_destination` (nothing for any other row)
const isWorkflowRow = computed(() => props.row.kind === "entry" && entry.value.meta.kind === "shuffle_workflow")
const destKeys = computed(() => (isWorkflowRow.value ? (entry.value.meta.shuffle?.destKeys ?? []) : []))
const wholeArgument = computed(() => isWorkflowRow.value && entry.value.meta.shuffle?.wholeArgumentToDestination === true)
const stepsSummaryText = computed(() => stepsSummary(workflowSteps.value, workflowTotal.value))
// The list keeps which rows show their steps (stepsOpen); a row given none (a list that doesn't) keeps its own.
const stepsOwn = ref(false)
const stepsShown = computed(() => props.stepsOpen ?? stepsOwn.value)
function toggleSteps() {
	stepsOwn.value = !stepsShown.value
	emit("toggle-steps", entry.value.key)
}
const osIcon = computed(() => iconFromOs(entry.value.os))
const rowIcon = computed(() => (entry.value.os === "Any" ? entry.value.icon : osIcon.value))
const showPath = computed(() => props.showApp || props.filtering)
/** SH10: an "any tool" action's resolution for this customer (null for any other row). */
const anyTool = computed(() => {
	const sc = props.row.kind === "entry" && entry.value.meta.kind === "shuffle_category" ? entry.value.meta.shuffleCategory : null
	if (!sc) return null
	const wording = unresolvedWording(sc.state, sc.appName, sc.display)
	if (!wording) return { resolved: true, word: "Resolves to", text: sc.target ?? sc.resolution, retry: false }
	// SH11: one status line says why it doesn't resolve; its risk is the row's one badge
	return { resolved: false, word: "", text: wording.statusLine, retry: wording.retry }
})
/** What the row's focus announces after its name: an any-tool action's status line first (the reason it is not set
 * up lives only there since SH11), then the badges, then why it is unavailable. */
const describedBy = computed(() =>
	[anyTool.value ? `${uid}-anytool` : null, `${uid}-badges`, entry.value.available ? null : `${uid}-unavailable`].filter(Boolean).join(" ")
)
const pathText = computed(() => {
	const parts = [props.appLabel || "", ...(entry.value.groupPath || [])].filter(Boolean)
	return parts.join(" › ")
})

/** Whether the collapsed description hides anything (More, and the fade, only then). */
function measure() {
	const el = descRef.value
	if (!el || props.descMode !== "short" || props.descOpen) return
	overflowing.value = el.scrollHeight > el.clientHeight + 1
}
onMounted(() => nextTick(measure))
useResizeObserver(descRef, () => measure())
watch(
	() => [entry.value.description, entry.value.key, props.descMode, props.descOpen, props.descLines],
	() => nextTick(measure)
)

function onAdd() {
	if (props.row.kind === "entry" && entry.value.available) emit("add", entry.value)
}

// A double-click sends two clicks before its dblclick: only the first acts (a keyboard press has detail 0).
function firstClick(e: MouseEvent): boolean {
	return !e.detail || e.detail <= 1
}
function onAddClick(e: MouseEvent) {
	if (firstClick(e)) onAdd()
}
function onStar(e: MouseEvent) {
	if (firstClick(e)) emit("star", entry.value.key)
}

function onRowClick(e: MouseEvent) {
	emit("select", entry.value, e.detail || 0)
}

function onDragStart(e: DragEvent) {
	if (props.row.kind !== "entry" || !props.draggable || !entry.value.available || !e.dataTransfer) {
		e.preventDefault()
		return
	}
	e.dataTransfer.setData(ENTRY_MIME, entry.value.key)
	e.dataTransfer.effectAllowed = "copy"
}

function onKeydown(e: KeyboardEvent) {
	// keys pressed on the star, "+" or More belong to those buttons
	if (e.target !== e.currentTarget) return
	if (e.key === "Enter") {
		e.preventDefault()
		onAdd()
	} else if (e.key === " ") {
		e.preventDefault()
		emit("select", entry.value, 0)
	}
}
</script>

<style scoped lang="scss">
/* one line: the icon stays beside its text, which wraps as one paragraph (no chip background) */
.rb-cat-anytool {
	display: flex;
	align-items: flex-start;
	flex-wrap: nowrap;
	gap: 5px;
	min-width: 0;
	margin-top: 2px;
	font-size: 11.5px;
	line-height: 1.4;
	color: var(--rb-ink-success);
	&.is-warning {
		color: var(--rb-ink-warning);
	}
	> :first-child {
		flex: none;
		margin-top: 2px;
	}
	.rb-cat-anytool-word {
		font-weight: 600;
	}
}
.rb-cat-anytool-text {
	flex: 1 1 auto;
	min-width: 0;
	overflow-wrap: anywhere;
	.rb-cat-retry {
		margin-left: 6px;
		vertical-align: middle;
	}
}
.rb-cat-row {
	background: var(--rb-surface);
	display: grid;
	grid-template-columns: 24px minmax(0, 1fr) auto;
	align-items: start;
	gap: 2px 8px;
	min-height: 36px;
	padding: 7px 8px 7px 12px;
	border-bottom: 1px solid var(--rb-line);
	color: var(--rb-fg);
	cursor: pointer;
	&:hover {
		background: var(--rb-hover);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: -2px;
	}
	&.selected {
		background: color-mix(in srgb, var(--primary-color) 10%, var(--rb-surface));
		box-shadow: inset 3px 0 0 var(--primary-color);
	}
	&.unavailable {
		cursor: default;
		.rb-cat-name {
			color: var(--rb-fg-2);
		}
	}
}

.rb-cat-app {
	background: var(--rb-surface);
	display: flex;
	flex-direction: column;
	gap: 3px;
	padding: 8px 10px;
	border-bottom: 1px solid var(--rb-line);
	color: var(--rb-fg);
}

.rb-cat-app-toggle {
	display: flex;
	align-items: center;
	gap: 8px;
	min-width: 0;
	padding: 0;
	border: none;
	background: transparent;
	color: inherit;
	cursor: pointer;
	text-align: left;
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
		border-radius: 4px;
	}
}
.rb-cat-chevron {
	flex-shrink: 0;
	color: var(--rb-fg-2);
	transition: transform 0.15s;
	&.open {
		transform: rotate(90deg);
	}
}
.rb-cat-tile {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	flex-shrink: 0;
	width: 24px;
	height: 24px;
	border-radius: 6px;
	color: var(--rb-ink-primary);
	background: color-mix(in srgb, var(--primary-color) var(--rb-tint), transparent);
}
.rb-cat-app-name {
	min-width: 0;
	overflow-wrap: break-word;
	font-size: 13px;
	font-weight: 600;
}
.rb-cat-app-count {
	flex-shrink: 0;
	font-size: 12px;
	font-weight: 600;
	color: var(--rb-fg-2);
	font-variant-numeric: tabular-nums;
}
.rb-cat-app-status {
	display: flex;
	align-items: center;
	flex-wrap: wrap;
	gap: 4px 6px;
	min-width: 0;
	padding-left: 54px;
	font-size: 11.5px;
	color: var(--rb-fg-2);
	.rb-cat-dot {
		width: 7px;
		height: 7px;
		flex-shrink: 0;
		border-radius: 999px;
		background: var(--rb-fg-3);
	}
	.rb-cat-app-status-text {
		min-width: 0;
		overflow-wrap: break-word;
	}
	&.st-ready .rb-cat-dot {
		background: var(--success-color);
	}
	&.st-simulated .rb-cat-dot,
	&.st-degraded .rb-cat-dot {
		background: var(--warning-color);
	}
	&.st-degraded,
	&.st-not_configured {
		color: var(--rb-ink-warning);
	}
	&.st-not_configured .rb-cat-dot,
	&.st-error .rb-cat-dot {
		background: var(--error-color);
	}
	&.st-error {
		color: var(--rb-ink-error);
	}
}
.rb-cat-retry {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	padding: 0 6px;
	border: 1px solid var(--rb-line);
	border-radius: 6px;
	background: var(--rb-surface);
	color: var(--rb-fg);
	font-size: 11px;
	font-weight: 600;
	cursor: pointer;
	&:hover {
		border-color: var(--primary-color);
	}
}
.rb-cat-app-note,
.rb-cat-app-breakdown {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	padding-left: 54px;
	overflow-wrap: break-word;
	font-size: 11px;
	color: var(--rb-fg-2);
}
.rb-cat-app-breakdown {
	display: block;
	font-variant-numeric: tabular-nums;
}

.rb-cat-pin,
.rb-cat-section,
.rb-cat-status {
	display: flex;
	align-items: center;
	gap: 6px;
	min-width: 0;
	padding: 5px 12px;
	overflow-wrap: break-word;
	font-size: 12px;
	font-weight: 600;
	color: var(--rb-fg-2);
	background: var(--rb-sunken);
	border-bottom: 1px solid var(--rb-line);
}
/* SB-25D: an app whose actions weren't read: its name, then the reason in full (wraps, never cut) */
.rb-cat-section--unread .rb-cat-section-text {
	min-width: 0;
	overflow-wrap: anywhere;
}
.rb-cat-section-note {
	font-weight: 500;
}
.rb-cat-status {
	flex-wrap: wrap;
	font-weight: 500;
	background: var(--rb-surface);
	.rb-cat-status-msg {
		display: flex;
		align-items: flex-start;
		gap: 6px;
		flex: 1 1 12em;
		min-width: 0;
		> :first-child {
			flex: none;
			margin-top: 2px;
		}
	}
	.rb-cat-status-text {
		min-width: 0;
		overflow-wrap: anywhere;
	}
	&.st-degraded,
	&.st-not_configured {
		color: var(--rb-ink-warning);
	}
	&.st-error {
		color: var(--rb-ink-error);
	}
}

.rb-cat-ico {
	display: inline-flex;
	padding-top: 1px;
	color: var(--rb-cat-investigate);
	&.cat-write {
		color: var(--rb-cat-write);
	}
	&.cat-change {
		color: var(--rb-cat-change);
	}
	&.cat-logic {
		color: var(--rb-cat-logic);
	}
	&.cat-prompt {
		color: var(--rb-cat-prompt);
	}
	&.cat-playbook {
		color: var(--rb-cat-playbook);
	}
}
.rb-cat-main {
	display: flex;
	flex-direction: column;
	gap: 2px;
	min-width: 0;
}
/* prose wraps between words; only an over-long single word breaks */
.rb-cat-name {
	min-width: 0;
	overflow-wrap: break-word;
	font-size: 13px;
	font-weight: 500;
	line-height: 1.35;
}
.rb-cat-ident {
	min-width: 0;
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.rb-cat-path {
	min-width: 0;
	overflow-wrap: break-word;
	font-size: 11px;
	color: var(--rb-fg-3);
}
.rb-cat-desc {
	min-width: 0;
	overflow-wrap: break-word;
	white-space: pre-wrap;
	font-size: 12px;
	line-height: 1.4;
	color: var(--rb-fg-2);
	/* collapsed behind "More": a height cap (faded when it hides something), never a clamp that draws its own ellipsis
	   (the same technique as PlaybookNode's .pb-collapsed) */
	&.clamped {
		max-height: calc(2 * 1.4em); /* rb-clamp: show-more */
		overflow: hidden; /* rb-clamp: show-more */
	}
	&.clamped.lines-3 {
		max-height: calc(3 * 1.4em); /* rb-clamp: show-more */
	}
	/* faded only when something is hidden: a description that fits exactly stays fully readable */
	&.clamped.faded {
		mask-image: linear-gradient(to bottom, #000 55%, transparent);
	}
	&.clamped.lines-3.faded {
		mask-image: linear-gradient(to bottom, #000 70%, transparent);
	}
}
.rb-cat-more {
	align-self: flex-start;
	padding: 0;
	border: none;
	background: transparent;
	color: var(--rb-ink-primary);
	font-size: 11.5px;
	font-weight: 600;
	cursor: pointer;
	&:hover {
		text-decoration: underline;
	}
}
.rb-cat-steps {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 2px 8px;
	margin-top: 2px;
	font-size: 11.5px;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-cat-badges {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
	margin-top: 3px;
}
.rb-cat-badge {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	min-width: 0;
	padding: 1px 7px;
	border-radius: 999px;
	overflow-wrap: break-word;
	font-size: 11px;
	font-weight: 600;
}
.rb-cat-app-warn {
	color: var(--rb-ink-warning);
	font-weight: 600;
}
.rb-cat-unavailable {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	overflow-wrap: break-word;
	font-size: 11.5px;
	color: var(--rb-ink-warning);
}

.rb-cat-buttons {
	display: flex;
	align-items: center;
	gap: 2px;
	opacity: 0;
}
.rb-cat-row:hover .rb-cat-buttons,
.rb-cat-row:focus-within .rb-cat-buttons,
.rb-cat-row.selected .rb-cat-buttons,
.rb-cat-star.on {
	opacity: 1;
}
.rb-cat-row:has(.rb-cat-star.on) .rb-cat-buttons {
	opacity: 1;
}
@media (hover: none) {
	.rb-cat-buttons {
		opacity: 1;
	}
}
.rb-cat-btn {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	width: 26px;
	height: 26px;
	border: 1px solid transparent;
	border-radius: 6px;
	background: transparent;
	color: var(--rb-fg-2);
	cursor: pointer;
	&:hover:not(:disabled) {
		border-color: var(--rb-line);
		background: var(--rb-surface);
		color: var(--primary-color);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
	&:disabled {
		cursor: not-allowed;
		opacity: 0.45;
	}
}
.rb-cat-star.on {
	color: var(--warning-color);
}

.tone-primary {
	color: var(--rb-ink-primary);
	background: color-mix(in srgb, var(--primary-color) var(--rb-tint), transparent);
}
.tone-success {
	color: var(--rb-ink-success);
	background: color-mix(in srgb, var(--success-color) var(--rb-tint), transparent);
}
.tone-warning {
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) var(--rb-tint), transparent);
}
.tone-error {
	color: var(--rb-ink-error);
	background: color-mix(in srgb, var(--error-color) var(--rb-tint), transparent);
}
.tone-info {
	color: var(--rb-ink-info);
	background: color-mix(in srgb, var(--info-color) var(--rb-tint), transparent);
}
.tone-muted {
	color: var(--rb-fg-2);
	background: var(--rb-sunken);
}

.rb-mark {
	background: color-mix(in srgb, var(--warning-color) 28%, transparent);
	color: inherit;
	border-radius: 2px;
}

.rb-cat-spin {
	animation: rb-cat-spin 1.2s linear infinite;
}
@keyframes rb-cat-spin {
	to {
		transform: rotate(360deg);
	}
}
@media (prefers-reduced-motion: reduce) {
	.rb-cat-spin {
		animation: none;
	}
}
</style>
