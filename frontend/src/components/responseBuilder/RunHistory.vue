<template>
	<n-popover
		:show="open"
		trigger="manual"
		placement="bottom-start"
		raw
		:show-arrow="false"
		class="rb-scope rb-hist-pop"
		:style="POP_STYLE"
		@clickoutside="onOutside"
	>
		<template #trigger>
			<button
				ref="button"
				type="button"
				class="rbc-btn rbc-btn--ter rbc-btn--s"
				:class="{ 'rbc-btn--on': open }"
				aria-haspopup="dialog"
				:aria-expanded="open ? 'true' : 'false'"
				:aria-controls="open ? LIST_ID : undefined"
				data-test="run-history"
				@click="toggle"
			>
				<Icon name="carbon:time" :size="13" />
				<span>History<template v-if="count && history.length"> · {{ history.length }}{{ more }}</template></span>
			</button>
		</template>
		<!-- the past runs, over the editor: a run's Open shows it on the canvas and launches nothing -->
		<div :id="LIST_ID" ref="panel" class="rbc-ov rb-hist" role="dialog" aria-label="Run history" tabindex="-1" data-test="run-history-list">
			<div class="rbc-hd">
				<Icon name="carbon:time" :size="16" class="rbc-mu3" />
				<span class="rbc-x">Run history</span>
				<button type="button" class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i" aria-label="Close the run history" data-test="run-history-close" @click="close(true)">
					<Icon name="carbon:close" :size="16" />
				</button>
			</div>
			<!-- which runs are listed: only what a run's record can answer (its playbook's name, its alert, who launched it) -->
			<div v-if="filters.length > 1" class="rbc-tabs rbc-tabs--sm" role="tablist" aria-label="Runs listed">
				<button
					v-for="f in filters"
					:key="f.key"
					type="button"
					role="tab"
					class="rbc-tab"
					:aria-selected="filter === f.key ? 'true' : 'false'"
					:data-test="`run-history-filter-${f.key}`"
					@click="filter = f.key"
				>
					{{ f.label }} · {{ f.rows.length }}{{ more }}
				</button>
			</div>
			<div class="rb-hist-rows">
				<p v-if="!history.length && !historyState?.loading" class="rb-hist-none">No past runs yet.</p>
				<p v-else-if="history.length && !rows.length" class="rb-hist-none">None of the runs listed so far: older runs may still match.</p>
				<div
					v-for="row in rows"
					:key="row.runId"
					class="rbc-row rb-hist-row"
					:class="{ 'rbc-row--on': row.runId === runId }"
					:aria-current="row.runId === runId ? 'true' : undefined"
					data-test="run-history-row"
				>
					<span class="rb-hist-top">
						<span class="rbc-b6" :title="row.runId">#{{ row.short }}</span>
						<time v-if="row.time" class="rbc-mu" :datetime="row.time.utc" :title="`${row.time.local} · UTC ${row.time.utc}`">{{ row.when }}</time>
					</span>
					<!-- the run's state, in the shared vocabulary (an icon and a word) -->
					<StatusChip :view="row.view" class="rb-hist-state" />
					<span class="rbc-time rb-hist-progress">{{ row.progress }}</span>
					<button
						type="button"
						class="rbc-btn rbc-btn--ter rbc-btn--s"
						:aria-label="`Open run ${row.short}`"
						data-test="run-history-open"
						@click="pick(row.runId)"
					>
						Open
					</button>
					<!-- the row's second line, its whole width: what ran, on what, by whom -->
					<div class="rb-hist-line">
						<span class="rb-hist-meta">{{ row.metaText }}</span>
						<span v-if="row.runId === runId" class="rbc-tag" data-test="run-history-current">On screen</span>
						<span v-if="row.simulated" class="rbc-tag rbc-tag--warn">Simulated</span>
						<span v-if="row.needsResume" class="rbc-tag rbc-tag--warn">Needs resume</span>
					</div>
				</div>
			</div>
			<div class="rbc-pf rb-hist-foot">
				<span class="rb-hist-foot-note">Open shows that run on the canvas. It launches nothing.</span>
				<RunHistoryMore :state="historyState" :count="history.length" where="the history" @retry="loadHistory?.()" @older="loadOlderHistory?.()" />
			</div>
		</div>
	</n-popover>
</template>

<script setup lang="ts">
// The Run pane's History: a button in the pane's header that opens the past runs over the editor (a popover anchored
// to it). Each run is a row: its short id and when, its playbook, alert and who launched it, its state (the shared run
// vocabulary) and how far it got; Open shows that run on the canvas, launching nothing. The tabs narrow the list to
// what a run's record can answer: the open playbook's name, the loaded alert, the signed-in analyst. Esc, a click
// outside, the close button and Open close it; focus goes back to the button. Every server string is text.
import { useEventListener } from "@vueuse/core"
import { NPopover } from "naive-ui"
import { getActivePinia } from "pinia"
import { computed, nextTick, ref, unref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useAuthStore } from "@/stores/auth"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { clockText, recentRunRow } from "./blockView"
import { historyView } from "./runHistory"
import RunHistoryMore from "./RunHistoryMore.vue"
import StatusChip from "./StatusChip.vue"
import { visibleText } from "./untrustedText"

/** Whether the button carries the number of runs known ("History · 12"); left out where the header is tight. */
withDefaults(defineProps<{ count?: boolean }>(), { count: true })

// read defensively: a partial context (a spec's) may hold no history
const ctx = useBuilderContext()
const { runId, loadHistory, historyState, loadOlderHistory, openRun, pbName, launchedAlertId } = ctx
const history = computed(() => ctx.history?.value ?? [])

// about 470px, never wider than the window
const POP_STYLE = { width: "470px", maxWidth: "calc(100vw - 16px)" }
const LIST_ID = `rb-run-history-${useId()}`

const open = ref(false)
const button = ref<HTMLButtonElement | null>(null)
const panel = ref<HTMLElement | null>(null)

// the signed-in analyst, when the app's store is there (a component mounted on its own has none)
const me = getActivePinia() ? (useAuthStore().userName ?? "") : ""

/** A run's id cut to its first characters, as a handle to tell the rows apart; the whole id is the row's title. */
function shortId(id: string): string {
	return id.slice(0, 6) // rb-allow-slice: a run's short handle; the whole id is the element's title, and the Run log's "Copy id"
}

/** When a run started, short: "today 10:31" for a run of today, else its day and time; the title holds it whole. */
function whenText(local: string, today: string): string {
	const [day, time = ""] = local.split(" ")
	if (!day) return ""
	const hm = time.split(":").slice(0, 2).join(":") // rb-allow-slice: hours and minutes of a time (the seconds are in the title)
	return day === today ? `today ${hm}` : `${day} ${hm}`
}

const allRows = computed(() => {
	const today = clockText(new Date().toISOString())?.local.split(" ")[0] ?? ""
	return history.value.map(r => {
		const row = recentRunRow(r)
		const meta = [visibleText(row.name)]
		if (r.alert_id) meta.push(`alert #${r.alert_id}`)
		if (r.created_by) meta.push(visibleText(r.created_by))
		return {
			runId: r.run_id,
			short: shortId(r.run_id),
			view: row.view,
			time: row.time,
			when: whenText(row.time?.local ?? "", today),
			metaText: meta.join(" · "),
			// the same count Recent runs gives: blocks OK (previewed, for a dry run) of the run's blocks
			progress: `${r.ok_count} of ${r.node_count}`,
			simulated: r.simulated === true,
			needsResume: r.needs_resume === true,
			name: typeof r.playbook_name === "string" ? r.playbook_name.trim() : "",
			alertId: r.alert_id ?? null,
			by: r.created_by ?? ""
		}
	})
})

/** "+" after a count while older runs can still be loaded, as the Library's Recent runs says it. */
const more = computed(() => (historyView(unref(historyState), history.value.length).canLoadOlder ? "+" : ""))

type FilterKey = "all" | "playbook" | "alert" | "mine"
const filter = ref<FilterKey>("all")
const filters = computed(() => {
	const rows = allRows.value
	const out: { key: FilterKey; label: string; rows: typeof rows }[] = [{ key: "all", label: "All", rows }]
	const name = (pbName?.value ?? "").trim()
	if (name) out.push({ key: "playbook", label: "This playbook", rows: rows.filter(r => r.name === name) })
	const alert = launchedAlertId?.value ?? null
	if (alert) out.push({ key: "alert", label: "This alert", rows: rows.filter(r => r.alertId === alert) })
	if (me) out.push({ key: "mine", label: "Launched by me", rows: rows.filter(r => r.by === me) })
	return out
})
// a filter that no longer applies (the alert was cleared, the playbook lost its name) falls back to every run
const rows = computed(() => (filters.value.find(f => f.key === filter.value) ?? filters.value[0]).rows)
watch(filters, list => {
	if (!list.some(f => f.key === filter.value)) filter.value = "all"
})

function toggle() {
	if (open.value) close(true)
	else show()
}
function show() {
	open.value = true
	// read the runs again each time the list opens
	void loadHistory?.()
	// focus moves into the list, so the keyboard reaches its tabs and rows (two ticks: the popover mounts, then places)
	void nextTick(() => nextTick(() => panel.value?.focus()))
}
function close(refocus: boolean) {
	if (!open.value) return
	open.value = false
	if (refocus) void nextTick(() => button.value?.focus())
}
function onOutside(e: MouseEvent) {
	// the button toggles by itself; anywhere else closes, leaving focus where the click put it
	if (button.value && e.target instanceof Node && button.value.contains(e.target)) return
	close(false)
}
function pick(id: string) {
	openRun(id)
	close(true)
}

// Capture phase: Esc closes the list and goes no further, so it never also leaves the block or closes a pane
useEventListener(
	document,
	"keydown",
	(e: KeyboardEvent) => {
		if (e.key !== "Escape" || !open.value) return
		e.stopPropagation()
		e.preventDefault()
		close(true)
	},
	{ capture: true }
)
</script>

<style lang="scss">
// Not scoped: naive-ui teleports the popover to <body>; everything is under .rb-hist-pop.
.rb-hist-pop.n-popover {
	padding: 0;
	border-radius: var(--rb-r);
	background: transparent;
	box-shadow: none;
	color: var(--rb-fg);
	font-size: 13px;
	line-height: 1.35;
}
.rb-hist-pop {
	.rb-hist { min-width: 0; &:focus { outline: none; } }
	.rb-hist-rows {
		min-height: 0; max-height: min(420px, 60vh); /* rb-cap: the runs scroll inside */
		overflow-y: auto; scrollbar-width: thin; scrollbar-color: var(--rb-line) transparent;
	}
	.rb-hist-none { margin: 0; padding: 16px 12px; font-size: 12px; color: var(--rb-fg-2); }
	.rb-hist-row { flex-wrap: wrap; align-items: flex-start; row-gap: 0; }
	.rb-hist-top { flex: 1 1 0; display: flex; align-items: baseline; flex-wrap: wrap; column-gap: 8px; min-width: 0; }
	.rb-hist-meta { min-width: 0; font-size: 11px; line-height: 1.4; color: var(--rb-fg-2); overflow-wrap: anywhere; }
	.rb-hist-line { flex: 1 1 100%; display: flex; align-items: baseline; flex-wrap: wrap; gap: 2px 8px; min-width: 0; }
	.rb-hist-state { flex: 0 1 auto; max-width: 40%; }
	.rb-hist-progress { flex: none; min-width: 54px; padding-top: 2px; text-align: right; }
	.rb-hist-foot { align-items: flex-start; }
	.rb-hist-foot-note { flex: 1 1 180px; min-width: 0; padding-top: 3px; font-size: 11px; line-height: 1.4; color: var(--rb-fg-3); }
	.rb-hist-foot .rb-hist-more { margin-top: 0; max-width: 100%; }
}
</style>
