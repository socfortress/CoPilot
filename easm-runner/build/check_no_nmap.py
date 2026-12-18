"""Fail when the runner's image holds any part of Nmap.

The published image must never contain Nmap (route C, README "Nmap"): the MSSP adds it
in an image layer of their own. Two ways to look, with one list of names:

    # inside the image, as the Dockerfile's last RUN does
    python3 -I check_no_nmap.py --root /

    # from outside, without running anything in the image, as CI does
    docker export "$(docker create IMAGE)" | tar -tf - | python3 -I check_no_nmap.py --list - --min-paths 1000

``--min-paths`` makes a listing that failed (an empty pipe reads as "nothing found") fail too.

A path is Nmap's when one of its components is a name Nmap installs (its programs, its
data files, its script directories), starts with one of them and a dot or a hyphen (man
pages, ``nmap-common``), or ends in ``.nse``. The runner's own ``nmap_xml.py`` is not.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Iterable
from collections.abc import Iterator

# What Nmap's ``make install`` and Debian's nmap, nmap-common and ncat packages install.
NAMES = frozenset(
    {
        "nmap",
        "ncat",
        "nping",
        "ndiff",
        "zenmap",
        "nselib",
        "nse_main.lua",
        "nmap-services",
        "nmap-service-probes",
        "nmap-os-db",
        "nmap-protocols",
        "nmap-rpc",
        "nmap-mac-prefixes",
        "nmap-payloads",
        "nmap.dtd",
        "nmap.xsl",
    },
)
PREFIXES = tuple(f"{name}{separator}" for name in ("nmap", "ncat", "nping", "ndiff", "zenmap") for separator in (".", "-"))
SUFFIXES = (".nse",)
# Pseudo file systems: never part of an image.
SKIP_ROOTS = ("/proc", "/sys", "/dev")
MAX_REPORTED = 50


def is_nmap_component(name: str) -> bool:
    lowered = name.lower()
    return lowered in NAMES or lowered.startswith(PREFIXES) or lowered.endswith(SUFFIXES)


def is_nmap_path(path: str) -> bool:
    return any(is_nmap_component(part) for part in path.replace("\\", "/").split("/") if part and part != ".")


def walk(root: str) -> Iterator[str]:
    """Every path under ``root`` on its file system (like ``find -xdev``), links not followed."""
    device = os.lstat(root).st_dev
    for directory, dirs, files in os.walk(root, followlinks=False):
        kept = []
        for name in dirs:
            path = os.path.join(directory, name)
            if path in SKIP_ROOTS:
                continue
            try:
                if os.lstat(path).st_dev != device:
                    continue
            except OSError:
                continue
            kept.append(name)
        dirs[:] = kept
        for name in dirs + files:
            yield os.path.join(directory, name)


def find_nmap(paths: Iterable[str]) -> tuple[list[str], int]:
    """The paths that are Nmap's, and how many paths were looked at."""
    found = []
    seen = 0
    for path in paths:
        path = path.rstrip("\n")
        if not path:
            continue
        seen += 1
        if is_nmap_path(path):
            found.append(path)
    return found, seen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail when an image holds any part of Nmap.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--root", help="walk this directory (the image's /)")
    source.add_argument("--list", help="read paths, one a line, from this file (- for stdin)")
    parser.add_argument("--min-paths", type=int, default=0, help="fail when fewer paths than this were looked at")
    args = parser.parse_args(argv)
    if args.root:
        found, seen = find_nmap(walk(args.root))
    elif args.list == "-":
        found, seen = find_nmap(sys.stdin)
    else:
        with open(args.list, encoding="utf-8", errors="replace") as handle:
            found, seen = find_nmap(handle)
    if seen < args.min_paths:
        print(f"Only {seen} paths were looked at, fewer than {args.min_paths}: the listing failed.", file=sys.stderr)
        return 1
    if found:
        print("Nmap must not be in this image (README, 'Nmap'). Found:", file=sys.stderr)
        for path in found[:MAX_REPORTED]:
            print(f"  {path}", file=sys.stderr)
        if len(found) > MAX_REPORTED:
            print(f"  ... and {len(found) - MAX_REPORTED} more", file=sys.stderr)
        return 1
    print(f"No part of Nmap in the image ({seen} paths looked at).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
