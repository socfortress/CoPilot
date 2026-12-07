import type { Ref } from "vue"
import type { VulnerabilityState } from "./exposure"
import type { ApiError } from "@/types/common"
import type { ExposureCompliance, ExposureVulnerabilities } from "@/types/exposure"
import { ref, watch } from "vue"
import Api from "@/api"
import { useLatestRequest } from "@/composables/common/useLatestRequest"
import { i18nGlobal } from "@/lang"
import { useCustomerFilterStore } from "@/stores/customerFilter"
import { getApiErrorMessage } from "@/utils"
import { PAGE_SIZE } from "./exposure"

/**
 * The Exposure page's data (#1289), one composable per tab: a load per filter or customer
 * filter change, only the latest one counting (`useLatestRequest`), the previous figures kept
 * on screen while the next ones load.
 */

export function useExposureVulnerabilities(state: Ref<VulnerabilityState>) {
	const customerFilterStore = useCustomerFilterStore()
	const data = ref<ExposureVulnerabilities | null>(null)
	const error = ref<string | null>(null)
	// EPSS order was asked for, and CoPilot had no scores to rank by. Judged on the answer shown,
	// never on the order just picked, whose answer is still on the way.
	const unranked = ref(false)
	const { loading, run } = useLatestRequest()

	function load() {
		const query = { ...state.value, pageSize: PAGE_SIZE }
		return run(
			async signal => {
				const response = await Api.exposure.getVulnerabilities(
					query,
					customerFilterStore.queryCustomerCodes,
					signal
				)
				if (signal.aborted) return
				data.value = response.data
				unranked.value = query.sort === "epss" && response.data.sorted_by !== "epss"
				error.value = null
			},
			err => {
				error.value = getApiErrorMessage(err as ApiError) || i18nGlobal.t("exposure.vulnerabilities.loadFailed")
			}
		)
	}

	// The store replaces the selection array on every change: no deep watch needed. The criticality
	// is a new array on every navigation, another tab's included, so its values are watched.
	watch(
		[
			() => state.value.severity,
			() => state.value.search,
			() => state.value.criticality.join(),
			() => state.value.sort,
			() => state.value.page,
			() => customerFilterStore.queryCustomerCodes
		],
		load,
		{ immediate: true }
	)

	return { data, error, loading, unranked, reload: load }
}

export function useExposureCompliance() {
	const customerFilterStore = useCustomerFilterStore()
	const data = ref<ExposureCompliance | null>(null)
	const error = ref<string | null>(null)
	const { loading, run } = useLatestRequest()

	function load() {
		return run(
			async signal => {
				const response = await Api.exposure.getCompliance(customerFilterStore.queryCustomerCodes, signal)
				if (signal.aborted) return
				data.value = response.data
				error.value = null
			},
			err => {
				error.value = getApiErrorMessage(err as ApiError) || i18nGlobal.t("exposure.compliance.loadFailed")
			}
		)
	}

	watch(() => customerFilterStore.queryCustomerCodes, load, { immediate: true })

	return { data, error, loading, reload: load }
}
