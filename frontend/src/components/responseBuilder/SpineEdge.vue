<template>
	<!-- Start → a root block, or a leaf block → End: the line every connection has, with no control of its own -->
	<g class="se-line">
		<BaseEdge :id :path :style="edgeStyle" />
	</g>
</template>

<script setup lang="ts">
import type { Position } from "@vue-flow/core"
import type { SpineRunState } from "./graphView"
// The Start / End anchors' connections (graphView.spineEdges), drawn as the playbook's own (PlaybookEdge) but only drawn:
// they are the canvas's, never the playbook's, so nothing on them can be deleted, inserted or selected. In a run the
// line goes with its block (graphView.spineRunState).
import { BaseEdge, getSmoothStepPath } from "@vue-flow/core"
import { computed } from "vue"
import { portOffset } from "./graphView"
import { canvasScale } from "./overlap"

defineOptions({ inheritAttrs: false })

const props = defineProps<{
	id: string
	sourceX: number
	sourceY: number
	targetX: number
	targetY: number
	sourcePosition?: Position
	targetPosition?: Position
	/** How the run on the canvas went through it; null = drawn as built. */
	runState?: SpineRunState | null
	/** The canvas zoom: below the Detail level the line grows with it, as every connection's does. */
	zoom?: number
}>()

const k = computed(() => canvasScale(props.zoom))
const path = computed(
	() =>
		getSmoothStepPath({
			sourceX: props.sourceX,
			sourceY: props.sourceY,
			sourcePosition: props.sourcePosition,
			targetX: props.targetX,
			targetY: props.targetY,
			targetPosition: props.targetPosition,
			borderRadius: 8 * k.value,
			offset: portOffset(props)
		})[0]
)
const edgeStyle = computed(() => {
	const base: Record<string, string> = {
		stroke: props.runState === "taken" ? "color-mix(in srgb, var(--success-color) 70%, var(--rb-fg-3))" : "var(--rb-edge)",
		strokeWidth: String(1.5 * k.value)
	}
	if (props.runState === "not-taken") {
		base.strokeDasharray = `${4 * k.value} ${4 * k.value}`
		base.opacity = "0.55"
	}
	if (props.runState === "idle") base.opacity = "0.6"
	return base
})
</script>
