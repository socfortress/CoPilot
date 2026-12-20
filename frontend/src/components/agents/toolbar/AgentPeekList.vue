<template>
	<section class="peek" :class="tone" :aria-label="title">
		<div class="peek-header">
			<span class="peek-title">{{ title }} · {{ agents.length.toLocaleString() }}</span>
			<span class="peek-extra">
				<slot name="extra" />
			</span>
		</div>
		<div class="peek-rows">
			<button
				v-for="agent of shown"
				:key="`${agent.customer_code}|${agent.agent_id}|${agent.hostname}`"
				type="button"
				class="peek-row"
				:title="`${agent.hostname} · last contact ${lastContact(agent, now)} ago`"
				data-testid="agent-peek-row"
				@click="emit('open', agent)"
			>
				<span class="peek-status" :class="{ online: isOnline(agent) }" aria-hidden="true" />
				<span class="peek-host" :class="{ offline: !isOnline(agent) }">{{ agent.hostname }}</span>
				<span class="peek-id">#{{ agent.agent_id }}</span>
				<span class="peek-time" :class="{ stale: isStale(agent, now) }">{{ lastContact(agent, now) }}</span>
				<span class="peek-go" aria-hidden="true">↗</span>
			</button>
			<p v-if="agents.length > MAX_ROWS" class="peek-more">
				The first {{ MAX_ROWS }} of {{ agents.length.toLocaleString() }}: filter the list to see them all.
			</p>
			<p v-if="!agents.length" class="peek-more">None</p>
		</div>
	</section>
</template>

<script setup lang="ts">
// A preview list of the Agents panel (critical assets, online agents): rows with the status dot, host name,
// agent id and last contact, in the order the caller gives; it scrolls with the rest of the panel. A click
// opens the agent. It shows, it doesn't filter: the filters above do.
import type { Agent } from "@/types/agents"
import { useIntervalFn } from "@vueuse/core"
import { computed, ref } from "vue"
import { isOnline, isStale, lastContact } from "./toolbar"

const {
	title,
	agents,
	tone = "neutral"
} = defineProps<{
	title: string
	agents: Agent[]
	tone?: "critical" | "online" | "neutral"
}>()

const emit = defineEmits<{ (e: "open", value: Agent): void }>()

/** Enough to scan: past it the list is the place to look. */
const MAX_ROWS = 200
// The last contacts age by the minute while the page is open.
const now = ref(Date.now())
useIntervalFn(() => {
	now.value = Date.now()
}, 60_000)
const shown = computed(() => agents.slice(0, MAX_ROWS))
</script>

<style lang="scss" scoped>
.peek {
	display: flex;
	flex-direction: column;
	min-height: 0;

	.peek-header {
		display: flex;
		align-items: center;
		gap: 8px;
		min-height: 38px;
		padding: 0 14px;
		background-color: var(--bg-secondary-color);
		border-bottom: 1px solid var(--border-color);
	}

	.peek-title {
		flex: 1;
		font-family: var(--font-family-mono);
		font-size: 11px;
		font-weight: 600;
		letter-spacing: 0.1em;
		text-transform: uppercase;
		color: var(--fg-default-color);
	}

	.peek-extra {
		font-family: var(--font-family-mono);
		font-size: 10.5px;
		color: var(--fg-secondary-color);
	}

	&.critical .peek-title {
		color: var(--error-color);
	}

	.peek-rows {
		display: flex;
		flex-direction: column;
		padding: 6px 6px 8px;
	}

	.peek-row {
		all: unset;
		box-sizing: border-box;
		display: grid;
		grid-template-columns: 6px minmax(0, 1fr) auto 28px;
		align-items: center;
		gap: 8px;
		height: 26px;
		padding: 0 8px;
		border-radius: var(--border-radius-small);
		font-family: var(--font-family-mono);
		font-size: 12px;
		cursor: pointer;

		&:hover,
		&:focus-visible {
			background-color: var(--hover-color);

			.peek-time {
				display: none;
			}

			.peek-go {
				display: block;
			}
		}

		&:focus-visible {
			outline: 2px solid var(--primary-color);
			outline-offset: -2px;
		}
	}

	.peek-status {
		width: 6px;
		height: 6px;
		box-sizing: border-box;
		border: 1px solid var(--fg-tertiary-color);
		border-radius: 50%;

		&.online {
			border: none;
			background-color: var(--success-color);
		}
	}

	.peek-host {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;

		&.offline {
			color: var(--fg-secondary-color);
		}
	}

	.peek-id {
		font-size: 10px;
		color: var(--fg-tertiary-color);
	}

	.peek-time {
		font-size: 10px;
		text-align: right;
		color: var(--fg-secondary-color);

		&.stale {
			color: var(--warning-color);
		}
	}

	.peek-go {
		display: none;
		text-align: right;
		color: var(--fg-default-color);
	}

	.peek-more {
		margin: 6px 8px 0;
		font-size: 11px;
		color: var(--fg-tertiary-color);
	}
}
</style>
