<template>
	<div ref="rootEl" class="rb-fmap" role="group" aria-label="Flow map" data-test="flow-map">
		<!-- the width the map has (its scrollbar left out): measured on a box its content never sizes -->
		<div ref="rulerEl" class="rb-fmap-ruler" aria-hidden="true" />
		<p v-if="!layout.boxes.length" class="rb-fmap-none">No blocks on the canvas.</p>
		<div v-else class="rb-fmap-stage" :style="{ width: `${layout.width}px`, height: `${layout.height}px` }">
			<svg class="rb-fmap-edges" :width="layout.width" :height="layout.height" :viewBox="`0 0 ${layout.width} ${layout.height}`" aria-hidden="true">
				<path v-for="p in paths" :key="p.id" :d="p.d" :class="p.cls" />
			</svg>
			<!-- Start: where the run begins; not a step -->
			<span v-if="startBox" class="rb-fmap-term rb-fmap-term--start" :style="boxStyle(startBox)" title="Start" data-test="fmap-start">
				<Icon :name="rbIcon('carbon:play-filled-alt')" :size="11" />
			</span>
			<!-- the steps, in run order (so Tab walks them as the list does) -->
			<button
				v-for="b in stepBoxes"
				:key="b.box.id"
				:ref="el => setBoxEl(b.box.id, el)"
				type="button"
				class="rb-fmap-box"
				:class="[`is-${b.step.group}`, { 'is-sel': b.step.id === selectedId }]"
				:style="boxStyle(b.box)"
				:aria-label="b.name"
				:aria-current="b.step.id === selectedId ? 'step' : undefined"
				:data-test="`fmap-${b.step.id}`"
				@mouseenter="showPop(b.step.id, $event)"
				@mouseleave="hidePop()"
				@focus="showPop(b.step.id, $event)"
				@blur="hidePop(true)"
				@click="jump(b.step.id)"
			>
				<span class="rb-fmap-n">{{ b.step.n }}</span>
				<Icon v-if="b.step.status" :name="b.step.status.icon" :size="12" class="rb-fmap-i" />
			</button>
			<button
				v-if="endBox"
				type="button"
				class="rb-fmap-term rb-fmap-term--end"
				:style="boxStyle(endBox)"
				aria-label="End"
				title="End"
				data-test="fmap-end"
				@click="emit('jump', END_ID)"
			>
				<Icon name="carbon:flag" :size="11" />
			</button>
		</div>
		<!-- a box says a number and a state: what the block is opens beside it, on hover or keyboard focus. Its facts are the
		     list's own row (and the button's name), so a screen reader is told nothing twice -->
		<n-popover :show="!!pop" trigger="manual" :x="popAt.x" :y="popAt.y" placement="left" raw :show-arrow="false" class="rb-scope rb-fmap-pop">
			<div v-if="pop" class="rb-fmap-card" aria-hidden="true" data-test="fmap-pop" @mouseenter="keepPop" @mouseleave="hidePop()">
				<div class="rb-fmap-card-h">
					<span class="rbc-tile" :class="`rbc-cat-${pop.category}`"><Icon :name="pop.icon" :size="15" /></span>
					<div class="rb-fmap-card-t">
						<strong>{{ pop.name }}</strong>
						<span>{{ pop.sub }}</span>
					</div>
				</div>
				<div class="rb-fmap-card-s">
					<span class="rbc-tag" :class="pop.tag">
						<Icon v-if="pop.step.status" :name="pop.step.status.icon" :size="12" />
						{{ pop.step.status?.word ?? NOT_STARTED }}
					</span>
					<span class="rbc-mu3">Step {{ pop.step.n }}</span>
					<span v-if="pop.step.duration" class="rbc-mono rbc-mu3">{{ pop.step.duration }}</span>
				</div>
				<p v-if="pop.step.sub" class="rb-fmap-card-r" :class="`is-${pop.step.subTone}`">{{ visibleText(pop.step.sub) }}</p>
			</div>
		</n-popover>
	</div>
</template>

<script setup lang="ts">
// The expanded run's flow map: the playbook's graph drawn small from the canvas positions (runFlowMap.ts), read-only.
// Each block is a button carrying its step number and its state's icon, bordered in its state's colour, the selected
// one ringed; its accessible name is the block's name, its step and its state in words, and hovering or focusing it opens a
// small card with what the block is, its state, its duration and its result line. A click or
// Enter asks the list to jump to that step. Edges follow the run as the canvas's do, those from Start and to End
// included: taken in the success colour, not taken dashed, not reached yet stepped back.
import type { ComponentPublicInstance } from "vue"
import type { MapBox } from "./runFlowMap"
import type { RunStep } from "./runSteps"
import { useElementSize, useEventListener, useParentElement } from "@vueuse/core"
import { NPopover } from "naive-ui"
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { blockSubtitle } from "./blockNames"
import { categoryOf, launchedInputs } from "./blockView"
import { DERIVED_PREFIX, END_ID, spineRunState, START_ID } from "./graphView"
import { rbIcon } from "./icons"
import { flowMapLayout } from "./runFlowMap"
import { NOT_STARTED } from "./runSteps"
import { visibleText } from "./untrustedText"

const props = defineProps<{ steps: RunStep[]; selectedId: string | null }>()
const emit = defineEmits<{ jump: [id: string] }>()

const { flowNodes, flowEdges, edgeRunStates, layoutDirection, runStatus, playbookNames } = useBuilderContext()

/** The map's tallest graph before it scrolls, and its share of the column (the details keep the rest). */
const MAX_H = 356
const MIN_H = 160
const COLUMN_SHARE = 0.55
/** The map's width until it is measured. */
const FALLBACK_W = 300

// The map is fitted to boxes its own content never sizes (measuring its own box would feed the layout back into the
// measure): its width to a zero-height ruler inside it, its height to its share of the column it sits in.
const rootEl = ref<HTMLElement | null>(null)
const rulerEl = ref<HTMLElement | null>(null)
const { width: mapW } = useElementSize(rulerEl)
const { height: columnH } = useElementSize(useParentElement(rootEl))
// the height the graph is fitted to: what the map may take of its column (its CSS cap), never above MAX_H
const maxH = computed(() => (columnH.value > 0 ? Math.min(MAX_H, Math.max(MIN_H, Math.floor(columnH.value * COLUMN_SHARE) - 2)) : MAX_H))

// the flow edges only: a dashed data link (derived) is no path of the run
const mapEdges = computed(() => flowEdges.value.filter(e => !String(e.id).startsWith(DERIVED_PREFIX)))
const layout = computed(() =>
	flowMapLayout(
		flowNodes.value.map(n => ({
			id: n.id,
			x: n.position.x,
			y: n.position.y,
			terminal: n.id === START_ID ? ("start" as const) : n.id === END_ID ? ("end" as const) : null
		})),
		mapEdges.value.map(e => ({ id: e.id, source: e.source, target: e.target })),
		{ availW: mapW.value > 0 ? mapW.value : FALLBACK_W, maxH: maxH.value, direction: layoutDirection.value }
	)
)
const boxById = computed(() => new Map(layout.value.boxes.map(b => [b.id, b])))
const startBox = computed(() => boxById.value.get(START_ID) ?? null)
const endBox = computed(() => boxById.value.get(END_ID) ?? null)
const stepBoxes = computed(() =>
	props.steps.flatMap(step => {
		const box = boxById.value.get(step.id)
		if (!box) return []
		const name = `${visibleText(step.label)}, step ${step.n}, ${step.status?.word ?? NOT_STARTED}`
		return [{ step, box, name }]
	})
)

// How each edge fared in the run: the playbook's own by edgeRunStates, those from Start and to End by the block they
// join. A dry run takes no path: its edges stay as drawn, and "not reached yet" is a real run's alone.
const paths = computed(() => {
	const states = edgeRunStates.value
	const ends = new Map(mapEdges.value.map(e => [e.id, e]))
	const live = !!runStatus.value && runStatus.value.dry_run !== true
	const statusOf = (id: string) => props.steps.find(s => s.id === id)?.node.data.result?.status
	return layout.value.paths.map(p => {
		const e = ends.get(p.id)
		let st: string | null = states[p.id] ?? null
		if (e?.source === START_ID) st = live ? spineRunState("start", statusOf(e.target)) : null
		else if (e?.target === END_ID) st = live ? spineRunState("end", statusOf(e.source)) : null
		const cls = st === "taken" || st === "active" ? "is-taken" : st === "not-taken" || st === "closed" ? "is-off" : live ? "is-idle" : ""
		return { ...p, cls }
	})
})

// The hovered (or focused) box's card. One popover for the whole map, placed at the left of the box: a short wait before
// the first one, so crossing the map opens nothing; none between two boxes; a moment to reach the card itself.
const POP_IN_MS = 120
const POP_OUT_MS = 100
const popId = ref<string | null>(null)
const popAt = ref({ x: 0, y: 0 })
let popTimer: ReturnType<typeof setTimeout> | null = null
function popAfter(ms: number, then: () => void) {
	if (popTimer) clearTimeout(popTimer)
	popTimer = setTimeout(then, ms)
}
function showPop(id: string, evt: Event) {
	const el = evt.currentTarget as HTMLElement
	// a click focuses the box too: only the keyboard's focus opens the card
	if (evt.type === "focus" && !el.matches(":focus-visible")) return
	popAfter(popId.value ? 0 : POP_IN_MS, () => {
		const r = el.getBoundingClientRect()
		popAt.value = { x: Math.round(r.left), y: Math.round(r.top + r.height / 2) }
		popId.value = id
	})
}
function keepPop() {
	if (popTimer) clearTimeout(popTimer)
}
function hidePop(now = false) {
	popAfter(now ? 0 : POP_OUT_MS, () => (popId.value = null))
}
function jump(id: string) {
	hidePop(true)
	emit("jump", id)
}
// the card is placed on the page: a scroll would leave it behind
useEventListener(rootEl, "scroll", () => hidePop(true), { passive: true })
onBeforeUnmount(keepPop)

const TAG: Record<string, string> = { success: "rbc-tag--ok", warning: "rbc-tag--warn", error: "rbc-tag--err", info: "rbc-tag--info" }
const pop = computed(() => {
	const step = props.steps.find(s => s.id === popId.value)
	if (!step) return null
	const def = step.node.data.def
	const { app, action } = blockSubtitle(def, launchedInputs(step.node.data.result) ?? step.node.data.bindings ?? {}, { playbookNames: playbookNames?.value })
	return {
		step,
		name: visibleText(step.label),
		sub: [app, action].filter(Boolean).map(visibleText).join(" · "),
		icon: rbIcon(def.icon),
		category: categoryOf(def),
		tag: TAG[step.status?.tone ?? ""] ?? ""
	}
})

function boxStyle(b: MapBox) {
	return { left: `${b.x}px`, top: `${b.y}px`, width: `${b.w}px`, height: `${b.h}px` }
}

// the selected step's box stays in view when the map scrolls (a large graph)
const boxEls = new Map<string, HTMLElement>()
function setBoxEl(id: string, el: Element | ComponentPublicInstance | null) {
	if (el instanceof HTMLElement) boxEls.set(id, el)
	else boxEls.delete(id)
}
watch(
	() => props.selectedId,
	async id => {
		if (!id) return
		await nextTick()
		const root = rootEl.value
		const el = boxEls.get(id)
		if (!root || !el) return
		// scroll the map itself, never the page
		const top = el.offsetTop
		const left = el.offsetLeft
		if (top < root.scrollTop || top + el.offsetHeight > root.scrollTop + root.clientHeight) root.scrollTop = Math.max(0, top - root.clientHeight / 2)
		if (left < root.scrollLeft || left + el.offsetWidth > root.scrollLeft + root.clientWidth) root.scrollLeft = Math.max(0, left - root.clientWidth / 2)
	}
)
</script>

<style scoped lang="scss">
.rb-fmap {
	flex: none; position: relative; min-width: 0; max-height: min(380px, 55%); /* rb-cap: a large graph scrolls inside the map */
	overflow: auto; background: var(--rb-body); border-bottom: 1px solid var(--rb-hair); scrollbar-width: thin;
}
.rb-fmap-ruler { height: 0; }
.rb-fmap-none { margin: 0; padding: 16px 12px; font-size: 12px; color: var(--rb-fg-2); }
.rb-fmap-stage { position: relative; }
.rb-fmap-edges {
	position: absolute; left: 0; top: 0;
	path { fill: none; stroke: var(--rb-edge); stroke-width: 1.5; }
	.is-taken { stroke: color-mix(in srgb, var(--success-color) 70%, var(--rb-fg-3)); }
	.is-off { stroke-dasharray: 4 4; opacity: 0.55; }
	.is-idle { opacity: 0.6; }
}
.rb-fmap-box {
	position: absolute; display: flex; align-items: center; justify-content: center; gap: 4px; padding: 0;
	border: 1px solid var(--rb-line); border-radius: var(--rb-rs); background: var(--rb-raise); color: var(--rb-fg-2);
	font: 600 11px/1 var(--rb-mono); cursor: pointer;
	&:hover { background: color-mix(in srgb, var(--rb-fg) 8%, var(--rb-raise)); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
	.rb-fmap-i { flex: none; }
	&.is-ok .rb-fmap-i { color: var(--rb-ink-success); }
	&.is-would .rb-fmap-i, &.is-running .rb-fmap-i { color: var(--rb-ink-info); }
	&.is-failed { border-color: color-mix(in srgb, var(--error-color) 65%, transparent); .rb-fmap-i { color: var(--rb-ink-error); } }
	&.is-waiting { border-color: color-mix(in srgb, var(--warning-color) 70%, transparent); .rb-fmap-i { color: var(--rb-ink-warning); } }
	&.is-idle, &.is-closed { border-style: dashed; color: var(--rb-fg-3); }
	&.is-sel {
		border-style: solid; border-color: var(--primary-color); color: var(--rb-fg);
		box-shadow: 0 0 0 3px color-mix(in srgb, var(--primary-color) 24%, transparent);
	}
}
.rb-fmap-term {
	position: absolute; display: flex; align-items: center; justify-content: center; padding: 0; border: 1px solid var(--rb-line);
	border-radius: 10px; background: var(--rb-pane); color: var(--rb-fg-2);
}
.rb-fmap-term--start { color: var(--rb-ink-success); }
button.rb-fmap-term {
	cursor: pointer;
	&:hover { color: var(--rb-fg); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
}
</style>

<style lang="scss">
/* the box's card is drawn on the page's body, outside this component */
.rb-fmap-pop.n-popover {
	margin-right: 8px; padding: 0; border: 1px solid var(--rb-line); border-radius: var(--rb-r); background: var(--rb-raise);
	box-shadow: var(--rb-ov-shadow); color: var(--rb-fg);
}
.rb-fmap-card {
	display: flex; flex-direction: column; gap: 8px; width: 264px; padding: 10px 12px; font-size: 12px; line-height: 1.4; overflow-wrap: anywhere;
	.rb-fmap-card-h { display: flex; align-items: flex-start; gap: 10px; }
	.rb-fmap-card-t {
		display: flex; flex-direction: column; min-width: 0;
		strong { font-size: 13px; font-weight: 600; }
		span { font-size: 11px; color: var(--rb-fg-2); }
	}
	.rb-fmap-card-s { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; font-size: 11px; }
	.rb-fmap-card-r {
		margin: 0; padding-top: 8px; border-top: 1px solid var(--rb-hair); color: var(--rb-fg-2);
		&.is-error { color: var(--rb-ink-error); }
		&.is-warning { color: var(--rb-ink-warning); }
	}
}
</style>
