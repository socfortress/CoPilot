<template>
	<div class="tn-node" :class="[`tn-${data.kind}`, { selected, 'dir-lr': direction === 'LR' }]">
		<!-- End receives the flow (target handle); Start sends it (source handle) — both facing the next rank. -->
		<Handle v-if="data.kind === 'end'" type="target" :position="endPos" class="tn-handle" />

		<div class="tn-head">
			<span class="tn-tile">
				<Icon :name="data.kind === 'start' ? 'carbon:play-filled-alt' : 'carbon:flag'" :size="16" />
			</span>
			<span class="tn-title">{{ data.kind === "start" ? "Start" : "End" }}</span>
		</div>

		<!-- Start: the alert and customer, then one row per set run input, then an "N not set" line. -->
		<template v-if="startView">
			<div class="tn-sub">
				<span v-if="startView.alertId !== null" class="tn-alert">
					#{{ startView.alertId }} <Breakable :text="startView.alertName" />
				</span>
				<span v-else class="tn-muted">No alert</span>
				<span v-if="startView.customer" class="tn-cust">
					<Icon name="carbon:enterprise" :size="11" /><Breakable :text="startView.customer" mono />
				</span>
			</div>
			<div v-if="startView.rows.length" class="tn-rows">
				<div v-for="row in startView.rows" :key="row.key" class="tn-row">
					<span class="tn-row-k">{{ row.label }}</span>
					<span class="tn-row-v"><Breakable :text="row.value" mono /></span>
				</div>
			</div>
			<div v-if="startView.unsetCount" class="tn-unset">
				<Icon name="carbon:warning-alt" :size="11" />
				<span>{{ startView.unsetCount }} input{{ startView.unsetCount === 1 ? "" : "s" }} not set</span>
			</div>
		</template>

		<!-- End: the writes/changes before a run, progress while it runs, the outcome sentence after. -->
		<template v-else-if="endView">
			<div v-if="endView.phase === 'outcome' && endView.outcome" class="tn-outcome" :class="`tone-${endView.outcome.tone}`">
				<Icon :name="endView.outcome.icon" :size="13" />
				<span>{{ endView.outcome.text }}</span>
			</div>
			<div v-else-if="endView.phase === 'running' && endView.progress" class="tn-sub">
				<span>Running — {{ endView.progress.done }} / {{ endView.progress.total }}</span>
			</div>
			<template v-else>
				<div v-if="endView.chips.length" class="tn-chips">
					<span v-for="c in endView.chips" :key="c.key" class="tn-chip" :class="`tone-${c.tone}`">
						<Icon :name="c.icon" :size="11" />
						<span>{{ c.text }}</span>
					</span>
				</div>
				<div v-else class="tn-muted">No blocks yet</div>
			</template>
		</template>

		<Handle v-if="data.kind === 'start'" type="source" :position="startPos" class="tn-handle" />

		<!-- Start can add the first/next root block (shown on hover, selection or keyboard focus); End cannot. -->
		<button v-if="data.kind === 'start'" type="button" class="tn-add nodrag nopan nokey" title="Add a block" @click.stop="emitAdd" @dblclick.stop>
			<Icon name="carbon:add" :size="14" />
		</button>
	</div>
</template>

<script setup lang="ts">
// The canvas's Start and End anchors (D10, SOAR_BUILDER_DESIGN.md sections 3.1–3.2). Start holds the run's
// inputs and has a source handle only; End holds the writes/changes before a run and the outcome after, and
// has a target handle only. Neither can be deleted (Vue Flow is told so by the node's `deletable: false`).
import type { LayoutDirection, TerminalView } from "./graphView"
import { Handle, Position } from "@vue-flow/core"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import Breakable from "./Breakable.vue"

// Vue Flow hands every node slot its position, dimensions and handlers; none belong on the card's DOM.
defineOptions({ inheritAttrs: false })

const props = withDefaults(
	defineProps<{
		id: string
		data: { kind: "start" | "end" }
		selected?: boolean
		view?: TerminalView | null
		/** D12: the canvas flow direction — Start's source / End's target handle faces the next rank. */
		direction?: LayoutDirection
	}>(),
	{ direction: "TB" }
)

// D11: Start's "+" opens the block menu below it; the new block is placed as a root (Start anchors only).
const emit = defineEmits<{ (e: "add-after", payload: { id: string; x: number; y: number }): void }>()
// Start sends the flow onward (source handle); End receives it (target handle). Both face the next rank:
// down/up for top-to-bottom, right/left for left-to-right.
const startPos = computed(() => (props.direction === "LR" ? Position.Right : Position.Bottom))
const endPos = computed(() => (props.direction === "LR" ? Position.Left : Position.Top))

function emitAdd(evt: MouseEvent) {
	const host = (evt.currentTarget as HTMLElement).closest(".tn-node") as HTMLElement | null
	const r = host?.getBoundingClientRect()
	// Open the first/next root block where the "+" sits: below Start for top-to-bottom, to its right for
	// left-to-right — matching the source handle this card's `direction` now faces.
	if (props.direction === "LR") {
		emit("add-after", { id: props.id, x: r ? r.right : evt.clientX, y: r ? r.top + r.height / 2 : evt.clientY })
		return
	}
	emit("add-after", { id: props.id, x: r ? r.left + r.width / 2 : evt.clientX, y: r ? r.bottom : evt.clientY })
}

const startView = computed(() => (props.view && props.view.kind === "start" ? props.view : null))
const endView = computed(() => (props.view && props.view.kind === "end" ? props.view : null))
</script>

<style scoped lang="scss">
.tn-node {
	--cat: var(--rb-cat-start);
	width: max-content;
	min-width: 220px;
	max-width: 340px;
	padding: 11px 12px;
	border-radius: 12px;
	background: var(--rb-surface);
	color: var(--rb-fg);
	border: 1px solid var(--rb-line);
	box-shadow:
		inset 0 3px 0 var(--cat),
		var(--rb-card-shadow);
	font-size: 12.5px;
	line-height: 1.45;
	display: flex;
	flex-direction: column;
	gap: 7px;

	&.tn-start {
		--cat: var(--rb-cat-start);
	}
	&.tn-end {
		--cat: var(--rb-cat-end);
	}
	&.selected {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
	}
}

.tn-head {
	display: flex;
	align-items: center;
	gap: 8px;
}
.tn-tile {
	display: flex;
	align-items: center;
	justify-content: center;
	flex-shrink: 0;
	width: 30px;
	height: 30px;
	border-radius: 7px;
	color: color-mix(in srgb, var(--cat) 55%, var(--rb-fg));
	background: color-mix(in srgb, var(--cat) var(--rb-tint), transparent);
}
.tn-title {
	font-size: 13px;
	font-weight: 600;
}

.tn-sub {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 8px;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11.5px;
	color: var(--rb-fg-2);
}
.tn-alert {
	min-width: 0;
	overflow-wrap: anywhere;
	font-weight: 600;
	color: var(--rb-fg);
}
.tn-cust {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	min-width: 0;
	overflow-wrap: anywhere;
}
.tn-muted {
	font-size: 11.5px;
	color: var(--rb-fg-2);
}

.tn-rows {
	display: flex;
	flex-direction: column;
	gap: 3px;
	padding-top: 6px;
	border-top: 1px solid var(--rb-line);
}
.tn-row {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 4px 8px;
	min-width: 0;
}
.tn-row-k {
	flex-shrink: 0;
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-fg-2);
}
.tn-row-v {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 12px;
	color: var(--rb-fg);
}
.tn-unset {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	font-size: 11.5px;
	color: var(--rb-ink-warning);
}

.tn-chips {
	display: flex;
	flex-wrap: wrap;
	gap: 5px;
}
.tn-chip {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	min-width: 0;
	overflow-wrap: anywhere;
	padding: 1px 8px;
	border-radius: 999px;
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-fg-2);
	background: var(--rb-sunken);
	/* the same tones as the top bar and End panel chips (a close red, egress and loop writes amber) */
	&.tone-primary { color: var(--rb-ink-primary); background: color-mix(in srgb, var(--primary-color) 14%, transparent); }
	&.tone-warning { color: var(--rb-ink-warning); background: color-mix(in srgb, var(--warning-color) 14%, transparent); }
	&.tone-error { color: var(--rb-ink-error); background: color-mix(in srgb, var(--error-color) 14%, transparent); }
}
.tn-outcome {
	display: flex;
	align-items: flex-start;
	gap: 5px;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 12px;
	font-weight: 600;
	&.tone-success { color: var(--rb-ink-success); }
	&.tone-error { color: var(--rb-ink-error); }
	&.tone-warning { color: var(--rb-ink-warning); }
	&.tone-info { color: var(--rb-ink-info); }
	&.tone-muted { color: var(--rb-fg-2); }
}

.tn-handle {
	width: 10px;
	height: 10px;
	background: var(--cat);
	border: 2px solid var(--rb-surface);
}

/* Start's "+", hidden until the anchor is hovered, selected or keyboard-focused */
.tn-add {
	/* Beside the source handle, never over it (#1473): centred on the handle it covered the dot, so a hovered block
	   showed the + where you grab to drag a connection, and two existing blocks couldn't be joined from the bottom. */
	position: absolute;
	left: calc(50% + 14px);
	bottom: -11px;
	display: flex;
	align-items: center;
	justify-content: center;
	width: 22px;
	height: 22px;
	padding: 0;
	border-radius: 999px;
	border: 1px solid var(--rb-line);
	background: var(--rb-surface);
	color: var(--rb-fg-2);
	cursor: pointer;
	opacity: 0;
	pointer-events: none;
	box-shadow: var(--rb-card-shadow);
	transition: opacity 0.12s;
	z-index: 3;
	&:hover {
		color: var(--primary-color);
		border-color: var(--primary-color);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
		opacity: 1;
		pointer-events: auto;
	}
}
/* left-to-right: the "+" moves to Start's right edge, where its source handle now faces */
.tn-node.dir-lr .tn-add {
	left: auto;
	bottom: auto;
	right: -11px;
	top: calc(50% + 14px);
}
.tn-node:hover .tn-add,
.tn-node.selected .tn-add {
	opacity: 1;
	pointer-events: auto;
}
</style>
