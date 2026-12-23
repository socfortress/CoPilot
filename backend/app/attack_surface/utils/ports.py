"""Which ports a scan covered (#1468), from the list the runner reports for each pass, in Nmap's own
syntax: ``1,3-4,22``, with a ``U:`` before UDP ports. A port missing from a result says something only
when the pass covered it."""

from bisect import bisect_right
from typing import Any
from typing import List
from typing import Tuple

HIGHEST = 65535


def _span(part: str) -> Tuple[int, int]:
    low, _, high = part.partition("-")
    return int(low), int(high or low)


class PortSet:
    """The ports of a list. A part that can't be read is left out: it covers nothing."""

    def __init__(self, spec: Any) -> None:
        spans: List[Tuple[int, int]] = []
        for part in spec.split(",") if isinstance(spec, str) else []:
            try:
                low, high = _span(part.rpartition(":")[2].strip())
            except ValueError:
                continue
            if 0 <= low <= high <= HIGHEST:
                spans.append((low, high))
        self._spans = sorted(spans)
        self._starts = [low for low, _ in self._spans]

    def __contains__(self, port: int) -> bool:
        # Nmap's lists don't overlap, so only the last span starting at or before the port can hold it.
        at = bisect_right(self._starts, port) - 1
        return at >= 0 and self._spans[at][1] >= port


ALL_PORTS = PortSet(f"1-{HIGHEST}")
