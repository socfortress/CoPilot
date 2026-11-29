"""Which customer a Wazuh agent belongs to, read from its groups (#1381).

Customer provisioning creates one Wazuh group per operating system for each customer,
`<OS>_<customer code>` (`Windows_acme`, `Linux_acme`, `Mac_acme`), and that group's shared
agent.conf gives the agent its `customer` label, the label ingest routes the agent's events by.

An agent can be in several groups, in any order. One enrolled before its customer existed in
CoPilot keeps `default` first and gets its customer's group added after it, and Wazuh applies
every group's configuration, so its events carry the right customer whatever the order. The
sync used to read only the first group (`default`), so such an agent never reached its
customer, and a first group like `web_servers` named a customer `servers` that the
`agents.customer_code` foreign key refused, so the agent wasn't synced at all.

Every group is read now. A group names a customer when the text after its first underscore is a
customer code; groups that name none (`default`, `web_servers`) are ignored. When the groups
name two different customers the agent is given neither. Wazuh lets the most recently assigned
group's label win, but nothing guarantees that `GET /agents` lists groups in assignment order,
and guessing wrong would put one customer's endpoint in front of another customer's analysts and
responders. An agent nobody can prove ownership of stays with the admins, the sync names it, and
removing the wrong group settles it on the next sync.
"""

from dataclasses import dataclass
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Tuple


class CustomerCodes:
    """The customer codes a group's suffix is looked up in.

    An exact match comes first. Otherwise a match ignoring case, when only one code has that
    spelling: MySQL compares `customer_code` without case, so `Windows_ACME` always reached
    customer `acme` through the foreign key and SQL filters, and returning the stored spelling
    keeps Python's own comparisons (tenant checks) agreeing with them.
    """

    def __init__(self, codes: Iterable[str]):
        self._exact = {code for code in codes if code}
        spellings: Dict[str, List[str]] = {}
        for code in self._exact:
            spellings.setdefault(code.casefold(), []).append(code)
        self._folded = {key: found[0] for key, found in spellings.items() if len(found) == 1}

    def lookup(self, text: str) -> Optional[str]:
        """The stored code `text` names, or None."""
        if text in self._exact:
            return text
        return self._folded.get(text.casefold())


@dataclass(frozen=True)
class GroupCustomer:
    """What an agent's groups say about its customer."""

    customer_code: Optional[str] = None
    """The customer as stored in `customers`. None when no group names one, or several do."""

    group: Optional[str] = None
    """The group the customer was read from (the last one naming it)."""

    claimed_by: Tuple[str, ...] = ()
    """When several customers' groups hold the agent: those customers, in group order."""


def group_customer(group: str, customer_codes: CustomerCodes) -> Optional[str]:
    """The customer `<prefix>_<customer code>` names, or None for any other group."""
    prefix, separator, suffix = group.partition("_")
    if not (prefix and separator and suffix):
        return None
    return customer_codes.lookup(suffix)


def customer_from_groups(groups: Optional[Iterable[str]], customer_codes: CustomerCodes) -> GroupCustomer:
    """The customer an agent's groups name, wherever those groups sit in the list."""
    named: List[Tuple[str, str]] = []
    for group in groups or ():
        if not isinstance(group, str):
            continue
        customer_code = group_customer(group, customer_codes)
        if customer_code is not None:
            named.append((group, customer_code))

    customers = tuple(dict.fromkeys(customer_code for _, customer_code in named))
    if not customers:
        return GroupCustomer()
    if len(customers) > 1:
        return GroupCustomer(claimed_by=customers)
    return GroupCustomer(customer_code=customers[0], group=named[-1][0])
