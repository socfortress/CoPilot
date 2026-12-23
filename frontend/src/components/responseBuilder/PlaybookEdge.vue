<template>
	<!-- the drawn edge: a 1.5px orthogonal line in the edge ink (a failure path dotted in the error hue);
	     DE-4: in a run, the success tint where the run went, dashed and stepped back where it didn't, moving where it is
	     now, stepped back where it has not been yet -->
	<g class="pe-line" :class="lineClass" :style="lineStyle">
		<BaseEdge :id :path :style="edgeStyle" />
	</g>

	<EdgeLabelRenderer>
		<!-- a wide, invisible hit area along the edge so hover reveals the controls without pixel-hunting -->
		<div
			class="pe-hit nodrag nopan"
			:style="hitStyle"
			@mouseenter="hovered = true"
			@mouseleave="hovered = false"
		/>
		<div class="pe-mid nodrag nopan" :class="{ 'is-idle': notReached }" :style="midStyle" @mouseenter="hovered = true" @mouseleave="hovered = false">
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
// A real playbook edge (D11, SOAR_BUILDER_DESIGN.md section 3.6), in the Console look: an orthogonal line with 8px
// corners between two ports (no arrowhead: the ports and the flow's direction say which way it goes), a
// "True"/"False" chip for a Decision branch (CF-7: an "On failure" chip, dotted in the error hue, for a block's
// failure path, and the run's outcome in words: taken, not taken, or neither path), and — on hover or selection —
// a "×" that deletes it and a
// midpoint "+" that inserts a block between its ends. The delete/insert handlers arrive as plain props from
// the ResponseBuilder slot (which has builder access), so this component stays props-only and uncoupled.
// Derived (data-dependency) edges and the empty Start→End placeholder are the separate default edge type
// and never reach this component.
// DE-4 (section 3.6 / 8.6): the run's path on the edges. An edge the run went through is solid in a success tint
// (a failure path keeps its error hue, never success) and its chip turns green, one it didn't go through is dashed at
// 55% with "Not taken" in words, one into a block running now moves (static under prefers-reduced-motion), and one a
// live run has not reached yet (`idle`) steps back to 60%. With no run, edges draw as built.
// Below the Detail zoom the line, its chips and its buttons grow (`zoom`, overlap.canvasScale), so they read on screen
// as they do at 100%.
import { BaseEdge, EdgeLabelRenderer, getSmoothStepPath, Position } from "@vue-flow/core"
import { computed, ref } from "vue"
import Icon from "@/components/common/Icon.vue"
import { EDGE_RUN_LABEL, edgeRunPill } from "./failurePaths"
import { portOffset } from "./graphView"
import { canvasScale } from "./overlap"

// Vue Flow hands every edge slot its nodes, handlers and styles too; with a fragment for a root none of them could land.
defineOptions({ inheritAttrs: false })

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
	/** A live run is on the canvas and has not reached this edge (it has no run state): drawn stepped back. */
	idle?: boolean
	/** The canvas zoom: below the Detail level the line and its chips grow with it. */
	zoom?: number
}>()

const hovered = ref(false)

/** How much the line, its chips and its buttons grow at this zoom (1 at the Detail level). */
const k = computed(() => canvasScale(props.zoom))
/** A length in canvas px at this zoom, as SVG takes it: at most 2 decimals. */
function px(n: number): string {
	return String(Math.round(n * k.value * 100) / 100)
}
/** The corners' radius, in px at 100%. */
const CORNER = 8

const geometry = computed(() =>
	getSmoothStepPath({
		sourceX: props.sourceX,
		sourceY: props.sourceY,
		sourcePosition: props.sourcePosition ?? Position.Bottom,
		targetX: props.targetX,
		targetY: props.targetY,
		targetPosition: props.targetPosition ?? Position.Top,
		borderRadius: CORNER * k.value,
		offset: portOffset(props)
	})
)
const path = computed(() => geometry.value[0])
const labelX = computed(() => geometry.value[1])
const labelY = computed(() => geometry.value[2])

/** The edge ink every connection is drawn in; only a failure path has a hue of its own. */
const EDGE_STROKE = "var(--rb-edge)"
const FAILURE_STROKE = "var(--rb-branch-failure)"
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
/** A live run is on the canvas and has said nothing of this edge yet: its line and its chip step back. */
const notReached = computed(() => props.idle === true && !props.runState)
const faded = computed(() => props.runState === "not-taken" || props.runState === "closed" || props.runState === "held")
const lineClass = computed(() => ({
	"is-active": props.runState === "active",
	"is-taken": props.runState === "taken",
	"is-faded": faded.value,
	"is-idle": notReached.value
}))
const pillClass = computed(() => {
	const known = branch.value === "true" || branch.value === "false" || isFailure.value
	const rs = props.runState ?? null
	return [`pe-${known ? branch.value : "plain"}`, rs ? `is-${rs}` : ""]
})
const edgeStyle = computed(() => {
	const failure = isFailure.value
	const base: Record<string, string> = { stroke: failure ? FAILURE_STROKE : EDGE_STROKE, strokeWidth: px(props.selected ? 2.5 : 1.5) }
	if (failure) base.strokeDasharray = `${px(2)} ${px(4)}`
	const rs = props.runState ?? null
	if (rs === "taken" || rs === "active") {
		// the run went (or is going) this way: solid; a failure path keeps its error hue, the rest take the success tint
		delete base.strokeDasharray
		base.stroke = failure ? FAILURE_STROKE : TAKEN_STROKE
		if (failure) base.strokeWidth = px(3)
		if (rs === "active") base.strokeDasharray = `${px(6)} ${px(4)}`
	}
	if (faded.value) {
		// the run did not go this way: dashed and stepped back (a failure path keeps its dots)
		if (!failure) base.strokeDasharray = `${px(4)} ${px(4)}`
		base.opacity = "0.55"
	}
	if (rs === "unknown") base.opacity = "0.55"
	// a live run has not reached it yet
	if (notReached.value) base.opacity = "0.6"
	return base
})

const lineStyle = computed(() => ({ "--rb-cz": String(k.value) }))
const midStyle = computed(() => ({
	"--rb-cz": String(k.value),
	"transform": `translate(-50%, -50%) translate(${labelX.value}px, ${labelY.value}px)`
}))
const hitStyle = computed(() => ({
	"--rb-cz": String(k.value),
	"transform": `translate(-50%, -50%) translate(${labelX.value}px, ${labelY.value}px)`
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
/* two dash periods (6 + 4, grown with the line), so the loop has no seam */
@keyframes pe-flow {
	to {
		stroke-dashoffset: calc(-20px * var(--rb-cz, 1));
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
	width: calc(40px * var(--rb-cz, 1));
	height: calc(40px * var(--rb-cz, 1));
	border-radius: 50%;
	pointer-events: all;
	background: transparent;
}
.pe-mid {
	position: absolute;
	display: flex;
	align-items: center;
	gap: calc(5px * var(--rb-cz, 1));
	pointer-events: all;
	/* a live run has not reached this edge: its chip steps back with its line (its ground stays solid, or the line would
	   show through its words) */
	&.is-idle .pe-pill {
		color: color-mix(in srgb, var(--rb-fg-2) 60%, var(--rb-body));
		border-color: color-mix(in srgb, var(--rb-line) 60%, var(--rb-body));
	}
}
/* a branch's label: a chip on the canvas ground, in the edge's words (grown with the line below the Detail zoom) */
.pe-pill {
	display: inline-flex;
	align-items: center;
	min-height: calc(20px * var(--rb-cz, 1));
	padding: 0 calc(8px * var(--rb-cz, 1));
	border-radius: calc(10px * var(--rb-cz, 1));
	font-size: calc(11px * var(--rb-cz, 1));
	font-weight: 500;
	line-height: 1.3;
	color: var(--rb-fg-2);
	border: calc(1px * var(--rb-cz, 1)) solid var(--rb-line);
	background: var(--rb-body);
	/* DE-4: the branch the run took: green line and words (the line's own colour says it too) */
	&.pe-true,
	&.pe-false {
		&.is-taken,
		&.is-active {
			color: var(--rb-ink-success);
			border-color: color-mix(in srgb, var(--success-color) 55%, transparent);
		}
	}
	/* CF-7: an "On failure" chip, stronger once the run took it; a plain edge's chip only says what a failure did */
	&.pe-failure {
		color: var(--rb-ink-error);
		border-color: color-mix(in srgb, var(--rb-branch-failure) 55%, transparent);
		border-style: dashed;
		&.is-taken,
		&.is-active {
			border-style: solid;
			border-color: var(--rb-branch-failure);
			background: color-mix(in srgb, var(--rb-branch-failure) 16%, var(--rb-body));
		}
	}
	/* DE-4: "Not taken" / "Next block skipped" beside a True / False chip: muted, dashed, never colour alone */
	&.pe-run {
		border-style: dashed;
	}
}
.pe-btn {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	width: calc(20px * var(--rb-cz, 1));
	height: calc(20px * var(--rb-cz, 1));
	padding: 0;
	border-radius: 50%;
	border: calc(1px * var(--rb-cz, 1)) solid var(--rb-line);
	background: var(--rb-raise);
	color: var(--rb-fg-2);
	cursor: pointer;
	/* the icon is sized in px: it grows with its button */
	:deep(svg) {
		width: calc(14px * var(--rb-cz, 1));
		height: calc(14px * var(--rb-cz, 1));
	}
	&:hover {
		color: var(--rb-ink-primary);
		border-color: var(--primary-color);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
	&.pe-del:hover {
		color: var(--rb-ink-error);
		border-color: var(--error-color);
	}
}
</style>
