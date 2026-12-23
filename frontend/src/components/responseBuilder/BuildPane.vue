<template>
	<div class="rb-build-pane">
		<div class="rbc-hd rb-build-head">
			<Icon name="carbon:add-alt" :size="16" class="rb-build-head-icon" />
			<span class="rbc-x">Add block</span>
			<PaneFoldButton />
		</div>
		<div class="rb-build-browser">
			<AppsBrowser
				ref="browser"
				:catalog="cat"
				:add-after-label
				:open-run-inputs="openRunInputs ?? null"
				@add="(entry, where) => addEntry(entry, where)"
				@clear-add-after="clearAddAfter"
			/>
		</div>
		<!-- the Apps page shows each app's status and setup; a block is added from here, never from there -->
		<div class="rbc-pf rb-build-foot">
			<span class="rbc-x rbc-mu rbc-t12 rb-build-foot-note">{{ readyText }}</span>
			<button type="button" class="rbc-btn rbc-btn--q rbc-btn--s rb-build-foot-link" data-test="manage-apps" @click="apps.enterApps()">
				<Icon name="carbon:arrow-right" :size="13" />
				Manage apps
			</button>
		</div>
	</div>
</template>

<script setup lang="ts">
// The Build pane: the left pane of the editor in Build mode. It is always the Apps & Actions browser (the
// catalogue), so a block can be added while another one is being configured: the selected block's settings are
// the right pane's Block tab, and the run's inputs and outcome are the Run pane's (RunPane.vue).
import { computed, nextTick, ref, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import AppsBrowser from "./AppsBrowser.vue"
import { appBucket } from "./catalog"
import PaneFoldButton from "./PaneFoldButton.vue"

const { cat, addAfterLabel, addEntry, clearAddAfter, openRunInputs, apps } = useBuilderContext()

// how many of the catalogue's apps are ready, counted as the Apps page's Ready tab and each app's own tag count them
const readyText = computed(() => {
	const all = cat.model?.value?.apps ?? []
	if (!all.length) return ""
	const ready = all.filter(a => appBucket(a) === "ready").length
	return `${ready} of ${all.length} apps ready`
})

// D11: when a picker row (Action/Playbook) of the "+" menu sets an anchor, put the cursor in the browser's search so
// the analyst can type the action straight away. Defensive (`?.`) so the pane still mounts when the browser is stubbed.
const browser = ref<{ focusSearch?: () => void } | null>(null)
watch(
	() => addAfterLabel.value,
	anchor => {
		if (anchor) nextTick(() => browser.value?.focusSearch?.())
	}
)
</script>

<style scoped lang="scss">
.rb-build-pane { flex: 1; min-width: 0; display: flex; flex-direction: column; min-height: 0; background: var(--rb-pane); }
/* the title row: the icon, "Add block", then the fold control in the row's own flow */
.rb-build-head { gap: 8px; }
.rb-build-head-icon { flex: none; color: var(--rb-ink-primary); }
.rb-build-browser { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.rb-build-foot-note { overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
</style>
