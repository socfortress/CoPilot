<template>
	<div class="flex flex-col gap-1 text-sm" data-testid="rule-conditions">
		<div class="flex flex-wrap items-center gap-1.5">
			<CriticalityTag :criticality="rule.level" size="medium" />
			<span>{{ rule.servers_only ? "for servers with" : "for agents with" }}</span>
			<template v-for="(tag, index) of rule.tags" :key="tagText(tag)">
				<span v-if="index">or</span>
				<n-tag size="small" :bordered="false">{{ tagText(tag) }}</n-tag>
			</template>
		</div>
		<span v-for="limit of ruleLimits(rule)" :key="limit" class="text-secondary break-words">{{ limit }}</span>
	</div>
</template>

<script setup lang="ts">
// A criticality rule in words (#1434): the level it gives, and to which agents.
import type { RuleBody } from "@/types/criticality-rules"
import { NTag } from "naive-ui"
import { tagText } from "../assetContext/assetContext"
import CriticalityTag from "../assetContext/CriticalityTag.vue"
import { ruleLimits } from "./rules"

const { rule } = defineProps<{ rule: RuleBody }>()
</script>
