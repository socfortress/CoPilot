<template>
	<!-- an app's header: one row (chevron, name, count, state); its status in words, notes and Retry under it -->
	<div v-if="row.kind === 'app'" class="rb-cat-app" :class="{ open: row.open }" :data-app-header="row.app.id">
		<button
			type="button"
			class="rb-cat-app-toggle"
			:aria-expanded="row.open ? 'true' : 'false'"
			:aria-label="`${visibleText(row.app.label)}: ${countKnown ? countText : visibleText(row.app.statusText)}, ${row.open ? 'collapse' : 'expand'}`"
			@click="emit('toggle-app', row.app.id)"
		>
			<Icon name="carbon:chevron-right" :size="14" class="rb-cat-chevron" :class="{ open: row.open }" />
			<span class="rb-cat-app-name">{{ visibleText(row.app.label) }}</span>
			<span v-if="countKnown" class="rb-cat-app-count">{{ countText }}</span>
			<span class="rbc-tag rb-cat-app-state" :class="appState.cls" :title="visibleText(row.app.statusText)" data-test="cat-app-state">
				<Icon v-if="row.app.status === 'loading'" name="carbon:circle-dash" :size="12" class="rb-cat-spin" />
				{{ appState.word }}
			</span>
		</button>
		<div v-if="appMore" class="rb-cat-app-more">
			<div v-if="appStatusLine" class="rb-cat-app-status" :class="`st-${row.app.status}`">
				<span class="rb-cat-app-status-text">{{ visibleText(row.app.statusText) }}</span>
				<button v-if="row.app.retry" type="button" class="rbc-btn rbc-btn--s rb-cat-retry" @click="emit('retry', row.app.retry)">
					<Icon name="carbon:renew" :size="12" />
					Retry
				</button>
				<button
					v-if="row.app.needsCustomer && openRunInputs"
					type="button"
					class="rbc-btn rbc-btn--s rb-cat-retry"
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
			<template v-if="row.open">
				<div v-for="(note, i) in row.app.notes" :key="i" class="rb-cat-app-note">
					<Icon name="carbon:information" :size="12" />
					<span>{{ visibleText(note) }}</span>
				</div>
			</template>
		</div>
	</div>

	<!-- Favourites / Recently used: a group that folds -->
	<div v-else-if="row.kind === 'pin'" class="rb-cat-pin">
		<button
			type="button"
			class="rb-cat-pin-toggle"
			:aria-expanded="pinOpen ? 'true' : 'false'"
			:aria-label="`${row.label}: ${row.count.toLocaleString()}, ${pinOpen ? 'collapse' : 'expand'}`"
			@click="emit('toggle-pin', row.key)"
		>
			<Icon name="carbon:chevron-right" :size="14" class="rb-cat-chevron" :class="{ open: pinOpen }" />
			<Icon :name="row.icon" :size="14" class="rb-cat-pin-icon" />
			<span class="rb-cat-pin-name">{{ row.label }}</span>
			<span class="rbc-cnt rbc-cnt--n">{{ row.count.toLocaleString() }}</span>
		</button>
	</div>

	<!-- a group inside an app -->
	<!-- SB-25D: an app whose actions weren't read says so in place of its count (the note is a fixed text) -->
	<div v-else-if="row.kind === 'section' && row.note" class="rb-cat-section rb-cat-section--unread" :class="{ page: density === 'page' }">
		<span class="rb-cat-section-text">
			{{ visibleText(row.label) }} · <span class="rb-cat-section-note" data-test="cat-actions-unread">{{ row.note }}</span>
		</span>
	</div>
	<div v-else-if="row.kind === 'section'" class="rb-cat-section" :class="{ page: density === 'page' }">
		{{ visibleText(row.label) }} · {{ row.count.toLocaleString() }}
	</div>

	<!-- an open app with nothing to list yet -->
	<div v-else-if="row.kind === 'status'" class="rb-cat-status" :class="[`st-${row.app.status}`, { page: density === 'page' }]">
		<!-- the icon stays beside its text however the text wraps; the buttons wrap below when narrow -->
		<span class="rb-cat-status-msg">
			<Icon :name="row.app.status === 'loading' ? 'carbon:circle-dash' : 'carbon:information'" :size="13" :class="{ 'rb-cat-spin': row.app.status === 'loading' }" />
			<span class="rb-cat-status-text">{{ statusRowText }}</span>
		</span>
		<button v-if="row.app.retry" type="button" class="rbc-btn rbc-btn--s rb-cat-retry" @click="emit('retry', row.app.retry)">
			<Icon name="carbon:renew" :size="12" />
			Retry
		</button>
		<button
			v-if="row.app.needsCustomer && openRunInputs"
			type="button"
			class="rbc-btn rbc-btn--s rb-cat-retry"
			data-test="cat-open-run-inputs"
			@click.stop="openRunInputs()"
		>
			<Icon name="carbon:play-filled-alt" :size="12" />
			Open Start · run inputs
		</button>
	</div>

	<!-- one action: a compact line (tile, name, what it needs, "+"); the rest under it -->
	<div
		v-else-if="row.kind === 'entry'"
		class="rb-cat-row"
		:class="{ selected, 'unavailable': !entry.available, 'page': density === 'page', 'searching': tokens.length > 0 }"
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
		<span class="rbc-tile rbc-tile--sm rb-cat-ico" :class="`rbc-cat-${entry.category}`"><Icon :name="rowIcon" :size="13" /></span>
		<div class="rb-cat-main">
			<div class="rb-cat-line">
				<div :id="`${uid}-name`" class="rb-cat-name">
					<template v-for="(seg, i) in nameSegments" :key="i">
						<mark v-if="seg.mark" class="rb-mark">{{ seg.text }}</mark>
						<template v-else>{{ seg.text }}</template>
					</template>
				</div>
				<!-- what the block needs, in a word: the whole of it is in the badges below and in the documentation -->
				<span v-for="tg in lineTags" :key="tg.key" class="rbc-tag rb-cat-tag" :class="tg.cls" :title="tg.title" aria-hidden="true">
					<Icon v-if="tg.icon" :name="tg.icon" :size="12" />
					{{ tg.word }}
				</span>
			</div>
			<!-- the real identifier: shown while the row is chosen or focused, and while a search may have matched it -->
			<div :id="`${uid}-ident`" class="rb-cat-ident rb-cat-extra"><Breakable :text="entry.identifier" mono :marks="tokens" /></div>
			<!-- where it is: always when the list is flat or searched; a pinned copy says it once chosen or focused -->
			<div v-if="showPath" class="rb-cat-path" :class="{ 'rb-cat-extra': pathIsExtra }">{{ visibleText(pathText) }}</div>
			<!-- SH10/SH11: an "any tool" action: one line, what it resolves to for this customer now, or why it doesn't (the
			     credential, untrusted-output and sends-data facts are in its documentation) -->
			<div v-if="anyTool" class="rb-cat-anytool" :class="anyTool.resolved ? 'is-success' : 'is-warning'" data-test="cat-any-tool">
				<Icon :name="anyTool.resolved ? 'carbon:checkmark' : 'carbon:warning-alt'" :size="12" />
				<span class="rb-cat-anytool-text">
					<span :id="`${uid}-anytool`" data-test="cat-any-tool-status"><template v-if="anyTool.word"><span class="rb-cat-anytool-word">{{ anyTool.word }}</span>{{ " " }}</template>{{ visibleText(anyTool.text) }}</span>
					<button
						v-if="anyTool.retry"
						type="button"
						class="rbc-btn rbc-btn--s rb-cat-retry"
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
					class="rbc-link rb-cat-more"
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
					class="rbc-link rb-cat-more"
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
			<div :id="`${uid}-badges`" class="rb-cat-badges rb-cat-extra">
				<span v-for="b in badges" :key="b.key" class="rbc-tag rb-cat-badge" :class="`tone-${b.tone}`">
					<Icon :name="b.icon" :size="11" />
					{{ b.word }}
				</span>
				<span v-if="entry.os !== 'Any'" class="rbc-tag rb-cat-badge tone-muted">
					<Icon :name="osIcon" :size="11" />
					{{ entry.os }}
				</span>
				<span v-if="showApp && appLabel" class="rbc-tag rb-cat-badge tone-info">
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
				class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-cat-btn rb-cat-star"
				:class="{ on: favourite }"
				draggable="false"
				:aria-pressed="favourite ? 'true' : 'false'"
				:aria-label="favourite ? `Unstar ${visibleText(entry.displayName)}` : `Star ${visibleText(entry.displayName)}`"
				:title="favourite ? 'Unstar' : 'Star'"
				@click.stop="onStar"
				@dblclick.stop
			>
				<Icon :name="favourite ? 'carbon:star-filled' : 'carbon:star'" :size="14" />
			</button>
			<button
				type="button"
				class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i rb-cat-btn rb-cat-add"
				draggable="false"
				:disabled="!entry.available"
				:aria-label="`Add ${visibleText(entry.displayName)} to the playbook`"
				:title="entry.available ? 'Add to the playbook' : `Not available: ${visibleText(entry.unavailableReason)}`"
				@click.stop="onAddClick"
				@dblclick.stop
			>
				<Icon name="carbon:add" :size="14" />
			</button>
			<!-- the Apps page: the row opens its documentation beside the list -->
			<Icon v-if="density === 'page'" name="carbon:chevron-right" :size="14" class="rb-cat-go" />
		</div>
	</div>
</template>

<script setup lang="ts">
// One row of the Apps & Actions browser (SOAR_BUILDER_DESIGN.md section 4.4; the Console boards A2 and A7): an
// app's header, a pinned heading that folds, a group heading, a loading line, or one action. An action is one
// compact line (its category tile, its name, "approval" when it needs one, a star and "+"), with its description
// under it as the list's Descriptions setting says; its real identifier and all its badges show while the row is
// chosen or focused (and the identifier while a search may have matched it), and always in its documentation.
// Every string from the API is a text node (visibleText / Breakable), never markup.
import type { BrowserRow, CatalogEntry, SourceKey } from "./catalog"
import type { DescriptionMode } from "./prefs"
import { useResizeObserver } from "@vueuse/core"
import { computed, nextTick, onMounted, ref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { iconFromOs } from "@/utils"
import { highlightSegments } from "./blockView"
import Breakable from "./Breakable.vue"
import { appBucket, appCountKnown, ENTRY_MIME, RISK_UNKNOWN_WORD, rowBadges } from "./catalog"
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
		/** `pane` (the catalogue: tile, name, "+") or `page` (the Apps page's list: name, what it does, a chevron). */
		density?: "pane" | "page"
		/** A pinned group (Favourites, Recently used) showing its actions. */
		pinOpen?: boolean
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
		openRunInputs: null,
		density: "pane",
		pinOpen: true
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
	/** A pinned group's heading was pressed: `key` is the row's (`pin:fav`, `pin:recent`). */
	(e: "toggle-pin", key: string): void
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
/** An app's state in a word (the tag on its row): the status in full is its title, and its line once the app is open. */
const appState = computed<{ word: string; cls: string }>(() => {
	if (props.row.kind !== "app") return { word: "", cls: "" }
	if (props.row.app.status === "loading") return { word: "Loading", cls: "" }
	return appBucket(props.row.app) === "ready" ? { word: "Ready", cls: "rbc-tag--ok" } : { word: "Needs setup", cls: "rbc-tag--warn" }
})
/** Whether the status is said in full under the row: an open app whose status adds to the tag, or one with a button. */
const appStatusLine = computed(() => {
	if (props.row.kind !== "app") return false
	const { app, open } = props.row
	if (app.retry || (app.needsCustomer && !!props.openRunInputs)) return true
	return open && visibleText(app.statusText) !== appState.value.word
})
const appMore = computed(() => {
	if (props.row.kind !== "app") return false
	const { app, open } = props.row
	return appStatusLine.value || !!app.warning || (open && app.notes.length > 0)
})
const nameSegments = computed(() => highlightSegments(visibleText(entry.value.displayName), props.tokens))
// SH11: an unresolved "any tool" row shows only its risk badge (the rest is in its documentation)
const badges = computed(() => (props.row.kind === "entry" ? rowBadges(entry.value) : []))
interface LineTag {
	key: string
	word: string
	cls: string
	title: string
	icon?: string
}
const TONE_TAG: Readonly<Record<string, string>> = {
	primary: "rbc-tag--pri",
	success: "rbc-tag--ok",
	warning: "rbc-tag--warn",
	error: "rbc-tag--err",
	info: "rbc-tag--info",
	muted: ""
}
/**
 * The tags on the row's own line. In the catalogue: "approval" when the block waits for one (the board's one tag).
 * On the Apps page: what the action does (Read, Change · approval, or its risk's word). Both: hidden characters.
 */
const lineTags = computed<LineTag[]>(() => {
	const out: LineTag[] = []
	const risk = badges.value[0]
	if (risk) {
		const unknown = risk.word.startsWith(RISK_UNKNOWN_WORD)
		if (props.density === "page") {
			if (risk.key === "approval") {
				out.push({ key: "risk", word: unknown ? `${RISK_UNKNOWN_WORD} · approval` : "Change · approval", cls: "rbc-tag--err", title: risk.word, icon: "carbon:locked" })
			} else if (risk.key === "read") {
				out.push({ key: "risk", word: "Read", cls: "rbc-tag--info", title: risk.word })
			} else {
				out.push({ key: "risk", word: risk.word, cls: TONE_TAG[risk.tone] ?? "", title: risk.word })
			}
		} else if (risk.key === "approval") {
			out.push({ key: "risk", word: unknown ? `${RISK_UNKNOWN_WORD.toLowerCase()} · approval` : "approval", cls: "rbc-tag--warn", title: risk.word })
		}
	}
	const hidden = badges.value.find(b => b.key === "hidden")
	if (hidden) out.push({ key: "hidden", word: hidden.word, cls: "rbc-tag--warn", title: hidden.word, icon: hidden.icon })
	return out
})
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
const pathIsExtra = computed(() => props.row.kind === "entry" && props.row.pinned && !props.filtering)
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
/* ---- an app's header: the board's row (chevron, name in 600, count, Ready / Needs setup) */
.rb-cat-app {
	background: var(--rb-pane);
	display: flex;
	flex-direction: column;
	border-bottom: 1px solid var(--rb-hair);
	color: var(--rb-fg);
}
.rb-cat-app-toggle,
.rb-cat-pin-toggle {
	display: flex;
	align-items: center;
	gap: 8px;
	width: 100%;
	min-width: 0;
	min-height: 34px;
	padding: 6px 12px;
	border: none;
	background: transparent;
	color: inherit;
	font: inherit;
	cursor: pointer;
	text-align: left;
	&:hover {
		background: var(--rb-fill);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: -2px;
	}
}
.rb-cat-chevron {
	flex: none;
	color: var(--rb-fg-3);
	transition: transform 0.15s;
	&.open {
		transform: rotate(90deg);
	}
}
.rb-cat-app-name,
.rb-cat-pin-name {
	flex: 1 1 0;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 13px;
	font-weight: 600;
	line-height: 1.35;
}
.rb-cat-app-count {
	flex: none;
	font-size: 11px;
	color: var(--rb-fg-3);
	font-variant-numeric: tabular-nums;
}
.rb-cat-app-state {
	max-width: 50%;
	flex: 0 1 auto;
	overflow-wrap: anywhere;
}
/* what the tag stands for, in full: the status, its buttons, a warning and the notes (what the app holds, group by
   group, is on its Apps page and in the list's own headings) */
.rb-cat-app-more {
	display: flex;
	flex-direction: column;
	gap: 4px;
	padding: 0 12px 8px 34px;
	font-size: 11px;
	line-height: 1.4;
	color: var(--rb-fg-2);
}
.rb-cat-app-status {
	display: flex;
	align-items: center;
	flex-wrap: wrap;
	gap: 4px 8px;
	min-width: 0;
	.rb-cat-app-status-text {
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
.rb-cat-app-note {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	overflow-wrap: anywhere;
	> :first-child {
		flex: none;
		margin-top: 2px;
	}
}
.rb-cat-app-warn {
	color: var(--rb-ink-warning);
	font-weight: 600;
}

/* ---- Favourites / Recently used */
.rb-cat-pin {
	border-bottom: 1px solid var(--rb-hair);
	color: var(--rb-fg);
}
.rb-cat-pin-icon {
	flex: none;
	color: var(--rb-ink-primary);
}

/* ---- a group inside an app, and an app with nothing to list yet */
.rb-cat-section,
.rb-cat-status {
	display: flex;
	align-items: center;
	gap: 6px;
	min-width: 0;
	min-height: 28px;
	padding: 4px 12px 4px 34px;
	overflow-wrap: anywhere;
	font-size: 11px;
	font-weight: 600;
	line-height: 1.35;
	color: var(--rb-fg-2);
	background: color-mix(in srgb, var(--rb-fg) 2.5%, transparent);
	border-bottom: 1px solid var(--rb-hair);
}
/* the Apps page's list has no tile column: its headings start where its rows do */
.rb-cat-section.page,
.rb-cat-status.page {
	padding-left: 16px;
	padding-right: 16px;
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
	font-size: 12px;
	font-weight: 500;
	background: transparent;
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
.rb-cat-retry {
	font-weight: 600;
}

/* ---- one action */
.rb-cat-row {
	position: relative;
	background: var(--rb-pane);
	display: grid;
	grid-template-columns: 20px minmax(0, 1fr) auto;
	align-items: start;
	gap: 0 8px;
	min-height: 34px;
	padding: 6px 12px 6px 34px;
	border-bottom: 1px solid var(--rb-hair);
	color: var(--rb-fg);
	font-size: 13px;
	cursor: pointer;
	&:hover {
		background: color-mix(in srgb, var(--rb-fg) 8%, var(--rb-pane));
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: -2px;
	}
	&.selected {
		background: color-mix(in srgb, var(--primary-color) 9%, var(--rb-pane));
		box-shadow: inset 2px 0 0 var(--primary-color);
	}
	&.unavailable {
		cursor: default;
		.rb-cat-name {
			color: var(--rb-fg-2);
		}
	}
	/* the Apps page's list (board A7): the name, what the action does, a chevron; no tile */
	&.page {
		background: var(--rb-body);
		&:hover {
			background: color-mix(in srgb, var(--rb-fg) 8%, var(--rb-body));
		}
		&.selected {
			background: color-mix(in srgb, var(--primary-color) 9%, var(--rb-body));
		}
		grid-template-columns: minmax(0, 1fr) auto;
		padding-left: 16px;
		padding-right: 16px;
		.rb-cat-ico {
			display: none;
		}
	}
}
.rb-cat-ico {
	margin-top: 1px;
}
.rb-cat-main {
	display: flex;
	flex-direction: column;
	gap: 2px;
	min-width: 0;
}
.rb-cat-line {
	display: flex;
	align-items: flex-start;
	gap: 8px;
	min-width: 0;
	min-height: 22px;
}
/* prose wraps between words; only an over-long single word breaks */
.rb-cat-name {
	flex: 1 1 0;
	min-width: 0;
	padding-top: 2px;
	overflow-wrap: break-word;
	font-size: 13px;
	font-weight: 400;
	line-height: 1.35;
}
.rb-cat-tag {
	margin-top: 1px;
	max-width: 60%;
	flex: 0 1 auto;
	overflow-wrap: anywhere;
}
.rb-cat-ident {
	min-width: 0;
	font-size: 11px;
	color: var(--rb-fg-2);
}
/* the identifier and the badges: with the row chosen or focused (the documentation always has them) */
.rb-cat-row:not(.selected):not(:focus):not(:focus-within) .rb-cat-extra,
.rb-cat-row.page .rb-cat-extra {
	display: none;
}
/* a search may have matched the identifier alone: it shows, with the match marked */
.rb-cat-row.searching .rb-cat-ident.rb-cat-extra {
	display: block;
}
.rb-cat-path {
	min-width: 0;
	overflow-wrap: break-word;
	font-size: 11px;
	color: var(--rb-fg-3);
}
/* one line: the icon stays beside its text, which wraps as one paragraph (no chip background) */
.rb-cat-anytool {
	display: flex;
	align-items: flex-start;
	flex-wrap: nowrap;
	gap: 5px;
	min-width: 0;
	margin-top: 2px;
	font-size: 11px;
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
	font-size: 11px;
	font-weight: 600;
}
.rb-cat-steps {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 2px 8px;
	margin-top: 2px;
	font-size: 11px;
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
	min-width: 0;
	flex: 0 1 auto;
	overflow-wrap: anywhere;
}
.rb-cat-unavailable {
	display: flex;
	align-items: flex-start;
	gap: 4px;
	min-width: 0;
	overflow-wrap: break-word;
	font-size: 11px;
	line-height: 1.4;
	color: var(--rb-ink-warning);
	> :first-child {
		flex: none;
		margin-top: 2px;
	}
}

/* "+" is always there, at the row's end (board A2). The star shows with the row hovered, focused or chosen, and always
   once starred: in the room before the tile, so the name and its tag keep the line to themselves */
.rb-cat-buttons {
	display: flex;
	align-items: center;
	gap: 2px;
}
.rb-cat-star {
	opacity: 0;
	&.on {
		opacity: 1;
		color: var(--rb-ink-primary);
	}
	&:focus-visible {
		opacity: 1;
	}
}
.rb-cat-row:not(.page) .rb-cat-star {
	position: absolute;
	top: 6px;
	left: 8px;
}
.rb-cat-row:hover .rb-cat-star,
.rb-cat-row:focus-within .rb-cat-star,
.rb-cat-row.selected .rb-cat-star {
	opacity: 1;
}
@media (hover: none) {
	.rb-cat-star {
		opacity: 1;
	}
}
/* the Apps page (board A7): at rest a row ends with its tag and the chevron; the star and "+" take their room while
   the pointer or the keyboard is on the row (the chosen action's own column has both, always in view) */
@media (hover: hover) {
	.rb-cat-row.page:not(:hover):not(:focus-visible):not(:has(:focus-visible)) .rb-cat-btn:not(.on) {
		width: 0;
		min-width: 0;
		padding: 0;
		border-width: 0;
		opacity: 0;
	}
}
.rb-cat-go {
	flex: none;
	margin-left: 2px;
	color: var(--rb-fg-3);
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
	background: var(--rb-fill);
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
