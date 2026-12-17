"""
Signed test releases for the rule pack deploy tests (#1447, PR D): manifests built here, in the release tool's format
(``schema/manifest.py``), signed with a throwaway Ed25519 key and verified with ``verify_bundle``, so a test holds the
same ``VerifiedRelease`` a stored release gives.
"""

import base64
import hashlib
import json
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from datetime import timezone
from typing import Dict
from typing import List
from typing import Sequence
from typing import Tuple

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.hazmat.primitives.serialization import PublicFormat

from app.signed_release import parse_trusted_key
from app.wazuh_rule_packs.domain.bundle import BUNDLE_FORMAT
from app.wazuh_rule_packs.domain.bundle import VerifiedRelease
from app.wazuh_rule_packs.domain.bundle import verify_bundle
from app.wazuh_rule_packs.domain.rules_xml import parse_rules

MOMENT = datetime(2026, 12, 14, tzinfo=timezone.utc)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def lf_sha(data: bytes) -> str:
    return sha(data.replace(b"\r\n", b"\n"))


def rule(rule_id, level=3, *, if_sid=None, if_group=None, if_matched_sid=None, overwrite=False, lists=(), description=None, match="probe"):
    """One <rule>, as a pack would write it."""
    head = f'<rule id="{rule_id}" level="{level}"' + (' overwrite="yes"' if overwrite else "") + ">"
    body = []
    if if_sid:
        body.append(f"<if_sid>{if_sid}</if_sid>")
    if if_group:
        body.append(f"<if_group>{if_group}</if_group>")
    if if_matched_sid:
        body.append(f"<if_matched_sid>{if_matched_sid}</if_matched_sid>")
    for path in lists:
        body.append(f'<list field="data.key" lookup="match_key">{path}</list>')
    body.append(f"<match>{match}</match>")
    body.append(f"<description>{description or f'Rule {rule_id}'}</description>")
    return head + "\n    " + "\n    ".join(body) + "\n  </rule>"


def rules_file(group: str, *rules: str) -> bytes:
    return (f'<group name="{group}">\n  ' + "\n  ".join(rules) + "\n</group>\n").encode()


@dataclass
class File:
    name: str
    pack: str
    content: bytes
    dir: str = "etc/rules"
    previous: List[bytes] = field(default_factory=list)  # earlier contents under this name
    replaces: List[Tuple[str, List[bytes]]] = field(default_factory=list)  # earlier names, with their contents


class Signer:
    def __init__(self, key_id: str = "copilot-deploy-test"):
        self.private = Ed25519PrivateKey.generate()
        self.key_id = key_id
        public = self.private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.trusted = parse_trusted_key({"key_id": key_id, "public_key": b64(public)})

    def sign(self, manifest: dict, files: Dict[str, bytes]) -> bytes:
        manifest_bytes = json.dumps(dict(manifest, key_id=self.key_id), sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
        return json.dumps(
            {
                "bundle_format": BUNDLE_FORMAT,
                "manifest": b64(manifest_bytes),
                "signature": b64(self.private.sign(manifest_bytes)),
                "files": {name: b64(content) for name, content in files.items()},
            },
        ).encode()


def _entry(f: File) -> dict:
    rules = parse_rules(f.content) if f.dir == "etc/rules" else []
    ids = {r.id for r in rules}
    return {
        "name": f.name,
        "path": f"{f.pack}/{f.name}",
        "dir": f.dir,
        "pack": f.pack,
        "sha256": sha(f.content),
        "sha256_lf": lf_sha(f.content),
        "size": len(f.content),
        "rule_ids": [r.id for r in rules],
        "overwrites": [r.id for r in rules if r.overwrite],
        "level0": [r.id for r in rules if r.level == 0],
        "parents": {
            "rules": sorted({p for r in rules for p in r.if_sid if p not in ids}),
            "groups": sorted({g for r in rules for g in r.if_group}),
        },
        "lists": sorted({path for r in rules for path in r.lists}),
        "previous": [lf_sha(c) for c in f.previous],
        "replaces": [{"name": name, "sha256_lf": [lf_sha(c) for c in contents]} for name, contents in f.replaces],
    }


def make_release(
    signer: Signer,
    sequence: int,
    files: Sequence[File],
    titles: Dict[str, str],
    *,
    tested: Sequence[str] = ("4.14.7",),
) -> Tuple[bytes, VerifiedRelease]:
    manifest = {
        "format": "socfortress-wazuh-rules/1",
        "channel": "stable",
        "sequence": sequence,
        "commit": f"{sequence:040x}",
        "created_at": "2026-12-14T00:00:00Z",
        "wazuh_tested": list(tested),
        "files": [_entry(f) for f in files],
        "packs": [
            {
                "id": pack_id,
                "title": title,
                "summary": f"{title} rules.",
                "folder": pack_id,
                "ranges": [],
                "files": [f.name for f in files if f.pack == pack_id and f.dir == "etc/rules"],
                "decoders": [f.name for f in files if f.pack == pack_id and f.dir == "etc/decoders"],
                "prerequisites": [],
                "review_by": [],
                "changed_in": sequence,
            }
            for pack_id, title in titles.items()
        ],
        "removed": [],
        "samples": [],
    }
    raw = signer.sign(manifest, {f.name: f.content for f in files})
    return raw, verify_bundle(raw, [signer.trusted], MOMENT)
