<template>
	<Teleport to="body">
		<div class="rb-scope">
			<div
				ref="menuEl"
				class="rb-bm"
				:style="posStyle"
				role="menu"
				tabindex="-1"
				aria-label="Add a block"
				:aria-activedescendant="activeRowId"
				@keydown="onKeydown"
				@scroll="onMenuScroll"
			>
				<button
					v-for="(item, i) in items"
					:id="`rb-bm-${item.id}`"
					:key="item.id"
					type="button"
					class="rb-bm-row"
					:class="[`hue-${item.hue}`, { active: i === activeIndex }]"
					role="menuitem"
					:aria-haspopup="item.kind !== 'type' ? 'menu' : undefined"
					:aria-expanded="item.kind === 'submenu' ? (flyoutOpen && activeIndex === i ? 'true' : 'false') : undefined"
					@mouseenter="hoverRow(i)"
					@click="choose(item)"
				>
					<span class="rb-bm-tile"><Icon :name="rbIcon(item.icon)" :size="15" /></span>
					<span class="rb-bm-text">
						<span class="rb-bm-name">{{ visibleText(item.label) }}</span>
						<span class="rb-bm-desc">{{ visibleText(item.description) }}</span>
					</span>
					<Icon v-if="item.kind === 'submenu'" class="rb-bm-more" name="carbon:chevron-right" :size="14" />
					<span v-else class="rb-bm-key">{{ item.key }}</span>
				</button>
			</div>

			<!-- the Utility flyout: its child rows, positioned beside the parent -->
			<div
				v-if="flyoutOpen && flyoutItem"
				ref="flyoutEl"
				class="rb-bm rb-bm-flyout"
				:style="flyoutStyle"
				role="menu"
				tabindex="-1"
				:aria-activedescendant="flyoutRowId"
				@keydown="onFlyoutKeydown"
			>
				<button
					v-for="(child, j) in flyoutItem.children"
					:id="`rb-bm-fly-${child.id}`"
					:key="child.id"
					type="button"
					class="rb-bm-row"
					:class="[`hue-${child.hue}`, { active: j === flyoutIndex }]"
					role="menuitem"
					@mouseenter="hoverFlyoutRow(j)"
					@click="choose(child)"
				>
					<span class="rb-bm-tile"><Icon :name="rbIcon(child.icon)" :size="15" /></span>
					<span class="rb-bm-text">
						<span class="rb-bm-name">{{ visibleText(child.label) }}</span>
						<span class="rb-bm-desc">{{ visibleText(child.description) }}</span>
					</span>
					<span class="rb-bm-key">{{ child.key }}</span>
				</button>
			</div>
		</div>
	</Teleport>
</template>

<script setup lang="ts">
// The floating block menu (D11, SOAR_BUILDER_DESIGN.md section 8.3): a row per block kind — Action, Playbook,
// Utility ▸ (Extract / Merge / Join), Filter, Decision, Format, Prompt — each with its icon in its hue, the
// full name, a wrapping one-line description (nothing truncated) and a key cap. Opened by the "+" under a
// block or by releasing a connection drag on empty canvas. Arrows / Enter / type-ahead / Esc drive it; Right
// opens the Utility flyout. Every string is shown as text (visibleText), never markup.
// RB-32: placed from its measured height (placeBlockMenu / placeFlyout in blockMenu.ts), so it stays inside the
// window: below the anchor, flipped above it, else pinned and scrolling inside itself; the active row is scrolled
// into view as the arrows move, and the flyout opens beside the parent (right, else left), never on top of it.
import type { BlockMenuItem } from "./blockMenu"
import { useResizeObserver, useWindowSize } from "@vueuse/core"
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { BLOCK_MENU_MARGIN, BLOCK_MENU_WIDTH, placeBlockMenu, placeFlyout } from "./blockMenu"
import { rbIcon } from "./icons"
import { visibleText } from "./untrustedText"

const props = defineProps<{
	items: BlockMenuItem[]
	x: number
	y: number
}>()

const emit = defineEmits<{
	(e: "select", choice: { kind: "type"; type: string } | { kind: "picker"; scope: string }): void
	(e: "close"): void
}>()

const MENU_W = BLOCK_MENU_WIDTH
// only until the menu has rendered and been measured (jsdom never measures, so tests place it from this)
const MENU_H_EST = 320
const menuEl = ref<HTMLElement | null>(null)
const flyoutEl = ref<HTMLElement | null>(null)
const activeIndex = ref(0)
const flyoutOpen = ref(false)
const flyoutIndex = ref(0)
// the measured natural heights (0 = not measured yet) and the Utility row's top while its flyout is open
const menuH = ref(0)
const flyoutH = ref(0)
const utilityRowTop = ref<number | null>(null)
const { width: vw, height: vh } = useWindowSize()

const flyoutItem = computed<BlockMenuItem | null>(() => {
	const it = props.items[activeIndex.value]
	return it && it.kind === "submenu" ? it : null
})

// aria-activedescendant: the roving `.active` highlight is visual, so point the menu at the active row's id
// (and the flyout at its active child's) for screen readers, which never see DOM focus move between rows.
const activeRowId = computed(() => {
	const it = props.items[activeIndex.value]
	return it ? `rb-bm-${it.id}` : undefined
})
const flyoutRowId = computed(() => {
	const child = flyoutItem.value?.children?.[flyoutIndex.value]
	return child ? `rb-bm-fly-${child.id}` : undefined
})

// The menu scrolls inside itself when it is taller than the window: keep the row the arrows reach in view (a row
// with no scrollIntoView, as in jsdom, is skipped).
function scrollRowIntoView(id: string | undefined) {
	if (!id) return
	nextTick(() => document.getElementById(id)?.scrollIntoView?.({ block: "nearest" }))
}
// only when the keyboard moved the highlight: a hovered row is already under the pointer, and scrolling it would
// slide the next row under the pointer
let navByKey = false
function hoverRow(i: number) {
	navByKey = false
	activeIndex.value = i
}
function hoverFlyoutRow(j: number) {
	navByKey = false
	flyoutIndex.value = j
}
/** An element's natural height: everything it would show unscrolled, borders included. */
function naturalHeight(el: HTMLElement): number {
	return el.scrollHeight + (el.offsetHeight - el.clientHeight)
}
function measureMenu() {
	const el = menuEl.value
	if (el) menuH.value = naturalHeight(el)
}
function readUtilityRowTop() {
	const id = activeRowId.value
	const row = id ? document.getElementById(id) : null
	utilityRowTop.value = row ? row.getBoundingClientRect().top : null
}
function measureFlyout() {
	const el = flyoutEl.value
	if (el) flyoutH.value = naturalHeight(el)
	readUtilityRowTop()
}
function onMenuScroll() {
	if (flyoutOpen.value) readUtilityRowTop()
}

// keep the menu inside the viewport whatever its height (placeBlockMenu): it never opens off-screen
const menuPlacement = computed(() =>
	placeBlockMenu({ x: props.x, y: props.y, width: MENU_W, height: menuH.value || MENU_H_EST, vw: vw.value, vh: vh.value })
)
const posStyle = computed(() => {
	const p = menuPlacement.value
	return { left: `${p.left}px`, top: `${p.top}px`, width: `${MENU_W}px` }
})
const flyoutStyle = computed(() => {
	const parent = menuPlacement.value
	const p = placeFlyout({
		parentLeft: parent.left,
		parentTop: parent.top,
		parentWidth: MENU_W,
		parentHeight: Math.min(menuH.value || MENU_H_EST, vh.value - 2 * BLOCK_MENU_MARGIN),
		rowTop: utilityRowTop.value ?? parent.top,
		width: MENU_W,
		height: flyoutH.value || MENU_H_EST,
		vw: vw.value,
		vh: vh.value
	})
	return { left: `${p.left}px`, top: `${p.top}px`, width: `${MENU_W}px` }
})

function choose(item: BlockMenuItem) {
	if (item.kind === "submenu") {
		openFlyout()
		return
	}
	if (item.kind === "type" && item.type) emit("select", { kind: "type", type: item.type })
	else if (item.kind === "picker" && item.scope) emit("select", { kind: "picker", scope: item.scope })
}

function openFlyout() {
	if (!flyoutItem.value) return
	flyoutOpen.value = true
	flyoutIndex.value = 0
	nextTick(() => {
		measureFlyout()
		flyoutEl.value?.focus?.()
	})
}
function closeFlyout() {
	flyoutOpen.value = false
	nextTick(() => menuEl.value?.focus?.())
}

function move(delta: number) {
	const n = props.items.length
	if (!n) return
	activeIndex.value = (activeIndex.value + delta + n) % n
}
function typeAhead(ch: string) {
	const lower = ch.toLowerCase()
	const n = props.items.length
	for (let k = 1; k <= n; k++) {
		const i = (activeIndex.value + k) % n
		if (visibleText(props.items[i].label).toLowerCase().startsWith(lower)) {
			activeIndex.value = i
			return
		}
	}
}

function onKeydown(e: KeyboardEvent) {
	navByKey = true
	if (e.key === "ArrowDown") {
		e.preventDefault()
		move(1)
	} else if (e.key === "ArrowUp") {
		e.preventDefault()
		move(-1)
	} else if (e.key === "Home") {
		e.preventDefault()
		activeIndex.value = 0
	} else if (e.key === "End") {
		e.preventDefault()
		activeIndex.value = props.items.length - 1
	} else if (e.key === "ArrowRight" || e.key === "Enter") {
		const it = props.items[activeIndex.value]
		if (it?.kind === "submenu") {
			e.preventDefault()
			openFlyout()
		} else if (e.key === "Enter" && it) {
			e.preventDefault()
			choose(it)
		}
	} else if (e.key === "Escape") {
		e.preventDefault()
		e.stopPropagation()
		emit("close")
	} else if (/^\d$/.test(e.key)) {
		// The key caps are real shortcuts: a digit activates the row it labels (Utility's "4" opens its flyout).
		const it = props.items.find(x => x.key === e.key)
		if (it) {
			e.preventDefault()
			activeIndex.value = props.items.indexOf(it)
			choose(it)
		}
	} else if (e.key.length === 1 && /\S/.test(e.key)) {
		typeAhead(e.key)
	}
}

function onFlyoutKeydown(e: KeyboardEvent) {
	navByKey = true
	const kids = flyoutItem.value?.children ?? []
	if (e.key === "ArrowDown") {
		e.preventDefault()
		flyoutIndex.value = (flyoutIndex.value + 1) % kids.length
	} else if (e.key === "ArrowUp") {
		e.preventDefault()
		flyoutIndex.value = (flyoutIndex.value - 1 + kids.length) % kids.length
	} else if (e.key === "Enter") {
		e.preventDefault()
		const child = kids[flyoutIndex.value]
		if (child) choose(child)
	} else if (e.key === "ArrowLeft") {
		e.preventDefault()
		closeFlyout()
	} else if (e.key === "Escape") {
		e.preventDefault()
		e.stopPropagation()
		closeFlyout()
	} else if (/^\d$/.test(e.key)) {
		const child = kids.find(c => c.key === e.key)
		if (child) {
			e.preventDefault()
			flyoutIndex.value = kids.indexOf(child)
			choose(child)
		}
	}
}

function onOutside(e: MouseEvent) {
	const t = e.target as Node | null
	if (menuEl.value?.contains(t) || flyoutEl.value?.contains(t)) return
	emit("close")
}

watch(activeIndex, () => {
	if (navByKey) scrollRowIntoView(activeRowId.value)
})
watch(flyoutIndex, () => {
	if (navByKey) scrollRowIntoView(flyoutRowId.value)
})

// re-measure when a menu's content or the window changes size (a longer description, a theme font)
useResizeObserver(menuEl, measureMenu)
useResizeObserver(flyoutEl, measureFlyout)

onMounted(() => {
	// measured before the first paint, so the menu never flashes at the estimated place
	measureMenu()
	nextTick(() => menuEl.value?.focus?.())
	document.addEventListener("mousedown", onOutside, true)
})
onBeforeUnmount(() => document.removeEventListener("mousedown", onOutside, true))
</script>

<style scoped lang="scss">
.rb-bm {
	position: fixed;
	z-index: 2600;
	display: flex;
	flex-direction: column;
	gap: 1px;
	padding: 6px;
	border-radius: 10px;
	border: 1px solid var(--rb-line);
	background: var(--rb-surface);
	box-shadow: var(--rb-menu-shadow);
	// RB-32: never taller than the window; past that it scrolls inside itself, every row reachable
	max-height: calc(100vh - 16px); /* rb-cap: the menu scrolls inside itself, every row reachable (RB-32) */
	overflow-y: auto;
	overscroll-behavior: contain;
	&:focus {
		outline: none;
	}
}
.rb-bm-flyout {
	z-index: 2601;
}
.rb-bm-row {
	display: flex;
	flex-shrink: 0;
	align-items: flex-start;
	gap: 9px;
	width: 100%;
	padding: 8px 9px;
	border: none;
	border-radius: 7px;
	background: transparent;
	color: var(--rb-fg);
	cursor: pointer;
	text-align: left;
	&.active {
		background: var(--rb-hover);
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: -1px;
	}
}
.rb-bm-tile {
	--tile: var(--rb-cat-investigate);
	display: flex;
	align-items: center;
	justify-content: center;
	flex-shrink: 0;
	width: 28px;
	height: 28px;
	border-radius: 7px;
	color: var(--rb-fg);
	background: color-mix(in srgb, var(--tile) var(--rb-tint), transparent);
}
.hue-investigate .rb-bm-tile {
	--tile: var(--rb-cat-investigate);
	color: var(--rb-ink-info);
}
.hue-write .rb-bm-tile {
	--tile: var(--rb-cat-write);
	color: var(--rb-ink-primary);
}
.hue-change .rb-bm-tile {
	--tile: var(--rb-cat-change);
	color: var(--rb-ink-error);
}
.hue-logic .rb-bm-tile {
	--tile: var(--rb-cat-logic);
	color: var(--rb-ink-extra2);
}
.hue-prompt .rb-bm-tile {
	--tile: var(--rb-cat-prompt);
	color: var(--rb-ink-warning);
}
.hue-playbook .rb-bm-tile {
	--tile: var(--rb-cat-playbook);
	color: var(--rb-fg-2);
}
.rb-bm-text {
	flex: 1;
	min-width: 0;
	display: flex;
	flex-direction: column;
	gap: 1px;
}
.rb-bm-name {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 13px;
	font-weight: 600;
}
.rb-bm-desc {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11.5px;
	line-height: 1.4;
	color: var(--rb-fg-2);
}
.rb-bm-key {
	flex-shrink: 0;
	align-self: center;
	min-width: 18px;
	padding: 1px 6px;
	border-radius: 5px;
	border: 1px solid var(--rb-line);
	background: var(--rb-sunken);
	color: var(--rb-fg-2);
	font-family: var(--rb-mono);
	font-size: 11px;
	text-align: center;
	white-space: nowrap; /* rb-nowrap: a key cap */
}
.rb-bm-more {
	flex-shrink: 0;
	align-self: center;
	color: var(--rb-fg-2);
}
</style>
