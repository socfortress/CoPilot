"""Whether a Velociraptor client runs on an agent's machine, by the network cards both tools report.

Besides its host name, the network cards' addresses (MAC) are the one thing Wazuh's inventory and
Velociraptor's client record both hold about a machine, and they write them the same way. With several
customers they decide which machine an agent's collections, commands and quarantine go to
(`matching.py`), so anything unclear is "not the same machine":

- Only network cards count, never the adapters software adds (VPNs, bridges, containers): those come
  and go, and many have one fixed address on every machine.
- More than half of the agent's cards must be the client's. Not all of them: Velociraptor records a
  machine's cards when its client enrols and when someone interrogates it, and a dock comes and goes.
- An address that two machines can have proves nothing: one made from an IP address, a VM's name or a
  fixed range (`REPEATED_ADDRESSES`), or one that clients with several other host names report.

Endpoints report both lists themselves: this tells machines apart, it doesn't authenticate them.
"""

import re
from collections import defaultdict
from typing import Any
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import Optional
from typing import Set

from app.agents.velociraptor.schema.agents import VelociraptorClient

#: How the addresses start that a hypervisor or cloud can give to machines of two customers.
REPEATED_ADDRESSES = (
    "00:15:5d",  # Hyper-V: the host's IP address and a counter
    "00:1a:4a:16:01",  # oVirt: one default range
    "00:1d:d8",  # System Center VMM: one default range
    "02:42",  # Docker: the container's IP address
    "42:01",  # Google Cloud: the VM's internal IP address
    "52:54:00:12:34",  # QEMU: its default address
    "58:9c:fc",  # bhyve: the VM's name
)

#: A machine renamed or installed again under another name leaves its old clients in Velociraptor, with
#: the same cards. An address under more other host names than this is many machines'.
EARLIER_NAMES = 2

_ADDRESS = re.compile(r"[0-9a-f]{2}(?::[0-9a-f]{2}){5}")
#: Windows: the description of an adapter that isn't a card. SR-IOV's "Virtual Function" is one.
_SOFTWARE_ADAPTER = re.compile(r"virtual(?! function)|vpn|\btap\b|tunnel|loopback|miniport", re.IGNORECASE)
#: Linux and macOS: the interface names cards get (eth0, ens192, enp3s0, em1, wlp2s0, wwan0, bond0, en0).
_CARD_NAME = re.compile(r"eth|en|em|wl|ww|bond|team")


def _address(value: Any) -> Optional[str]:
    """A card's address, or None: a tunnel's has another length or is all zeros, and an odd first byte
    is a group's."""
    address = value.strip().lower() if isinstance(value, str) else ""
    if not _ADDRESS.fullmatch(address) or address == "00:00:00:00:00:00" or int(address[:2], 16) % 2:
        return None
    return address


def _is_card(interface: Dict[str, Any]) -> bool:
    adapter, name = interface.get("adapter"), interface.get("name")
    if isinstance(adapter, str) and adapter.strip():  # only Windows agents send one
        return not _SOFTWARE_ADAPTER.search(adapter)
    return isinstance(name, str) and bool(_CARD_NAME.match(name))


def cards_of(interfaces: Iterable[Any]) -> FrozenSet[str]:
    """The addresses of the network cards in Wazuh's list of a machine's interfaces."""
    addresses = (_address(item.get("mac")) for item in interfaces if isinstance(item, dict) and _is_card(item))
    return frozenset(address for address in addresses if address)


def _addresses_of(client: VelociraptorClient) -> Set[str]:
    return {address for address in map(_address, client.os_info.mac_addresses or ()) if address}


class ClientCards:
    """Compares agents' network cards with the clients', knowing every client in Velociraptor."""

    def __init__(self, clients: Iterable[VelociraptorClient]):
        self._host_names: Dict[str, Set[str]] = defaultdict(set)
        for client in clients:
            for address in _addresses_of(client):
                self._host_names[address].add(client.os_info.hostname)

    def same_machine(self, cards: FrozenSet[str], client: VelociraptorClient) -> bool:
        """Whether more than half of an agent's cards are the client's. No cards, no proof."""
        shared = [card for card in cards & _addresses_of(client) if self._is_one_machines(card, client.os_info.hostname)]
        return 2 * len(shared) > len(cards)

    def _is_one_machines(self, address: str, host_name: str) -> bool:
        return not address.startswith(REPEATED_ADDRESSES) and len(self._host_names[address] - {host_name}) <= EARLIER_NAMES
