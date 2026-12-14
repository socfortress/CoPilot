import type {
	Deployment,
	DeploymentSummary,
	DeployPreview,
	DeployRequest,
	DeploySelection,
	DeployStarted,
	FileDiff,
	PacksOverview,
	SyncCheck,
	SyncStatus
} from "@/types/wazuh-rule-packs"
import { HttpClient } from "../http-client"

// The SOCFortress Wazuh rule packs (#1447), for admins. Only deploy and rollback change the Wazuh manager.

const base = "/wazuh_rule_packs"

export default {
	status(signal?: AbortSignal) {
		return HttpClient.get<SyncStatus>(`${base}/status`, { signal })
	},
	/** Every pack against the manager; refresh reads the manager again instead of the last minute's read. */
	packs(refresh = false, signal?: AbortSignal) {
		return HttpClient.get<PacksOverview>(`${base}/packs`, { params: { refresh }, signal })
	},
	/** Check for a newer release now; 409 while one is under way. */
	checkNow() {
		return HttpClient.post<SyncCheck>(`${base}/sync`)
	},
	/** A release's bundle.json, for a CoPilot that can't reach GitHub. */
	upload(file: File) {
		const form = new FormData()
		form.append("file", file)
		return HttpClient.post<SyncCheck>(`${base}/bundle`, form)
	},
	setIgnored(packId: string, ignored: boolean) {
		const url = `${base}/packs/${encodeURIComponent(packId)}/ignore`
		return ignored ? HttpClient.post(url) : HttpClient.delete(url)
	},
	fileDiff(packId: string, fileName: string, signal?: AbortSignal) {
		return HttpClient.get<FileDiff>(
			`${base}/packs/${encodeURIComponent(packId)}/files/${encodeURIComponent(fileName)}/diff`,
			{
				signal
			}
		)
	},
	/** What deploying SELECTION would do on the manager, read now. Writes nothing. */
	preview(selection: DeploySelection, signal?: AbortSignal) {
		return HttpClient.post<DeployPreview>(`${base}/preview`, selection, { signal })
	},
	/**
	 * Deploy what a preview showed (202, then poll the deployment). A 409 carries `preview` when the manager or the
	 * release changed since that review, or the deploy is blocked.
	 */
	deploy(body: DeployRequest) {
		return HttpClient.post<DeployStarted>(`${base}/deploy`, body)
	},
	deployments(signal?: AbortSignal) {
		return HttpClient.get<DeploymentSummary[]>(`${base}/deployments`, { signal })
	},
	deployment(id: string, signal?: AbortSignal) {
		return HttpClient.get<Deployment>(`${base}/deployments/${encodeURIComponent(id)}`, { signal })
	},
	/** Put a deployment's files back as they were before it (202, then poll the rollback's own deployment). */
	rollback(id: string) {
		return HttpClient.post<DeployStarted>(`${base}/deployments/${encodeURIComponent(id)}/rollback`)
	}
}
