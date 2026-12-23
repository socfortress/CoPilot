<template>
	<div
		class="tn-node"
		:class="[`tn-${data.kind}`, { selected, 'dir-lr': direction === 'LR', 'tn-idle': dimmed }]"
		:style="scaleStyle"
		:data-level="level"
	>
		<!-- End receives the flow (target handle); Start sends it (source handle) — both facing the next rank. -->
		<Handle v-if="data.kind === 'end'" type="target" :position="endPos" class="tn-handle" />

		<!-- the pill: the icon, the name, and the one fact worth a glance (the alert Start runs on, how far the run got) -->
		<div class="tn-pill" data-test="tn-pill">
			<span class="tn-tile">
				<Icon :name="data.kind === 'start' ? 'carbon:play-filled-alt' : 'carbon:flag'" :size="13" />
			</span>
			<span class="tn-title">{{ data.kind === "start" ? "Start" : "End" }}</span>
			<template v-if="startView">
				<span class="tn-fact">
					<template v-if="startView.alertId !== null">· alert #{{ startView.alertId }}</template>
					<template v-else>· no alert</template>
				</span>
				<span v-if="startView.unsetCount" class="tn-mark tone-warning" role="img" :title="unsetText" :aria-label="unsetText">
					<Icon name="carbon:warning-alt" :size="12" />
				</span>
				<span v-if="runShown" class="tn-mark tone-success" role="img" title="The run started here" aria-label="The run started here">
					<Icon name="carbon:checkmark-filled" :size="14" />
				</span>
			</template>
			<template v-else-if="endView">
				<span v-if="endView.phase === 'running' && endView.progress" class="tn-fact tn-progress">
					{{ endView.progress.done }} / {{ endView.progress.total }}
				</span>
				<span
					v-if="endView.phase === 'outcome' && endView.outcome"
					class="tn-mark"
					:class="`tone-${endView.outcome.tone}`"
					role="img"
					:title="endView.outcome.text"
					:aria-label="endView.outcome.text"
				>
					<Icon :name="endView.outcome.icon" :size="14" />
				</span>
			</template>
		</div>

		<!--
			What the pill has no room for, shown beside it while the terminal is hovered, selected or has the keyboard focus:
			Start's alert, customer and run inputs; End's writes and changes before a run, its progress, its outcome after.
			(The same facts are in the Run pane and the Playbook tab; here they are one glance away on the canvas.)
		-->
		<div v-if="hasDetails" class="tn-details" data-test="tn-details">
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
					<span>{{ unsetText }}</span>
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
		</div>

		<Handle v-if="data.kind === 'start'" type="source" :position="startPos" class="tn-handle" />

		<!-- Start can add the first/next root block (shown on hover, selection or keyboard focus); End cannot. -->
		<button v-if="data.kind === 'start'" type="button" class="tn-add nodrag nopan nokey" title="Add a block" @click.stop="emitAdd" @dblclick.stop>
			<Icon name="carbon:add" :size="14" />
		</button>
	</div>
</template>

<script setup lang="ts">
// The canvas's Start and End anchors (D10, SOAR_BUILDER_DESIGN.md sections 3.1–3.2), drawn as the Console look's
// pills. Start has a source handle only and End a target handle only; neither can be deleted (Vue Flow is told so
// by the node's `deletable: false`). The pill says what a glance needs (Start: the alert; End: the run's progress or
// its outcome's icon); the rest of each terminal's view (Start's run inputs; End's writes and changes before a run and
// its outcome sentence after) opens beside the pill on hover, selection or keyboard focus.
// Below the Detail zoom the pill grows so it still reads (`zoom`, overlap.canvasScale): by a transform, so the box the
// builder places it by (and centres on the blocks) is the same at every zoom. It grows from the edge its port sits on,
// away from the blocks: the port, and the line that ends on it, never move (Vue Flow measures a handle again only when
// its node's box changes size, which this never does). A fit counts the growth (canvasFit.grownTerminal).
import type { LayoutDirection, TerminalView } from "./graphView"
import { Handle, Position } from "@vue-flow/core"
import { computed, inject } from "vue"
import Icon from "@/components/common/Icon.vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import Breakable from "./Breakable.vue"
import { canvasScale, cardLevel } from "./overlap"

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
		/** The canvas zoom: below the Detail level the pill grows with it, so it still reads. */
		zoom?: number
	}>(),
	{ direction: "TB", zoom: 1 }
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
const unsetText = computed(() => {
	const n = startView.value?.unsetCount ?? 0
	return `${n} input${n === 1 ? "" : "s"} not set`
})
const hasDetails = computed(() => !!startView.value || !!endView.value)

// The run on the canvas (read defensively: a terminal mounted outside the builder, a spec's, has no context)
const builder = inject(BuilderKey, null)
const runShown = computed(() => builder?.canvasReadOnly?.value === true && (builder?.runNodes?.value?.length ?? 0) > 0)
// End steps back while the run has not reached it
const dimmed = computed(() => endView.value?.phase === "running")

const level = computed(() => cardLevel(props.zoom))
const scaleStyle = computed(() => ({ "--rb-cz": String(canvasScale(props.zoom)) }))
</script>

<style scoped lang="scss">
/* The terminal's box is the pill at 100%: the builder places and centres it by this box at every zoom. */
.tn-node {
	--cat: var(--rb-cat-start);
	--cat-ink: var(--rb-ink-success);
	position: relative;
	width: max-content;
	max-width: 340px;
	color: var(--rb-fg);
	font-size: 12px;
	line-height: 1.3;

	&.tn-start {
		--cat: var(--rb-cat-start);
		--cat-ink: var(--rb-ink-success);
	}
	&.tn-end {
		--cat: var(--rb-cat-end);
		--cat-ink: var(--rb-fg-2);
	}
}

/* the pill: 30px, on the pane plane; below the Detail zoom it grows from its port's edge, away from the blocks (the
   box above stays) */
.tn-pill {
	display: flex;
	align-items: center;
	justify-content: center;
	gap: 6px;
	min-height: 30px;
	padding: 2px 12px;
	border: 1px solid var(--rb-line);
	border-radius: 15px;
	background: var(--rb-pane);
	font-weight: 600;
	transform: scale(var(--rb-cz, 1));
	transform-origin: center bottom;
}
.tn-node.tn-end .tn-pill {
	transform-origin: center top;
}
.tn-node.dir-lr .tn-pill {
	transform-origin: right center;
}
.tn-node.tn-end.dir-lr .tn-pill {
	transform-origin: left center;
}
.tn-node.selected .tn-pill {
	border-color: var(--primary-color);
	box-shadow: 0 0 0 3px color-mix(in srgb, var(--primary-color) 24%, transparent);
}
/* End while the run has not reached it */
.tn-node.tn-idle .tn-pill {
	opacity: 0.5;
}
.tn-tile {
	display: inline-flex;
	align-items: center;
	flex-shrink: 0;
	color: var(--cat-ink);
}
.tn-title {
	font-weight: 600;
}
.tn-fact {
	min-width: 0;
	overflow-wrap: anywhere;
	font-weight: 600;
}
/* "Start · alert #5" reads as one phrase: its dot sits a space from the name, not a whole gap */
.tn-start .tn-fact {
	margin-left: -3px;
}
.tn-progress {
	font-family: var(--rb-mono);
	font-size: 11px;
	font-weight: 500;
	color: var(--rb-fg-2);
}
.tn-mark {
	display: inline-flex;
	align-items: center;
	flex-shrink: 0;
	&.tone-success { color: var(--rb-ink-success); }
	&.tone-error { color: var(--rb-ink-error); }
	&.tone-warning { color: var(--rb-ink-warning); }
	&.tone-info { color: var(--rb-ink-info); }
	&.tone-muted { color: var(--rb-fg-2); }
}

/* the details: a small floating panel beside the pill (right of it; under it when the flow runs left to right),
   shown on hover, selection or keyboard focus; it grows with the pill, from the side nearest to it, level with the
   grown pill's middle (--mid: how far that moved from the box's middle, up or left for Start, down or right for End) */
.tn-details {
	--mid: calc(-50% * (var(--rb-cz, 1) - 1));
	position: absolute;
	left: calc(100% + 10px + 50% * (var(--rb-cz, 1) - 1));
	top: calc(50% + var(--mid));
	z-index: 4;
	display: none;
	flex-direction: column;
	gap: 6px;
	width: max-content;
	max-width: 280px;
	padding: 8px 10px;
	border: 1px solid var(--rb-line);
	border-radius: var(--rb-r);
	background: var(--rb-raise);
	box-shadow: var(--rb-ov-shadow);
	font-size: 12px;
	line-height: 1.4;
	font-weight: 400;
	transform: translateY(-50%) scale(var(--rb-cz, 1));
	transform-origin: left center;
	cursor: default;
}
.tn-node.tn-end .tn-details {
	--mid: calc(50% * (var(--rb-cz, 1) - 1));
}
.tn-node.dir-lr .tn-details {
	left: calc(50% + var(--mid));
	top: calc(100% + 10px + 50% * (var(--rb-cz, 1) - 1));
	transform: translateX(-50%) scale(var(--rb-cz, 1));
	transform-origin: center top;
}
/* (keyboard focus shows them too: ResponseBuilder's canvas rules, where Vue Flow's node wrapper is in reach) */
.tn-node:hover .tn-details,
.tn-node.selected .tn-details {
	display: flex;
}

.tn-sub {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 8px;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	color: var(--rb-fg-2);
}
.tn-alert {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 12px;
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
	font-size: 11px;
	color: var(--rb-fg-2);
}

.tn-rows {
	display: flex;
	flex-direction: column;
	gap: 3px;
	padding-top: 6px;
	border-top: 1px solid var(--rb-hair);
}
.tn-row {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 2px 8px;
	min-width: 0;
}
.tn-row-k {
	flex-shrink: 0;
	font-size: 11px;
	color: var(--rb-fg-2);
}
.tn-row-v {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	color: var(--rb-fg);
}
.tn-unset {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	font-size: 11px;
	color: var(--rb-ink-warning);
}

.tn-chips {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
}
.tn-chip {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	min-width: 0;
	min-height: 20px;
	overflow-wrap: anywhere;
	padding: 1px 7px;
	border-radius: var(--rb-rs);
	font-size: 11px;
	font-weight: 500;
	color: var(--rb-fg-2);
	background: var(--rb-fill);
	/* the same tones as the top bar and End panel chips (a close red, egress and loop writes amber) */
	&.tone-primary { color: var(--rb-ink-primary); background: color-mix(in srgb, var(--primary-color) 14%, transparent); }
	&.tone-warning { color: var(--rb-ink-warning); background: color-mix(in srgb, var(--warning-color) 14%, transparent); }
	&.tone-error { color: var(--rb-ink-error); background: color-mix(in srgb, var(--error-color) 16%, transparent); }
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

/* the port: a point on the edge the flow uses (which never moves: see the pill), so a line meets the pill at every zoom
   without Vue Flow measuring it again; the ring drawn on it, grown with the pill, is also what the pointer grabs */
.tn-handle {
	--pt: var(--rb-edge);
	z-index: 1;
	width: 1px;
	min-width: 0;
	height: 1px;
	min-height: 0;
	border: none;
	background: transparent;
	&::after {
		content: "";
		position: absolute;
		left: 50%;
		top: 50%;
		box-sizing: border-box;
		width: calc(9px * var(--rb-cz, 1));
		height: calc(9px * var(--rb-cz, 1));
		border: calc(1.5px * var(--rb-cz, 1)) solid var(--pt);
		border-radius: 50%;
		background: var(--rb-body);
		transform: translate(-50%, -50%);
	}
}
.tn-node.selected .tn-handle {
	--pt: var(--primary-color);
}
/* Overview: the ports are not drawn (they stay in place: the connections still start and end on them) */
.tn-node[data-level="overview"] .tn-handle {
	opacity: 0;
}

/* Start's "+" (a primary disc under the pill, clear of the port), hidden until the anchor is hovered, selected or
   keyboard-focused */
.tn-add {
	position: absolute;
	left: 50%;
	/* 9px (grown with the pill) under the pill's edge */
	bottom: calc(-9px * var(--rb-cz, 1) - 18px);
	transform: translateX(-50%) scale(var(--rb-cz, 1));
	transform-origin: center top;
	display: flex;
	align-items: center;
	justify-content: center;
	width: 18px;
	height: 18px;
	padding: 0;
	border-radius: 50%;
	border: none;
	background: var(--primary-color);
	color: var(--rb-on-primary);
	cursor: pointer;
	opacity: 0;
	pointer-events: none;
	transition: opacity 0.12s;
	z-index: 3;
	&:hover {
		background: color-mix(in srgb, var(--primary-color) 88%, #fff);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 2px;
		opacity: 1;
		pointer-events: auto;
	}
}
/* left-to-right: the "+" moves to Start's right edge, where its source handle now faces */
.tn-node.dir-lr .tn-add {
	left: auto;
	bottom: auto;
	right: calc(-9px * var(--rb-cz, 1) - 18px);
	top: 50%;
	transform: translateY(-50%) scale(var(--rb-cz, 1));
	transform-origin: left center;
}
.tn-node:hover .tn-add,
.tn-node.selected .tn-add {
	opacity: 1;
	pointer-events: auto;
}
/* while the anchor is hovered, the gap between the pill and the disc is part of it, so the pointer can reach the disc */
.tn-node.tn-start:hover::before {
	content: "";
	position: absolute;
	left: calc(50% - 16px * var(--rb-cz, 1));
	top: 100%;
	width: calc(32px * var(--rb-cz, 1));
	height: calc(30px * var(--rb-cz, 1));
}
.tn-node.tn-start.dir-lr:hover::before {
	left: 100%;
	top: calc(50% - 16px * var(--rb-cz, 1));
	width: calc(30px * var(--rb-cz, 1));
	height: calc(32px * var(--rb-cz, 1));
}
</style>
