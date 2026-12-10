<template>
	<n-modal
		:show
		preset="card"
		class="rb-scope rb-shortcut-sheet"
		:style="{ maxWidth: '560px' }"
		title="Keyboard shortcuts"
		:bordered="false"
		@update:show="(v: boolean) => emit('update:show', v)"
	>
		<template #header-extra>
			<Icon name="carbon:keyboard" :size="18" />
		</template>
		<div class="rb-ks-body">
			<section v-for="group in sections" :key="group.section" class="rb-ks-group">
				<h4 class="rb-ks-section">{{ group.section }}</h4>
				<div class="rb-ks-rows">
					<div v-for="row in group.rows" :key="row.id" class="rb-ks-row">
						<span class="rb-ks-keys">
							<template v-for="(cap, i) in row.keys" :key="i">
								<kbd class="rb-ks-cap">{{ cap }}</kbd>
								<span v-if="i < row.keys.length - 1" class="rb-ks-plus">+</span>
							</template>
						</span>
						<span class="rb-ks-label">{{ row.label }}</span>
					</div>
				</div>
			</section>
		</div>
		<p class="rb-ks-note">Single-key shortcuts are off while you type in a field. Ctrl / Cmd + S saves, and your browser's and CoPilot's own shortcuts are left alone.</p>
	</n-modal>
</template>

<script setup lang="ts">
// The keyboard-shortcut sheet (D19): every builder shortcut, grouped by section, as plain text. Opened by "?".
// It is an NModal on `.rb-scope` so the builder's --rb-* tokens resolve after naive-ui teleports it out of the
// body. Every label and key cap is a text node (mustache), never markup.
import { NModal } from "naive-ui"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { SHORTCUTS } from "./shortcuts"

defineProps<{ show: boolean }>()
const emit = defineEmits<{ (e: "update:show", v: boolean): void }>()

const ORDER = ["Blocks", "Canvas", "Edit", "Navigate", "Run"] as const

const sections = computed(() =>
	ORDER.map(section => ({ section, rows: SHORTCUTS.filter(s => s.section === section) })).filter(g => g.rows.length)
)
</script>

<style scoped lang="scss">
.rb-ks-body {
	display: flex;
	flex-direction: column;
	gap: 16px;
	max-height: 60vh; /* rb-cap: scrolls inside */
	overflow-y: auto;
}
.rb-ks-group {
	display: flex;
	flex-direction: column;
	gap: 6px;
}
.rb-ks-section {
	margin: 0;
	font-size: 11.5px;
	font-weight: 700;
	text-transform: uppercase;
	letter-spacing: 0.05em;
	color: var(--rb-fg-3);
}
.rb-ks-rows {
	display: flex;
	flex-direction: column;
	gap: 4px;
}
.rb-ks-row {
	display: grid;
	grid-template-columns: minmax(140px, auto) 1fr;
	align-items: baseline;
	gap: 12px;
	padding: 3px 0;
}
.rb-ks-keys {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px;
}
.rb-ks-cap {
	display: inline-flex;
	align-items: center;
	padding: 1px 7px;
	border-radius: 6px;
	border: 1px solid var(--rb-line);
	background: var(--rb-sunken);
	color: var(--rb-fg);
	font-family: var(--rb-mono);
	font-size: 11.5px;
	line-height: 1.6;
	white-space: nowrap; /* rb-nowrap: a key cap */
}
.rb-ks-plus {
	font-size: 11.5px;
	color: var(--rb-fg-3);
}
.rb-ks-label {
	font-size: 12.5px;
	line-height: 1.5;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-ks-note {
	margin: 14px 0 0;
	font-size: 11.5px;
	line-height: 1.5;
	color: var(--rb-fg-3);
	overflow-wrap: anywhere;
}
</style>
