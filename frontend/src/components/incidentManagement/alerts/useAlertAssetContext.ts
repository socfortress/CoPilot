import type { AlertAssetContext } from "@/types/agents"
import type { ApiError } from "@/types/common"
import axios from "axios"
import { onScopeDispose, shallowRef } from "vue"
import Api from "@/api"
import { getApiErrorMessage } from "@/utils"

/**
 * An alert's assets, each with the agent it was matched to and what the SOC recorded about it (#1410).
 * The backend matches among the alert's own customer's agents only.
 */
export function useAlertAssetContext() {
	const assets = shallowRef<AlertAssetContext[]>([])
	const loading = shallowRef(false)
	const failure = shallowRef<string | null>(null)
	let controller: AbortController | null = null

	async function load(alertId: number) {
		controller?.abort()
		controller = new AbortController()
		const { signal } = controller
		loading.value = true
		failure.value = null
		try {
			const res = await Api.incidentManagement.alerts.getAlertAssetContext(alertId, signal)
			if (signal.aborted) return
			assets.value = res.data.assets ?? []
		} catch (err) {
			if (signal.aborted || axios.isCancel(err)) return
			assets.value = []
			failure.value = getApiErrorMessage(err as ApiError) || "Couldn't read the assets' context"
		} finally {
			// A newer load is the one still running.
			if (!signal.aborted) loading.value = false
		}
	}

	onScopeDispose(() => controller?.abort())

	return { assets, loading, failure, load }
}
