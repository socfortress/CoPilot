<template>
	<div class="rb-libprev" role="region" :aria-label="`Preview of ${visibleText(name)}`" data-test="lib-preview">
		<!-- what the flow holds, as tags; the caller adds its own (what needs setup) through the `tags` slot,
		     and the lines that explain them through `notes` -->
		<p class="rb-libprev-facts" data-test="lib-preview-facts">
			<template v-if="state === 'ready'">
				<span class="rbc-tag">{{ blockCount }} block{{ blockCount === 1 ? "" : "s" }}</span>
				<span v-if="approvalCount" class="rbc-tag rbc-tag--warn">
					<Icon name="carbon:locked" :size="12" />
					{{ approvalCount }} approval{{ approvalCount === 1 ? "" : "s" }}
				</span>
			</template>
			<slot name="tags" />
		</p>
		<slot name="notes" />
		<p v-if="lastRun" class="rb-libprev-last" :title="lastRun.title" data-test="lib-preview-last-run">{{ lastRun.text }}</p>
		<p v-if="state === 'loading'" class="rb-libprev-note" role="status">Reading the playbook</p>
		<p v-else-if="state === 'error'" class="rb-libprev-note rb-libprev-error" role="alert">
			The playbook couldn't be read.
			<button type="button" class="rbc-btn rbc-btn--s rb-libprev-retry" data-test="lib-preview-retry" @click="read">Retry</button>
		</p>
		<template v-else>
			<p v-if="!boxes.length" class="rb-libprev-note">This playbook has no blocks.</p>
			<!-- the whole flow, drawn as wide as the card (as a zoomed-out canvas); only a very wide one scrolls sideways -->
			<div v-else ref="scroller" class="rbc-card rb-libprev-scroll" tabindex="0" :aria-label="`Flow of ${visibleText(name)}`">
				<div class="rb-libprev-fit" :style="{ width: `${Math.floor(size.w * scale)}px`, height: `${Math.ceil(size.h * scale)}px` }">
					<div class="rb-libprev-graph" :style="{ width: `${size.w}px`, height: `${size.h}px`, transform: `scale(${scale})` }">
						<svg class="rb-libprev-edges" :width="size.w" :height="size.h" :viewBox="`0 0 ${size.w} ${size.h}`" aria-hidden="true">
							<path v-for="e in lines" :key="e.key" :d="e.d" :class="{ 'br-failure': e.branch === 'failure' }" />
							<path v-for="e in spine" :key="e.key" :d="e.d" class="rb-libprev-spine" />
						</svg>
						<span v-for="e in labels" :key="e.key" class="rb-libprev-branch" :style="{ left: `${e.x}px`, top: `${e.y}px` }">
							{{ e.text }}
						</span>
						<span class="rb-libprev-end" data-test="lib-preview-start" :style="{ left: `${ends.start.x}px`, top: `${ends.start.y}px` }">
							<Icon name="carbon:play-filled-alt" :size="12" class="rb-libprev-go" />
							Start
						</span>
						<span class="rb-libprev-end" data-test="lib-preview-end" :style="{ left: `${ends.end.x}px`, top: `${ends.end.y}px` }">
							<Icon name="carbon:flag" :size="12" />
							End
						</span>
						<div
							v-for="b in boxes"
							:key="b.id"
							class="rb-libprev-node"
							:style="{ left: `${b.x}px`, top: `${b.y}px`, width: `${BOX.w}px`, minHeight: `${BOX.h}px` }"
						>
							<span class="rbc-tile rbc-tile--sm" :class="`rbc-cat-${b.category}`"><Icon :name="b.icon" :size="12" class="rb-libprev-icon" /></span>
							<span class="rb-libprev-name">{{ b.label }}</span>
							<Icon v-if="b.approval" name="carbon:locked" :size="12" class="rb-libprev-lock" />
							<span v-if="b.approval" class="rb-libprev-sr">needs approval</span>
						</div>
					</div>
				</div>
			</div>
		</template>
	</div>
</template>

<script setup lang="ts">
// A library row's preview: the playbook's flow, read only, drawn small in the library's preview column without loading
// it into the editor. The graph is read from the library (the same answer a load uses) and laid out in the order the
// editor's auto-arrange would give (layout.ts), each block a small card with its category tile, its name and a lock
// when it needs an approval, between Start and End. A flow wider than the column is scaled down to it, as a zoomed-out
// canvas is. Every string from the API is a text node (visibleText), never markup; nothing is clamped.
import type { PlaybookDetail } from "@/types/playbooks.d"
import { useElementSize } from "@vueuse/core"
import { computed, nextTick, ref, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { categoryOf, clockText, dayText } from "./blockView"
import { spineEnds } from "./graphView"
import { rbIcon } from "./icons"
import { arrange, GAPS } from "./layout"
import { visibleText } from "./untrustedText"

const props = defineProps<{ id: string; name: string }>()

const { nodeTypes } = useBuilderContext()

// two cards side by side fit the preview column (360px) without scrolling
const BOX = { w: 148, h: 36 }
const PAD = 12
/** A Start or End pill, and the space it takes above or below the blocks. */
const END_H = 24
const END_ROOM = END_H + 20
/** The smallest the flow is drawn: four blocks side by side still fit the column. */
const MIN_SCALE = 0.48
/** The space between two small cards: auto-arrange's gaps are sized for the editor's full cards. */
const GAP = { x: 12, y: 24 }
const SCALE = { x: (BOX.w + GAP.x) / (BOX.w + GAPS.TB.card), y: (BOX.h + GAP.y) / (BOX.h + GAPS.TB.row) }
const BRANCH_TEXT: Record<string, string> = { true: "true", false: "false", failure: "on failure" }

const state = ref<"loading" | "error" | "ready">("loading")
const playbook = ref<PlaybookDetail | null>(null)
let seq = 0
async function read() {
	const mine = ++seq
	state.value = "loading"
	try {
		const res = await Api.playbooks.libraryItem(props.id)
		if (mine !== seq) return
		playbook.value = res.data.playbook ?? null
		state.value = playbook.value ? "ready" : "error"
	} catch {
		if (mine === seq) state.value = "error"
	}
}
watch(() => props.id, read, { immediate: true })

/** When it last ran, as far as this analyst may see: the server's newest real run (a dry run isn't one). */
const lastRun = computed(() => {
	const run = playbook.value?.last_run
	const when = dayText(run?.at)
	if (!run || !when || state.value !== "ready") return null
	return { text: `Last run ${when}${run.simulated ? " · simulated" : ""}`, title: `UTC ${clockText(run.at)?.utc}` }
})

const defs = computed(() => new Map((nodeTypes?.value ?? []).map(t => [t.type, t])))
const graphNodes = computed(() => playbook.value?.graph?.nodes ?? [])
const graphEdges = computed(() => {
	const ids = new Set(graphNodes.value.map(n => n.id))
	return (playbook.value?.graph?.edges ?? []).filter(e => ids.has(e.source) && ids.has(e.target))
})

// laid out as auto-arrange lays the editor out (the stored positions belong to full-size cards), then drawn closer:
// every card has the same size, so the placed grid is regular and scaling it keeps the order and the alignment
const placed = computed(() => {
	const nodes = graphNodes.value.map(n => ({ id: n.id, data: { bindings: n.inputs, foreach: n.foreach ?? null } }))
	const sizes = new Map(nodes.map(n => [n.id, BOX]))
	const { positions } = arrange(nodes, graphEdges.value, { direction: "TB", sizes })
	const xs = Object.values(positions).map(p => p.x * SCALE.x)
	const ys = Object.values(positions).map(p => p.y * SCALE.y)
	const minX = xs.length ? Math.min(...xs) : 0
	const minY = ys.length ? Math.min(...ys) : 0
	const at = new Map<string, { x: number; y: number }>()
	for (const [id, p] of Object.entries(positions)) at.set(id, { x: Math.round(p.x * SCALE.x - minX) + PAD, y: Math.round(p.y * SCALE.y - minY) + PAD + END_ROOM })
	return at
})
const size = computed(() => {
	let w = 0
	let h = 0
	for (const p of placed.value.values()) {
		w = Math.max(w, p.x + BOX.w)
		h = Math.max(h, p.y + BOX.h)
	}
	return { w: w + PAD, h: h + END_ROOM + PAD }
})
const boxes = computed(() =>
	graphNodes.value
		.filter(n => placed.value.has(n.id))
		.map(n => {
			const def = defs.value.get(n.type)
			const at = placed.value.get(n.id) ?? { x: PAD, y: PAD }
			return {
				id: n.id,
				x: at.x,
				y: at.y,
				label: visibleText(n.name || def?.label || n.type),
				icon: rbIcon(def?.icon ?? "carbon:flow"),
				category: def ? categoryOf(def) : "investigate",
				approval: def?.risk === "change"
			}
		})
)
const lines = computed(() =>
	graphEdges.value.flatMap((e, i) => {
		const a = placed.value.get(e.source)
		const b = placed.value.get(e.target)
		if (!a || !b) return []
		const x1 = a.x + BOX.w / 2
		const y1 = a.y + BOX.h
		const x2 = b.x + BOX.w / 2
		const y2 = b.y
		const mid = Math.round((y1 + y2) / 2)
		return [{ key: `${e.source}-${e.target}-${i}`, d: x1 === x2 ? `M${x1} ${y1}V${y2}` : `M${x1} ${y1}V${mid}H${x2}V${y2}`, branch: e.branch ?? null, x: x2, y: mid }]
	})
)
// Start centred over the blocks the flow begins with, End under the ones it finishes on
const ends = computed(() => {
	const { roots, leaves } = spineEnds(graphNodes.value, graphEdges.value)
	const middle = (ids: readonly string[]) => {
		const xs = ids.flatMap(id => placed.value.get(id)?.x ?? [])
		return xs.length ? Math.round((Math.min(...xs) + Math.max(...xs) + BOX.w) / 2) : size.value.w / 2
	}
	return {
		roots,
		leaves,
		start: { x: middle(roots), y: PAD },
		end: { x: middle(leaves), y: size.value.h - PAD - END_H }
	}
})
const spine = computed(() => {
	const { roots, leaves, start, end } = ends.value
	const path = (x1: number, y1: number, x2: number, y2: number, mid: number) => (x1 === x2 ? `M${x1} ${y1}V${y2}` : `M${x1} ${y1}V${mid}H${x2}V${y2}`)
	return [
		...roots.flatMap(id => {
			const b = placed.value.get(id)
			return b ? [{ key: `start-${id}`, d: path(start.x, start.y + END_H, b.x + BOX.w / 2, b.y, start.y + END_H + 10) }] : []
		}),
		...leaves.flatMap(id => {
			const b = placed.value.get(id)
			return b ? [{ key: `end-${id}`, d: path(b.x + BOX.w / 2, b.y + BOX.h, end.x, end.y, end.y - 10) }] : []
		})
	]
})
const labels = computed(() =>
	lines.value.flatMap(l => (l.branch ? [{ key: l.key, branch: l.branch, text: BRANCH_TEXT[l.branch] ?? l.branch, x: l.x, y: l.y }] : []))
)

// Drawn as wide as the card at most. One too wide even at the smallest scale opens on its middle, where its first block
// is, with the rest a sideways scroll away; one that fits is centred by its margins.
const scroller = ref<HTMLElement | null>(null)
const { width: room } = useElementSize(scroller)
const scale = computed(() => (room.value > 0 ? Math.min(1, Math.max(MIN_SCALE, room.value / size.value.w)) : 1))
watch(
	[state, size, scale],
	() => {
		nextTick(() => {
			const el = scroller.value
			if (el) el.scrollLeft = Math.max(0, (el.scrollWidth - el.clientWidth) / 2)
		})
	},
	{ flush: "post" }
)

const blockCount = computed(() => boxes.value.length)
const approvalCount = computed(() => boxes.value.filter(b => b.approval).length)
</script>

<style scoped lang="scss">
.rb-libprev { display: flex; flex-direction: column; gap: 10px; width: 100%; min-width: 0; }
.rb-libprev-note { margin: 0; font-size: 12px; color: var(--rb-fg-2); }
.rb-libprev-last { margin: 0; font-size: 11px; color: var(--rb-fg-2); }
.rb-libprev-error { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; color: var(--rb-ink-error); }
.rb-libprev-facts {
	display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 0;
	&:empty { display: none; }
}
.rb-libprev-scroll {
	overflow-x: auto; background: var(--rb-body); scrollbar-width: thin; scrollbar-color: var(--rb-line) transparent;
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
}
.rb-libprev-fit { margin: 0 auto; }
.rb-libprev-graph { position: relative; transform-origin: 0 0; }
.rb-libprev-edges {
	position: absolute; left: 0; top: 0;
	path { fill: none; stroke: var(--rb-edge); stroke-width: 1; }
	path.br-failure { stroke: var(--rb-branch-failure); stroke-dasharray: 4 3; }
}
.rb-libprev-branch {
	position: absolute; transform: translate(-50%, -50%); padding: 0 6px; border: 1px solid var(--rb-line); border-radius: 999px;
	background: var(--rb-pane); color: var(--rb-fg-2); font-size: 11px; font-weight: 500; line-height: 16px;
}
.rb-libprev-end {
	position: absolute; display: flex; align-items: center; gap: 5px; height: 24px; padding: 0 12px; transform: translateX(-50%);
	border: 1px solid var(--rb-line); border-radius: 999px; background: var(--rb-pane); color: var(--rb-fg); font-size: 11px; font-weight: 600;
}
.rb-libprev-go { color: var(--rb-ink-success); }
/* a block, as the board's small card: its category tile, its name, a lock when it needs an approval */
.rb-libprev-node {
	position: absolute; display: flex; align-items: center; gap: 6px; padding: 4px 6px; border: 1px solid var(--rb-line);
	border-radius: var(--rb-r); background: var(--rb-raise); color: var(--rb-fg); font-size: 11px; font-weight: 600; line-height: 1.25;
	.rb-libprev-name { flex: 1 1 auto; min-width: 0; overflow-wrap: anywhere; }
	.rb-libprev-lock { flex-shrink: 0; color: var(--rb-ink-warning); }
}
.rb-libprev-sr {
	position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0; border: 0;
	overflow: hidden; /* rb-clip: sr-only, the lock icon's words for a screen reader */
	clip: rect(0, 0, 0, 0); /* rb-clip: sr-only */
	white-space: nowrap; /* rb-nowrap: sr-only */
}
</style>
