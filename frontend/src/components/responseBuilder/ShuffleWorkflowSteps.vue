<template>
	<div class="rb-sh-steps" :class="{ dense }" data-test="shuffle-steps">
		<div class="rb-sh-steps-head">What this workflow runs · {{ countText }}</div>
		<ol class="rb-sh-steps-list">
			<li v-for="(s, i) in steps" :key="i" class="rb-sh-step">
				<div class="rb-sh-step-main">
					<span class="rb-sh-step-label"><Breakable :text="s.label" /></span>
					<span class="rb-sh-step-sub"><Breakable :text="stepSubline(s)" /></span>
				</div>
				<span class="rb-sh-step-risk" :class="`tone-${SHUFFLE_RISK_BADGE[s.risk].tone}`">
					<Icon :name="SHUFFLE_RISK_BADGE[s.risk].icon" :size="11" />
					{{ SHUFFLE_RISK_BADGE[s.risk].word }}
				</span>
			</li>
		</ol>
	</div>
</template>

<script setup lang="ts">
// SH4: what a Shuffle workflow runs, step by step (its label, app · action and risk), so the analyst sees it before
// placing it and the approver before approving it. Every string is Shuffle's: shown as text, never cut; a list the
// backend capped says how many steps the workflow really runs.
import type { ShuffleStepView } from "./shuffle"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import Breakable from "./Breakable.vue"
import { SHUFFLE_RISK_BADGE, stepsCountText, stepSubline } from "./shuffle"

const props = withDefaults(
	defineProps<{
		steps: ShuffleStepView[]
		dense?: boolean
		/** How many steps the workflow runs (Shuffle's count, or a snapshot's `step_count`): said when more than listed. */
		total?: number | null
	}>(),
	{ dense: false, total: null }
)

// The backend lists at most 50 steps: a longer workflow says the list is its first N, never reads as the whole.
const countText = computed(() => stepsCountText(props.steps.length, props.total))
</script>

<style scoped lang="scss">
.rb-sh-steps {
	margin: 8px 0 0;
	min-width: 0;
	.rb-sh-steps-head {
		font-size: 11.5px;
		font-weight: 600;
		color: var(--rb-fg-2);
		overflow-wrap: anywhere;
	}
	.rb-sh-steps-list {
		margin: 4px 0 0;
		padding: 0 0 0 18px;
		display: flex;
		flex-direction: column;
		gap: 4px;
	}
	.rb-sh-step {
		font-size: 12px;
		color: var(--rb-fg);
		overflow-wrap: anywhere;
		display: flex;
		flex-wrap: wrap;
		align-items: flex-start;
		justify-content: space-between;
		gap: 2px 8px;
	}
	.rb-sh-step-main {
		display: flex;
		flex-direction: column;
		min-width: 0;
		flex: 1 1 160px;
	}
	.rb-sh-step-sub {
		font-size: 11.5px;
		color: var(--rb-fg-2);
	}
	.rb-sh-step-risk {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		padding: 0 6px;
		border-radius: 999px;
		font-size: 11px;
		line-height: 18px;
	}
	&.dense {
		margin-top: 4px;
		.rb-sh-steps-list {
			gap: 2px;
		}
	}
}
.tone-success {
	color: var(--rb-ink-success);
	background: color-mix(in srgb, var(--success-color) var(--rb-tint), transparent);
}
.tone-primary {
	color: var(--rb-ink-primary);
	background: color-mix(in srgb, var(--primary-color) var(--rb-tint), transparent);
}
.tone-error {
	color: var(--rb-ink-error);
	background: color-mix(in srgb, var(--error-color) var(--rb-tint), transparent);
}
</style>
