<template>
	<div class="rb-lib-for" data-test="lib-for-alert">
		<Icon name="carbon:warning-alt" :size="16" class="rb-lib-for-icon" />
		<span class="rbc-b6">Choosing a playbook for alert #{{ alert.alert_id }}</span>
		<span class="rbc-mu rbc-x rb-lib-for-name">{{ facts }}</span>
		<!-- Change alert: the alert's number, loaded as the Run pane's "Test against alert" does -->
		<form v-if="changing" class="rb-lib-for-form" data-test="lib-alert-form" @submit.prevent="load" @keydown.esc.stop.prevent="cancel">
			<label class="rbc-lb" :for="inputId">Alert #</label>
			<span class="rbc-inp rb-lib-for-inp">
				<input
					:id="inputId"
					ref="input"
					v-model="typed"
					type="text"
					inputmode="numeric"
					autocomplete="off"
					placeholder="alert id"
					data-test="lib-alert-input"
				/>
			</span>
			<button type="submit" class="rbc-btn rbc-btn--pri rbc-btn--s" :disabled="!valid || loading" :aria-busy="loading ? 'true' : 'false'" data-test="lib-alert-load">
				{{ loading ? "Loading" : "Load" }}
			</button>
			<button type="button" class="rbc-btn rbc-btn--q rbc-btn--s" data-test="lib-alert-cancel" @click="cancel">Cancel</button>
		</form>
		<template v-else>
			<button v-if="canChange" ref="changeButton" type="button" class="rbc-btn rbc-btn--ter rbc-btn--s" data-test="lib-alert-change" @click="startChange">
				Change alert
			</button>
			<button v-if="canClear" type="button" class="rbc-btn rbc-btn--q rbc-btn--s" data-test="lib-alert-clear" @click="clear">Clear</button>
		</template>
	</div>
</template>

<script setup lang="ts">
// The library page's context strip: which alert a playbook is being chosen for, with the builder's own two alert
// commands (the Run pane's): load another alert by its number (testAgainstAlert) and Clear alert (clearAlert). The
// library is listed for the builder's alert (its suggestions), so each says `changed` once the alert did: the page
// lists the library again. The alert's name is untrusted text: a text node through visibleText, never markup.
import { computed, nextTick, ref } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { visibleText } from "./untrustedText"

const props = defineProps<{ alert: { alert_id: number; alert_name?: string | null; source?: string | null; customer_code?: string | null } }>()
const emit = defineEmits<{ changed: [] }>()
// older test contexts carry neither command: each button shows only when its function is there
const { testAgainstAlert, clearAlert, alertLoading, entities } = useBuilderContext()
const canChange = typeof testAgainstAlert === "function"
const canClear = typeof clearAlert === "function"

const facts = computed(() =>
	// the host and the user the playbook would act on (the run inputs the alert filled), as the board names them
	[props.alert.alert_name, entities?.host, entities?.user, props.alert.source, props.alert.customer_code ? `customer ${props.alert.customer_code}` : ""]
		.map(s => visibleText(s).trim())
		.filter(Boolean)
		.join(" · ")
)

const inputId = `rb-lib-alert-${Math.random().toString(36).substring(2, 8)}`
const changing = ref(false)
const typed = ref("")
const input = ref<HTMLInputElement | null>(null)
const changeButton = ref<HTMLButtonElement | null>(null)
const loading = computed(() => !!alertLoading?.value)
// RB-3: only a positive whole number is an alert id
const alertId = computed(() => (/^\d+$/.test(typed.value.trim()) ? Number(typed.value.trim()) : 0))
const valid = computed(() => Number.isSafeInteger(alertId.value) && alertId.value > 0)

function startChange() {
	typed.value = ""
	changing.value = true
	nextTick(() => input.value?.focus())
}
function cancel() {
	changing.value = false
	nextTick(() => changeButton.value?.focus())
}
/** Loads the typed alert; a failure (the builder says why) keeps the form open on the number typed. */
async function load() {
	if (!valid.value || loading.value) return
	const ok = await testAgainstAlert(alertId.value)
	if (!ok) return
	cancel()
	emit("changed")
}
function clear() {
	clearAlert()
	emit("changed")
}
</script>

<style scoped lang="scss">
.rb-lib-for {
	min-height: 46px; flex: none; display: flex; align-items: center; flex-wrap: wrap; gap: 4px 10px; padding: 6px 16px;
	border-bottom: 1px solid var(--rb-hair); background: color-mix(in srgb, var(--primary-color) 6%, var(--rb-pane));
	color: var(--rb-fg); font-size: 13px; line-height: 1.35; overflow-wrap: anywhere;
}
.rb-lib-for-icon { flex: none; color: var(--rb-ink-primary); }
.rb-lib-for-name { flex-basis: 160px; }
.rb-lib-for-form { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
.rb-lib-for-inp { width: 104px; min-height: 22px; padding: 1px 8px; border-radius: var(--rb-rs); font-size: 12px; }
</style>
