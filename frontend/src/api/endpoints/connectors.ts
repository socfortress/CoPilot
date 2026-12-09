import type { Connector, ConnectorRequestPayload } from "@/types/connectors"
import type { FlaskBaseResponse } from "@/types/flask"
import { HttpClient } from "../http-client"

export default {
	getAll(signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { connectors: Connector[] }>("/connectors", { signal })
	},
	/** Saves the settings, then checks the connection: `connector` carries what the check left, `message` says it. */
	update(connectorId: string | number, payload: ConnectorRequestPayload) {
		return HttpClient.put<FlaskBaseResponse & { connector: Connector }>(`/connectors/${connectorId}`, payload)
	},
	verify(connectorId: string | number) {
		return HttpClient.post<FlaskBaseResponse & { connectionSuccessful: boolean }>(
			`/connectors/verify/${connectorId}`
		)
	},
	/** Saves the file (Velociraptor's API config), then checks the connection, like `update`. */
	upload(connectorId: string | number, formData: FormData) {
		return HttpClient.post<FlaskBaseResponse & { connector_verified?: boolean }>(
			`/connectors/upload/${connectorId}`,
			formData
		)
	}
}
