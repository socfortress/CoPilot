import type { Customer } from "@/types/customers"
import Api from "@/api"

/** Provided by the alerts list: filters it by one customer, in place. */
export const ALERTS_FILTER_BY_CUSTOMER = "alerts-filter-by-customer"

/** Provided by the cases list: filters it by one customer, in place. */
export const CASES_FILTER_BY_CUSTOMER = "cases-filter-by-customer"

// One read per customer for the page's life: a list shows the same customer on many cards. A failed
// read is forgotten, so the next opening asks again.
const reads = new Map<string, Promise<Customer | null>>()

/** The customer's record (`GET /customers/{code}`), shared by every card that asks for it. */
export function readCustomer(code: string): Promise<Customer | null> {
	let read = reads.get(code)
	if (!read) {
		read = Api.customers.getCustomers({ code }).then(res => res.data.customer ?? res.data.customers?.[0] ?? null)
		read.catch(() => reads.delete(code))
		reads.set(code, read)
	}
	return read
}

/** Forget every read (logout): `GET /customers` is scoped to the caller. */
export function resetCustomerReads() {
	reads.clear()
}
