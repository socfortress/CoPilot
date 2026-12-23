<template>
	<div class="rb-sdet">
		<div class="rbc-tabs rbc-tabs--sm" role="tablist" aria-label="Selected step">
			<button
				v-for="t in tabs"
				:id="`${UID}-tab-${t.key}`"
				:key="t.key"
				type="button"
				role="tab"
				class="rbc-tab"
				:aria-selected="tab === t.key ? 'true' : 'false'"
				:aria-controls="`${UID}-panel`"
				:data-test="`runx-tab-${t.key}`"
				@click="tab = t.key"
			>
				{{ t.label }}
			</button>
		</div>
		<div :id="`${UID}-panel`" class="rb-sdet-body" role="tabpanel" :aria-labelledby="`${UID}-tab-${tab}`" data-test="runx-panel">
			<p v-if="!step" class="rb-sdet-none">Select a step in the list or on the map to see its details.</p>

			<!-- details: who it ran as, what it ran, where its data comes from, when and for how long -->
			<dl v-else-if="tab === 'details'" class="rb-sdet-kvs">
				<div v-for="row in detailRows" :key="row.k" class="rbc-kv rb-sdet-kv">
					<dt class="rbc-mu">{{ row.k }}</dt>
					<dd class="rbc-mono rbc-t12" :title="row.title || undefined"><Breakable :text="row.v" /></dd>
				</div>
			</dl>

			<!-- inputs: what the block ran with (the run's own record), else what its bindings resolve to now -->
			<template v-else-if="tab === 'inputs'">
				<p v-if="!inputs.length" class="rb-sdet-none">{{ step.node.data.result ? "This block recorded no inputs." : "This block has no inputs set." }}</p>
				<dl v-else class="rb-sdet-inputs">
					<div v-for="row in inputs" :key="row.name" class="rb-sdet-input">
						<dt class="rbc-lb">{{ visibleText(row.name) }}</dt>
						<dd>
							<span class="rbc-mono rbc-t12 rb-sdet-value">{{ visibleText(row.value) }}</span>
							<span v-if="row.cut" class="rbc-mu3 rbc-t11">{{ row.cut }}</span>
							<span v-if="row.chip || row.untrusted" class="rb-sdet-tags">
								<span v-if="row.chip" class="rbc-tag">{{ visibleText(row.chip) }}</span>
								<span v-if="row.untrusted" class="rbc-tag rbc-tag--warn">
									<Icon name="carbon:warning-alt-filled" :size="11" />
									untrusted
								</span>
							</span>
						</dd>
					</div>
				</dl>
				<p v-if="inputs.length && !recorded" class="rb-sdet-note">
					{{ step.node.data.result ? "The run recorded no inputs for this block: these are its bindings as they resolve now." : "Not run yet: these are its bindings as they resolve now." }}
				</p>
			</template>

			<!-- JSON: the block's output as a tree (the result viewer's own) -->
			<template v-else-if="tab === 'json'">
				<p v-if="!step.node.data.result" class="rb-sdet-none">No result yet: this block has not run.</p>
				<p v-else-if="step.node.data.result.data == null" class="rb-sdet-none">This block returned no data.</p>
				<JsonTree v-else :key="step.id" variant="json" :data="step.node.data.result.data" :label="step.label" />
			</template>

			<!-- log: the run log held to this block -->
			<DebuggerPanel v-else variant="logs" />
		</div>
	</div>
</template>

<script setup lang="ts">
// The expanded run's right column, under the flow map: the selected step in four tabs. Details says who the block ran
// as, what it ran, how far its output is trusted, when and for how long (the run's own record); Inputs lists what it
// ran with; JSON is its output as the result viewer's tree; Log is the run log held to this block (DebuggerPanel's
// `logs`, which follows the selected block). Every value is a text node.
import type { RunStep } from "./runSteps"
import { computed, ref, useId } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { cardIdentifier, clockText, own, taintOf } from "./blockView"
import Breakable from "./Breakable.vue"
import DebuggerPanel from "./DebuggerPanel.vue"
import JsonTree from "./JsonTree.vue"
import { inputRowsOf } from "./nodeIo"
import { isPromptData } from "./promptExpiry"
import { entryInputs, viewedRunEntities } from "./runLog"
import { NOT_STARTED } from "./runSteps"
import { visibleText } from "./untrustedText"

const props = defineProps<{ step: RunStep | null }>()

const { nodes, nodeLabels, entities, runStatus, runNodes, replayRunId } = useBuilderContext()

const UID = `rb-sdet-${useId()}`

type TabKey = "details" | "inputs" | "json" | "log"
const tab = ref<TabKey>("details")
const tabs = computed<{ key: TabKey; label: string }[]>(() => [
	{ key: "details", label: props.step ? `Step ${props.step.n} · details` : "Details" },
	{ key: "inputs", label: "Inputs" },
	{ key: "json", label: "JSON" },
	{ key: "log", label: "Log" }
])

/** What the identifier input names, in a word. */
const IDENTIFIER_WORD: Readonly<Record<string, string>> = {
	artifact_name: "Artifact",
	action_name: "Action",
	action: "Action",
	shell: "Shell",
	playbook: "Playbook",
	workflow_id: "Workflow"
}
const TAINT_TEXT: Readonly<Record<string, string>> = {
	untrusted: "fetched, untrusted",
	trusted: "analyst-made, trusted",
	propagate: "as trusted as its inputs"
}

// the run's own values (its status's entities), never Run inputs edited since
const runEntities = computed(() => viewedRunEntities(runStatus.value, entities))

const detailRows = computed(() => {
	const s = props.step
	if (!s) return []
	const out: { k: string; v: string; title?: string }[] = []
	const def = s.node.data.def
	const r = s.node.data.result ?? null
	out.push({ k: "State", v: s.status?.word ?? NOT_STARTED })
	// who it ran as: an approved change runs as its approver; anything else as whoever launched the run
	const decidedBy: string = r?.decided_by || ""
	// (a block still waiting has run as nobody yet: an approval runs as whoever approves it)
	const waits = r?.status === "awaiting_approval" || r?.status === "awaiting_prompt"
	const ran = !!r && !waits && r.status !== "pending" && r.status !== "skipped" && (!!r.started_at || r.status === "ok" || r.status === "empty" || r.status === "error")
	const prompt = def.type === "prompt" || isPromptData(r?.data)
	if (r && decidedBy) {
		if (r.status === "denied") out.push({ k: "Denied by", v: decidedBy })
		else if (r.status === "cancelled") out.push({ k: "Cancelled by", v: decidedBy })
		else if (r.status === "ok" || r.status === "empty" || r.status === "error") out.push({ k: prompt ? "Answered by" : "Ran as", v: decidedBy })
		else out.push({ k: "Decided by", v: decidedBy })
	} else if (ran && runStatus.value?.created_by) {
		out.push({ k: "Ran as", v: runStatus.value.created_by })
	}
	out.push({ k: "Block", v: def.label })
	const identifier = cardIdentifier(def, s.node.data.bindings, r, nodeLabels.value, runEntities.value, { stored: !replayRunId.value })
	if (identifier && identifier.text) {
		out.push({ k: own(IDENTIFIER_WORD, identifier.input) ?? "Runs", v: identifier.text })
	}
	const taint = own(TAINT_TEXT, taintOf(def))
	// only what a block that ran gave back is its output (as under the result viewer)
	if (taint && r && (r.status === "ok" || r.status === "empty" || r.status === "error")) out.push({ k: "Output", v: taint })
	const started = clockText(r?.started_at)
	if (started) out.push({ k: "Started", v: started.local, title: `UTC ${started.utc}` })
	const finished = clockText(r?.finished_at)
	if (finished && s.settled) out.push({ k: "Finished", v: finished.local, title: `UTC ${finished.utc}` })
	if (s.duration) out.push({ k: "Duration", v: s.duration })
	return out
})

// The run's own record of what the block ran with (R21), each value with where it came from. Without one (an older
// run, or a block that has not run): the bindings resolved as the engine would (entryInputs), said as such.
const recordedRows = computed(() => {
	const s = props.step
	return s?.node.data.result ? inputRowsOf(s.node.data.result, nodeLabels.value) : []
})
const recorded = computed(() => recordedRows.value.length > 0)
const inputs = computed<{ name: string; value: string; cut: string; chip: string; untrusted: boolean }[]>(() => {
	const s = props.step
	if (!s) return []
	if (recorded.value) return recordedRows.value.map(r => ({ name: r.name, value: r.value, cut: r.cut, chip: r.chip, untrusted: r.untrusted }))
	const row = runNodes.value.find(n => n.node_id === s.id) ?? s.node.data.result ?? null
	const resultsById = Object.fromEntries(nodes.value.map(n => [n.id, n.data.result ?? null]))
	return entryInputs(row, s.node.data, { entities: runEntities.value, resultsById }).map(r => ({
		name: r.name,
		value: r.value,
		cut: "",
		chip: r.kind,
		untrusted: false
	}))
})
</script>

<style scoped lang="scss">
.rb-sdet { flex: 1 1 0; display: flex; flex-direction: column; min-width: 0; min-height: 160px; }
.rb-sdet-body { flex: 1 1 0; min-height: 0; overflow-y: auto; padding: 12px; scrollbar-width: thin; }
.rb-sdet-none, .rb-sdet-note { margin: 0; font-size: 12px; line-height: 1.45; color: var(--rb-fg-2); }
.rb-sdet-note { margin-top: 10px; color: var(--rb-fg-3); }
.rb-sdet-kvs { display: flex; flex-direction: column; gap: 6px; margin: 0; }
.rb-sdet-kv {
	align-items: flex-start; min-height: 22px;
	dt { flex: none; font-weight: 400; }
	dd { margin: 0; min-width: 0; text-align: right; overflow-wrap: anywhere; }
}
.rb-sdet-inputs { display: flex; flex-direction: column; gap: 10px; margin: 0; }
.rb-sdet-input {
	display: flex; flex-direction: column; gap: 3px; min-width: 0;
	dt { overflow-wrap: anywhere; }
	dd { display: flex; flex-direction: column; gap: 4px; margin: 0; min-width: 0; }
}
.rb-sdet-value { overflow-wrap: anywhere; white-space: pre-wrap; }
.rb-sdet-tags { display: flex; flex-wrap: wrap; gap: 4px; }
/* the block's log sits flush in the tab's body */
.rb-sdet-body :deep(.rb-dbg) { padding: 0; }
</style>
