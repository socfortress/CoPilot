<template>
	<!-- the drawn edge: solid in the branch hue (true), dashed (false), dotted in the error hue (failure), else neutral;
	     DE-4: in a run, solid in the success tint where the run went, faded where it didn't, moving where it is now -->
	<g class="pe-line" :class="lineClass">
		<BaseEdge :id :path :marker-end :style="edgeStyle" />
	</g>

	<EdgeLabelRenderer>
		<!-- a wide, invisible hit area along the edge so hover reveals the controls without pixel-hunting -->
		<div
			class="pe-hit nodrag nopan"
			:style="hitStyle"
			@mouseenter="hovered = true"
			@mouseleave="hovered = false"
		/>
		<div class="pe-mid nodrag nopan" :style="midStyle" @mouseenter="hovered = true" @mouseleave="hovered = false">
			<!-- the True / False / On failure pill, and how a run took the edge (always in words) -->
			<span v-if="branchLabel" class="pe-pill" :class="pillClass">{{ branchLabel }}</span>
			<!-- DE-4: a True / False branch the run didn't go through (or whose next block was skipped anyway) says so in
			     words, beside its branch pill -->
			<span v-if="runPill" class="pe-pill pe-plain pe-run">{{ runPill }}</span>
			<!-- delete the edge, or insert a block on it — shown on hover or when the edge is selected -->
			<template v-if="hovered || selected">
				<button type="button" class="pe-btn pe-del" title="Delete this connection" aria-label="Delete this connection" @click.stop="onDelete?.(id)">
					<Icon name="carbon:close" :size="14" />
				</button>
				<button type="button" class="pe-btn pe-ins" title="Insert a block here" aria-label="Insert a block here" @click.stop="insertHere">
					<Icon name="carbon:add" :size="14" />
				</button>
			</template>
		</div>
	</EdgeLabelRenderer>
</template>

<script setup lang="ts">
import type { EdgeRunState } from "./failurePaths"
// A real playbook edge (D11, SOAR_BUILDER_DESIGN.md section 3.6): a smoothstep line with an arrow, a
// "True"/"False" pill for a Decision branch (CF-7: an "On failure" pill, dotted in the error hue, for a block's
// failure path, and the run's outcome in words: taken, not taken, or neither path), and — on hover or selection —
// a "×" that deletes it and a
// midpoint "+" that inserts a block between its ends. The delete/insert handlers arrive as plain props from
// the ResponseBuilder slot (which has builder access), so this component stays props-only and uncoupled.
// Derived (data-dependency) edges and the empty Start→End placeholder are the separate default edge type
// and never reach this component.
// DE-4 (section 3.6 / 8.6): the run's path on the edges. An edge the run went through is solid in a success tint
// (a failure path keeps its error hue, never success), one it didn't go through drops to 35% with "Not taken" in
// words, and one into a block running now moves (static under prefers-reduced-motion). Idle edges draw as before.
import { BaseEdge, EdgeLabelRenderer, getSmoothStepPath, Position } from "@vue-flow/core"
import { computed, ref } from "vue"
import Icon from "@/components/common/Icon.vue"
import { EDGE_RUN_LABEL, edgeRunPill } from "./failurePaths"

const props = defineProps<{
	id: string
	source: string
	target: string
	sourceX: number
	sourceY: number
	targetX: number
	targetY: number
	sourcePosition?: Position
	targetPosition?: Position
	data?: { branch?: string } | null
	selected?: boolean
	markerEnd?: string
	onDelete?: (id: string) => void
	onInsert?: (id: string, x: number, y: number) => void
	/** CF-7 / DE-4: how the run on the canvas took this edge (`failurePaths.edgeOutcomes`); null = drawn as before. */
	runState?: EdgeRunState | null
}>()

const hovered = ref(false)

const geometry = computed(() =>
	getSmoothStepPath({
		sourceX: props.sourceX,
		sourceY: props.sourceY,
		sourcePosition: props.sourcePosition ?? Position.Bottom,
		targetX: props.targetX,
		targetY: props.targetY,
		targetPosition: props.targetPosition ?? Position.Top
	})
)
const path = computed(() => geometry.value[0])
const labelX = computed(() => geometry.value[1])
const labelY = computed(() => geometry.value[2])

const BRANCH_STROKE: Record<string, string> = {
	true: "var(--rb-branch-true)",
	false: "var(--rb-branch-false)",
	failure: "var(--rb-branch-failure)"
}
const BRANCH_LABEL: Record<string, string> = { true: "True", false: "False" }
/** DE-4: the stroke of an edge the run went through (a success tint, toned toward the neutral edge ink). */
const TAKEN_STROKE = "color-mix(in srgb, var(--success-color) 70%, var(--rb-fg-3))"
const branch = computed(() => props.data?.branch ?? "")
const isFailure = computed(() => branch.value === "failure")
const branchLabel = computed(() => {
	const rs = props.runState ?? null
	if (isFailure.value) return EDGE_RUN_LABEL.failure[rs ?? "base"]
	if (branch.value) return Object.hasOwn(BRANCH_LABEL, branch.value) ? BRANCH_LABEL[branch.value] : ""
	return rs === "not-taken" || rs === "unknown" || rs === "closed" || rs === "held" ? EDGE_RUN_LABEL.plain[rs] : ""
})
const runPill = computed(() => edgeRunPill(branch.value, props.runState ?? null))
const faded = computed(() => props.runState === "not-taken" || props.runState === "closed" || props.runState === "held")
const lineClass = computed(() => ({
	"is-active": props.runState === "active",
	"is-taken": props.runState === "taken",
	"is-faded": faded.value
}))
const pillClass = computed(() => {
	const known = branch.value === "true" || branch.value === "false" || isFailure.value
	const rs = props.runState ?? null
	return [`pe-${known ? branch.value : "plain"}`, rs ? `is-${rs}` : ""]
})
const edgeStyle = computed(() => {
	const br = branch.value
	const stroke = Object.hasOwn(BRANCH_STROKE, br) ? BRANCH_STROKE[br] : "var(--rb-fg-3)"
	const base: Record<string, string> = { stroke, strokeWidth: props.selected ? "2.5" : "1.75" }
	if (br === "false") base.strokeDasharray = "6 3"
	if (br === "failure") base.strokeDasharray = "2 4"
	const rs = props.runState ?? null
	if (rs === "taken" || rs === "active") {
		// the run went (or is going) this way: solid; a failure path keeps its error hue, the rest take the success tint
		delete base.strokeDasharray
		base.stroke = br === "failure" ? stroke : TAKEN_STROKE
		base.strokeWidth = br === "failure" ? "3" : props.selected ? "2.5" : "2"
		if (rs === "active") base.strokeDasharray = "6 4"
	}
	if (faded.value) base.opacity = "0.35"
	if (rs === "unknown") base.opacity = "0.55"
	return base
})

const midStyle = computed(() => ({
	transform: `translate(-50%, -50%) translate(${labelX.value}px, ${labelY.value}px)`
}))
const hitStyle = computed(() => ({
	transform: `translate(-50%, -50%) translate(${labelX.value}px, ${labelY.value}px)`
}))

function insertHere(evt: MouseEvent) {
	props.onInsert?.(props.id, evt.clientX, evt.clientY)
}
</script>

<style scoped lang="scss">
/* DE-4: the run's path. BaseEdge draws a fragment, so the line is reached through this wrapper. */
.pe-line :deep(.vue-flow__edge-path) {
	transition:
		opacity 160ms ease,
		stroke 160ms ease,
		stroke-width 160ms ease;
}
.pe-line.is-active :deep(.vue-flow__edge-path) {
	animation: pe-flow 1s linear infinite;
}
@keyframes pe-flow {
	to {
		stroke-dashoffset: -20;
	}
}
@media (prefers-reduced-motion: reduce) {
	.pe-line :deep(.vue-flow__edge-path) {
		transition: none;
	}
	.pe-line.is-active :deep(.vue-flow__edge-path) {
		animation: none;
	}
}
/* the controls live in the EdgeLabelRenderer overlay; only the interactive bits take pointer events */
.pe-hit {
	position: absolute;
	width: 40px;
	height: 40px;
	border-radius: 999px;
	pointer-events: all;
	background: transparent;
}
.pe-mid {
	position: absolute;
	display: flex;
	align-items: center;
	gap: 5px;
	pointer-events: all;
}
.pe-pill {
	display: inline-flex;
	align-items: center;
	padding: 1px 8px;
	border-radius: 999px;
	font-size: 11px;
	font-weight: 600;
	line-height: 1.4;
	color: var(--rb-fg);
	border: 1px solid var(--rb-fg-3);
	background: var(--rb-surface);
	&.pe-true {
		color: var(--rb-ink-success);
		border-color: var(--rb-branch-true);
		background: color-mix(in srgb, var(--rb-branch-true) var(--rb-tint), var(--rb-surface));
	}
	&.pe-false {
		color: var(--rb-ink-extra1);
		border-color: var(--rb-branch-false);
		background: color-mix(in srgb, var(--rb-branch-false) var(--rb-tint), var(--rb-surface));
	}
	/* CF-7: an "On failure" pill, stronger once the run took it; a plain edge's pill only says what a failure did */
	&.pe-failure {
		color: var(--rb-ink-error);
		border-color: var(--rb-branch-failure);
		border-style: dashed;
		background: color-mix(in srgb, var(--rb-branch-failure) var(--rb-tint), var(--rb-surface));
		&.is-taken,
		&.is-active {
			border-style: solid;
			background: color-mix(in srgb, var(--rb-branch-failure) 28%, var(--rb-surface));
		}
	}
	&.pe-plain {
		color: var(--rb-fg-2);
		border-color: var(--rb-line);
	}
	/* DE-4: "Not taken" / "Next block skipped" beside a True / False pill: muted, dashed, never colour alone */
	&.pe-run {
		border-style: dashed;
	}
}
.pe-btn {
	display: inline-flex;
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
	box-shadow: var(--rb-card-shadow);
	&:hover {
		color: var(--primary-color);
		border-color: var(--primary-color);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
	&.pe-del:hover {
		color: var(--error-color);
		border-color: var(--error-color);
	}
}
</style>
