/** Dates as text for the Attack Surface pages (#1468). */
import { formatDate } from "@/utils/format"

/** A date in the user's format. `formatDate` answers with what it was given when it can't read it: text either way. */
export function dateText(value: string, format: string): string {
	return String(formatDate(value, format))
}
