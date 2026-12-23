<template>
	<div v-if="shown" class="rb-decisions" :data-test="`decisions-${node.id}`">
		<!-- the block's own decision cards: approval gate (D28, D29), prompt and recovery; a sub-playbook's rolled-up
		     result (D24) carries none of its own: its inner blocks' cards are listed below -->
		<NodeCards
			v-if="ownCards && ownResult"
			:node-id="node.id"
			:result="ownResult"
			:risk="node.data.def.risk"
			:label="blockName"
			:untrusted="ownResult.status === 'awaiting_prompt' ? [] : untrustedInputs(node)"
			:prompt="ownResult.status === 'awaiting_prompt' ? { question: promptQuestion(node), options: promptOptions(node) } : null"
		/>
		<!-- RB-28D: the run can no longer be read by this analyst: no decision card (a sub-playbook's inner ones below
		     included, its result being their rollup), and this says why -->
		<RunUnavailableNotice v-if="runGone && result" compact />
		<!-- D24: a sub-playbook block's inner blocks, with their own approval / prompt cards -->
		<SubplaybookInner v-if="isSubplaybook" :block-id="node.id" />
	</div>
</template>

<script setup lang="ts">
// A block's decisions in a run: its approval gate, its prompt and its recovery card (NodeCards), and a
// sub-playbook block's inner ones. They sit in the Run pane's timeline, under the block's row: the one place a
// decision is taken in the editor (the approvals queue lists the same cards across runs).
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { computed } from "vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import NodeCards from "./NodeCards.vue"
import RunUnavailableNotice from "./RunUnavailableNotice.vue"
import { isShuffleAction, isShuffleWorkflow } from "./shuffle"
import SubplaybookInner from "./SubplaybookInner.vue"
import { isRollup } from "./subplaybookRuns"

const props = defineProps<{ node: FlowNode }>()

const ctx = useBuilderContext()
const { untrustedInputs, promptQuestion, promptOptions } = ctx

const runGone = computed(() => !!ctx.runUnavailableNotice?.value)
const result = computed(() => props.node.data.result ?? null)
// the block's name as the canvas and the timeline show it, for a card's first line
const blockName = computed(() => props.node.data.name || props.node.data.def.label || null)
// D24: the block's own result, never a sub-playbook's rolled-up one (whose decisions are on its inner rows).
const ownResult = computed(() => (result.value && !isRollup(result.value) ? result.value : null))
const isSubplaybook = computed(() => props.node.data.def.type === "subplaybook")
const shuffleBlock = computed(() => isShuffleAction(props.node.data.def.type) || isShuffleWorkflow(props.node.data.def.type))
const ownCards = computed(() => {
	const r = ownResult.value
	if (runGone.value || !r) return false
	return (
		r.status === "awaiting_approval"
		|| r.status === "running"
		|| r.status === "awaiting_prompt"
		|| r.status === "interrupted"
		|| (r.status === "error" && shuffleBlock.value)
	)
})
const shown = computed(() => ownCards.value || (runGone.value && !!result.value) || isSubplaybook.value)
</script>

<style scoped lang="scss">
// under a block's row in the Run pane's timeline (board A5: the card's 8px margin)
.rb-decisions {
	display: flex;
	flex-direction: column;
	gap: 8px;
	min-width: 0;
	padding: 8px;
	// the "run can no longer be read" notice keeps a margin of its own in the Debugger: here the gap spaces it
	:deep(.rb-unavail--compact) {
		margin: 0;
	}
}
</style>

<style lang="scss">
// Not scoped, on purpose: it names the expanded run's strip (RunExpanded's `.rb-runx-decisions`, which draws the
// warning tint, the line above and the padding around this component: board A5b). There the block's own decision
// is the strip's content, so it drops its card frame: text at the left, actions at the right, on the strip itself.
// An approved action running keeps its own (info) card, and a sub-playbook's inner cards keep theirs.
.rb-runx-decisions > .rb-decisions {
	> .rb-approval,
	> .rb-prompt,
	> .rb-recovery {
		padding: 0;
		border: 0;
		border-radius: 0;
		background: none;
	}
	// the step's own row, right above, already says the block's name and when it expires: the strip doesn't repeat them
	// (an ended run's "Not decided" stays, and so does a recovery's headline)
	> .rb-approval .rb-approval-head:not(.is-ended),
	> .rb-prompt .rb-prompt-head,
	> .rb-recovery .rb-recovery-name {
		display: none;
	}
}
</style>
