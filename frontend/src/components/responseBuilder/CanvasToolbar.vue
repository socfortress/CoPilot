<template>
	<div ref="rootEl" class="rb-ct" role="toolbar" aria-label="Canvas controls">
		<button
			type="button"
			class="rb-ct-btn"
			:disabled="!nodes.length"
			title="Auto-arrange (Ctrl+Shift+F)"
			aria-label="Auto-arrange the blocks"
			@click="autoArrange"
		>
			<Icon name="carbon:network-3" :size="16" />
		</button>
		<button type="button" class="rb-ct-btn" :title="dirLabel" :aria-label="dirLabel" @click="toggleDirection">
			<Icon :name="layoutDirection === 'TB' ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="16" />
		</button>

		<span class="rb-ct-sep" aria-hidden="true" />

		<button type="button" class="rb-ct-btn" title="Zoom out (−)" aria-label="Zoom out" @click="zoomOut({ duration: 150 })">
			<Icon name="carbon:subtract-alt" :size="16" />
		</button>
		<span class="rb-ct-zoom" role="status" aria-live="polite" :aria-label="`Zoom ${zoomPct} percent`">{{ zoomPct }}%</span>
		<button type="button" class="rb-ct-btn" title="Zoom in (+)" aria-label="Zoom in" @click="zoomIn({ duration: 150 })">
			<Icon name="carbon:add-alt" :size="16" />
		</button>
		<button type="button" class="rb-ct-btn" title="Fit to view (Shift+1)" aria-label="Fit the response to view" @click="fitCanvas()">
			<Icon name="carbon:maximize" :size="16" />
		</button>

		<span class="rb-ct-sep" aria-hidden="true" />

		<button
			type="button"
			class="rb-ct-btn"
			:class="{ 'is-on': dataLinksVisible }"
			:aria-pressed="dataLinksVisible"
			:title="dataLinksVisible ? 'Hide data links' : 'Show data links'"
			:aria-label="dataLinksVisible ? 'Hide data links' : 'Show data links'"
			@click="toggleDataLinks"
		>
			<Icon name="carbon:link" :size="16" />
		</button>
		<button
			type="button"
			class="rb-ct-btn"
			:disabled="!nodes.length"
			:aria-expanded="goOpen"
			aria-haspopup="listbox"
			title="Go to block (G)"
			aria-label="Go to block"
			@click="toggleGo"
		>
			<Icon name="carbon:search" :size="16" />
		</button>

		<!-- Go to block: a small search over the blocks by name; Enter / click centres and pulses the chosen one. -->
		<div v-if="goOpen" class="rb-ct-go" role="dialog" aria-label="Go to block">
			<input
				ref="goInput"
				v-model="goQuery"
				class="rb-ct-go-input"
				type="text"
				role="combobox"
				placeholder="Go to block"
				aria-label="Search blocks by name"
				aria-autocomplete="list"
				:aria-expanded="goOpen"
				aria-controls="rb-ct-go-list"
				:aria-activedescendant="goResults.length ? optionId(goActive) : undefined"
				@keydown="onGoKeydown"
			/>
			<div id="rb-ct-go-list" ref="goListEl" class="rb-ct-go-list" role="listbox">
				<button
					v-for="(b, i) in goResults"
					:id="optionId(i)"
					:key="b.id"
					type="button"
					class="rb-ct-go-row"
					:class="{ active: i === goActive }"
					role="option"
					:aria-selected="i === goActive"
					@mouseenter="goActive = i"
					@click="pick(b.id)"
				>
					<Breakable :text="b.name" />
				</button>
				<div v-if="!goResults.length" class="rb-ct-go-empty">No block matches.</div>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
// The canvas toolbar (D12, SOAR_BUILDER_DESIGN.md section 8.2): auto-arrange, flow direction, zoom, fit, a
// data-links toggle and Go to block. It replaces Vue Flow's default <Controls>, and reads the canvas through
// useVueFlow (zoom/fit/viewport) and the builder through useBuilderContext, so it threads no props. Every
// string shown is text (visibleText / Breakable), never markup; every button carries a tooltip and aria-label.
import { useVueFlow } from "@vue-flow/core"
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import Breakable from "./Breakable.vue"
import { visibleText } from "./untrustedText"

const { zoomIn, zoomOut, viewport } = useVueFlow()
// PB-4: Fit is the builder's, so it fits into the canvas an open overlay pane leaves visible.
const { nodes, autoArrange, layoutDirection, setDirection, dataLinksVisible, toggleDataLinks, blockList, goToBlock, editorCovered, fitCanvas } =
	useBuilderContext()

const rootEl = ref<HTMLElement | null>(null)
const goInput = ref<HTMLInputElement | null>(null)
const goListEl = ref<HTMLElement | null>(null)
const goOpen = ref(false)
const goQuery = ref("")
const goActive = ref(0)

const zoomPct = computed(() => Math.round((viewport.value?.zoom ?? 1) * 100))
const dirLabel = computed(() => (layoutDirection.value === "TB" ? "Switch to left-to-right" : "Switch to top-to-bottom"))
const goResults = computed(() => {
	const q = goQuery.value.trim().toLowerCase()
	const list = blockList.value
	if (!q) return list
	return list.filter(b => visibleText(b.name).toLowerCase().includes(q))
})
// A stable id per listbox option, pointed at by aria-activedescendant so a screen reader announces the move.
function optionId(i: number): string {
	return `rb-ct-go-opt-${i}`
}
watch(goQuery, () => (goActive.value = 0))
// Keep the arrow-highlighted option in view as it moves past the list's capped, scrollable height.
watch(goActive, async () => {
	await nextTick()
	goListEl.value?.querySelector<HTMLElement>(".rb-ct-go-row.active")?.scrollIntoView?.({ block: "nearest" })
})

function toggleDirection() {
	setDirection(layoutDirection.value === "TB" ? "LR" : "TB")
}
function openGo() {
	goOpen.value = true
	goQuery.value = ""
	goActive.value = 0
	nextTick(() => goInput.value?.focus())
}
function closeGo() {
	goOpen.value = false
}
function toggleGo() {
	if (goOpen.value) closeGo()
	else if (nodes.value.length) openGo()
}
function pick(id: string) {
	goToBlock(id)
	closeGo()
}
function onGoKeydown(e: KeyboardEvent) {
	if (e.key === "ArrowDown") {
		e.preventDefault()
		goActive.value = Math.min(goActive.value + 1, goResults.value.length - 1)
	} else if (e.key === "ArrowUp") {
		e.preventDefault()
		goActive.value = Math.max(goActive.value - 1, 0)
	} else if (e.key === "Enter") {
		e.preventDefault()
		const r = goResults.value[goActive.value]
		if (r) pick(r.id)
	} else if (e.key === "Escape") {
		e.preventDefault()
		e.stopPropagation()
		closeGo()
	}
}

function isTypingTarget(t: EventTarget | null): boolean {
	const el = t as HTMLElement | null
	return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable)
}
// A global "g" opens Go to block (unless the Apps page or the approvals queue is up, a field is focused, or the canvas is empty).
function onGlobalKeydown(e: KeyboardEvent) {
	if (e.key !== "g" && e.key !== "G") return
	if (editorCovered.value || isTypingTarget(e.target) || !nodes.value.length) return
	e.preventDefault()
	openGo()
}
function onOutside(e: MouseEvent) {
	if (!goOpen.value) return
	if (rootEl.value?.contains(e.target as Node)) return
	closeGo()
}

onMounted(() => {
	window.addEventListener("keydown", onGlobalKeydown)
	document.addEventListener("mousedown", onOutside, true)
})
onBeforeUnmount(() => {
	window.removeEventListener("keydown", onGlobalKeydown)
	document.removeEventListener("mousedown", onOutside, true)
})
</script>

<style scoped lang="scss">
.rb-ct {
	position: absolute;
	left: 12px;
	bottom: 12px;
	z-index: 5;
	display: flex;
	align-items: center;
	gap: 2px;
	padding: 4px;
	border-radius: 10px;
	border: 1px solid var(--rb-line);
	background: var(--rb-surface);
	box-shadow: var(--rb-menu-shadow);
}
.rb-ct-sep {
	width: 1px;
	align-self: stretch;
	margin: 2px 3px;
	background: var(--rb-line);
}
.rb-ct-btn {
	display: flex;
	align-items: center;
	justify-content: center;
	width: 28px;
	height: 28px;
	padding: 0;
	border: none;
	border-radius: 7px;
	background: transparent;
	color: var(--rb-fg-2);
	cursor: pointer;
	&:hover:not(:disabled):not(.is-on) {
		background: var(--rb-hover);
		color: var(--primary-color);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
	&:disabled {
		opacity: 0.4;
		cursor: default;
	}
	&.is-on {
		color: var(--rb-ink-primary);
		background: color-mix(in srgb, var(--primary-color) var(--rb-tint), transparent);
	}
}
.rb-ct-zoom {
	min-width: 42px;
	padding: 0 2px;
	text-align: center;
	font-size: 12px;
	font-variant-numeric: tabular-nums;
	color: var(--rb-fg-2);
}
.rb-ct-go {
	position: absolute;
	left: 0;
	bottom: calc(100% + 8px);
	width: 260px;
	display: flex;
	flex-direction: column;
	gap: 6px;
	padding: 8px;
	border-radius: 10px;
	border: 1px solid var(--rb-line);
	background: var(--rb-surface);
	box-shadow: var(--rb-menu-shadow);
}
.rb-ct-go-input {
	width: 100%;
	padding: 6px 8px;
	border: 1px solid var(--rb-line);
	border-radius: 7px;
	background: var(--rb-sunken);
	color: var(--rb-fg);
	font-size: 12.5px;
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: -1px;
	}
}
.rb-ct-go-list {
	display: flex;
	flex-direction: column;
	gap: 1px;
	max-height: 240px; /* rb-cap: scrolls inside */
	overflow-y: auto;
}
.rb-ct-go-row {
	display: flex;
	width: 100%;
	padding: 6px 8px;
	border: none;
	border-radius: 6px;
	background: transparent;
	color: var(--rb-fg);
	cursor: pointer;
	text-align: left;
	font-size: 12.5px;
	min-width: 0;
	overflow-wrap: anywhere;
	&.active {
		background: var(--rb-hover);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: -1px;
	}
}
.rb-ct-go-empty {
	padding: 6px 8px;
	font-size: 12px;
	color: var(--rb-fg-2);
}
</style>
