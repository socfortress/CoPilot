<template>
	<div v-if="visible" class="rb-sh-recheck" data-test="shuffle-credential-recheck">
		<button
			v-if="!state.hidden"
			type="button"
			class="rb-sh-recheck-btn"
			:class="{ 'is-waiting': blocked }"
			:aria-disabled="blocked ? 'true' : 'false'"
			:aria-busy="state.loading ? 'true' : 'false'"
			:aria-describedby="countdownId"
			data-test="sh-recheck-button"
			@click.stop="onClick"
		>
			<Icon name="carbon:renew" :size="12" :class="{ spinning: state.loading }" />
			<span>{{ state.loading ? RECHECKING_LABEL : RECHECK_LABEL }}</span>
		</button>
		<!-- The visible countdown ticks every second, so it is outside the live region (named by the button's
		     aria-describedby); the live region says the start and the end of the wait once each. -->
		<span v-if="waiting" :id="countdownId" class="rb-sh-recheck-when" data-test="sh-recheck-countdown">{{ countdownText(seconds) }}</span>
		<span v-else :id="countdownId" class="rb-sh-recheck-sr" data-test="sh-recheck-countdown"></span>
		<!-- One copy speaks (the one clicked while it is shown, else the first shown): always in the DOM there (empty when
		     idle), so a screen reader announces each change of its text once, not once per copy. -->
		<p
			v-if="speaks"
			class="rb-sh-recheck-status"
			:class="`tone-${state.tone}`"
			role="status"
			aria-live="polite"
			data-test="sh-recheck-status"
		>
			<span v-if="state.message">{{ visibleText(state.message) }}</span>
			<span v-if="checkedText" class="rb-sh-recheck-when" data-test="sh-recheck-checked">{{ checkedText }}</span>
			<span v-if="waitNote" class="rb-sh-recheck-sr" data-test="sh-recheck-wait-note">{{ waitNote }}</span>
		</p>
		<template v-if="checks">
			<p v-if="allInvalid" class="rb-sh-recheck-invalid" role="note" data-test="sh-recheck-all-invalid">
				<Icon name="carbon:warning-alt-filled" :size="13" />
				<span>{{ ALL_INVALID_TEXT }}</span>
			</p>
			<ul v-if="checks.length" class="rb-sh-recheck-creds" aria-label="Saved credentials as Shuffle last checked them" data-test="sh-recheck-creds">
				<li v-for="c in checks" :key="c.id" class="rb-sh-recheck-cred">
					<span class="rb-sh-recheck-label">{{ visibleText(c.label || c.id) }}</span>
					<n-tag size="tiny" :type="validityTag(c.valid).type" :bordered="false" data-test="sh-recheck-tag">
						<template #icon>
							<Icon :name="validityTag(c.valid).icon" :size="11" />
						</template>
						{{ validityTag(c.valid).word }}
					</n-tag>
				</li>
			</ul>
		</template>
	</div>
</template>

<script setup lang="ts">
// SB-8D: "Re-check credentials", beside every place that says a Shuffle credential is missing (the setup link, the
// block's credential picker, the credential issues, a library row's "unready" line). Analysts and admins alike: the
// server lets both ask, at most once per 30 s per Shuffle organization. It is hidden only when the customer's Shuffle
// isn't available, or after the server refused a shared organization (SB-1), whose text stays said. The button stays
// focusable while it waits (aria-disabled, never disabled), its countdown read through aria-describedby. The answer is
// said aloud by one copy only (the one clicked, else the first shown) and the wait only as it starts and ends, so a
// screen reader never hears it per copy or per second. Every value from Shuffle is a text node (visibleText), nothing
// is cut.
import type { CatalogHandle } from "./useCatalog"
import { NTag } from "naive-ui"
import { computed, inject, onBeforeUnmount, ref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import {
	ALL_INVALID_TEXT,
	allCredentialsInvalid,
	checkedAtText,
	countdownText,
	RECHECK_LABEL,
	RECHECK_READY_TEXT,
	RECHECKING_LABEL,
	shownRecheckCopies,
	validityTag
} from "./shuffleCredentials"
import { visibleText } from "./untrustedText"

const props = withDefaults(
	defineProps<{
		/** A credential is needed here (none saved, or one must be picked). */
		needed?: boolean
		/** The Shuffle app whose checked credentials are listed (its org app id); none lists none. */
		appId?: string | null
		/** The catalogue; else the builder's. */
		catalog?: CatalogHandle | null
	}>(),
	{ needed: false, appId: null, catalog: null }
)

const builder = inject(BuilderKey, null)
const cat = computed<CatalogHandle | null>(() => props.catalog ?? builder?.cat ?? null)
const supported = computed(() => typeof cat.value?.recheckCredentials === "function" && !!cat.value?.credentialRecheck)

const IDLE = {
	loading: false,
	hidden: false,
	tone: "info",
	message: "",
	checkedAt: "",
	untilMs: 0,
	apps: null,
	forGen: -1,
	origin: null,
	customer: null,
	unavailable: false
} as const
const state = computed(() => (supported.value ? (cat.value?.credentialRecheck.value ?? IDLE) : IDLE))
const checks = computed(() => (supported.value ? (cat.value?.credentialChecks(props.appId) ?? null) : null))

const visible = computed(() => supported.value && !!state.value.customer && !state.value.unavailable && (props.needed || checks.value !== null))

const countdownId = `rb-sh-recheck-${useId()}`
const now = ref(Date.now())
let timer: ReturnType<typeof setInterval> | null = null
/** What the live region says of the wait: its length once when it starts, and once when it ends; never each second. */
const waitNote = ref("")

function stopTimer() {
	if (timer !== null) clearInterval(timer)
	timer = null
}

function tick() {
	now.value = Date.now()
	if (now.value >= state.value.untilMs) {
		stopTimer()
		waitNote.value = RECHECK_READY_TEXT
	}
}

watch(
	() => state.value.untilMs,
	until => {
		now.value = Date.now()
		if (until > now.value) {
			waitNote.value = countdownText((until - now.value) / 1000)
			if (timer === null) timer = setInterval(tick, 1000)
		} else {
			stopTimer()
		}
	},
	{ immediate: true }
)

// The copies shown on this catalogue (an app row, the setup notice, the picker, the issues panel, a library row all
// share one customer's re-check): only the speaker renders the live region.
const shown = computed(() => (cat.value ? shownRecheckCopies(cat.value) : null))
watch(
	[shown, visible],
	([set, isVisible], old) => {
		const prev = old?.[0]
		if (prev && prev !== set) prev.delete(countdownId)
		if (!set) return
		if (isVisible) set.add(countdownId)
		else set.delete(countdownId)
	},
	{ immediate: true }
)
onBeforeUnmount(() => {
	stopTimer()
	shown.value?.delete(countdownId)
})
const speaks = computed(() => {
	const set = shown.value
	if (!set || !set.has(countdownId)) return false
	const origin = state.value.origin
	if (origin && set.has(origin)) return origin === countdownId
	return set.values().next().value === countdownId
})

const seconds = computed(() => Math.max(0, Math.ceil((state.value.untilMs - now.value) / 1000)))
const waiting = computed(() => seconds.value > 0)
const blocked = computed(() => state.value.loading || waiting.value)
const checkedText = computed(() => checkedAtText(state.value.checkedAt))
const allInvalid = computed(() => allCredentialsInvalid(checks.value))

async function onClick() {
	const c = cat.value
	if (!c || blocked.value || state.value.hidden) return
	const answered = await c.recheckCredentials(countdownId)
	if (answered && typeof builder?.revalidate === "function") void builder.revalidate()
}
</script>

<style scoped lang="scss">
.rb-sh-recheck {
	position: relative;
	display: flex;
	flex-direction: column;
	gap: 4px;
	margin: 4px 0 6px;
	min-width: 0;
	font-size: 12px;
	line-height: 1.45;
	overflow-wrap: anywhere;
}
.rb-sh-recheck-btn {
	display: inline-flex;
	align-items: center;
	gap: 5px;
	align-self: flex-start;
	padding: 3px 10px;
	border-radius: 999px;
	border: 1px solid color-mix(in srgb, var(--primary-color) 45%, transparent);
	background: color-mix(in srgb, var(--primary-color) var(--rb-tint, 14%), transparent);
	color: var(--rb-ink-primary, var(--primary-color));
	font-size: 12px;
	font-weight: 600;
	cursor: pointer;
	&.is-waiting {
		opacity: 0.65;
		cursor: not-allowed;
	}
	&:focus-visible {
		outline: 2px solid var(--primary-color);
		outline-offset: 1px;
	}
	.spinning {
		animation: rb-sh-recheck-spin 1s linear infinite;
	}
}
@keyframes rb-sh-recheck-spin {
	to {
		transform: rotate(360deg);
	}
}
.rb-sh-recheck-status {
	margin: 0;
	display: flex;
	flex-wrap: wrap;
	gap: 0 8px;
	min-width: 0;
	&.tone-success {
		color: var(--rb-ink-success, var(--success-color));
	}
	&.tone-warning {
		color: var(--rb-ink-warning, var(--warning-color));
	}
	&.tone-error {
		color: var(--rb-ink-error, var(--error-color));
	}
	.rb-sh-recheck-when {
		color: var(--fg-secondary-color);
	}
}
/* read by a screen reader only (the wait as it starts and ends; the idle countdown target): visually hidden, never cut */
.rb-sh-recheck-sr {
	position: absolute;
	width: 1px;
	height: 1px;
	margin: -1px;
	padding: 0;
	border: 0;
	clip-path: inset(50%);
}
.rb-sh-recheck-invalid {
	margin: 0;
	display: flex;
	align-items: flex-start;
	gap: 6px;
	padding: 4px 8px;
	border-radius: 8px;
	color: var(--rb-ink-error, var(--error-color));
	background: color-mix(in srgb, var(--error-color) var(--rb-tint, 14%), transparent);
}
.rb-sh-recheck-creds {
	margin: 0;
	padding: 0;
	list-style: none;
	display: flex;
	flex-direction: column;
	gap: 3px;
}
.rb-sh-recheck-cred {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	min-width: 0;
	.rb-sh-recheck-label {
		min-width: 0;
		overflow-wrap: anywhere;
	}
}
</style>
