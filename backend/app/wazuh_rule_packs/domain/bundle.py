"""
Verifying a Wazuh rules release ("socfortress-wazuh-rules-bundle/1") before anything of it is read.

A bundle is JSON: ``{"bundle_format", "manifest": base64, "signature": base64, "files": {name: base64}}``. SOCFortress
signs the manifest's exact bytes (canonical JSON) with Ed25519; the manifest names every file with its SHA-256, so
the signature covers the files too. Nothing outside the manifest is trusted: the outer JSON only carries the bytes.

The order is load-bearing: the signature is checked before the manifest is parsed, and the manifest must then name the
key that verified it. Every refusal is a ``BundleRefused`` whose message names no value from the bundle but key ids,
file names and pack ids that already matched their patterns.
"""

import base64
import binascii
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Dict
from typing import List
from typing import Mapping
from typing import Optional

from pydantic import ValidationError

from app.signed_release import TrustedKey
from app.signed_release import UntrustedSignature
from app.signed_release import find_signer
from app.signed_release import utc_text
from app.wazuh_rule_packs.schema.manifest import DECODERS_DIR
from app.wazuh_rule_packs.schema.manifest import RULES_DIR
from app.wazuh_rule_packs.schema.manifest import Manifest
from app.wazuh_rule_packs.schema.manifest import Pack
from app.wazuh_rule_packs.schema.manifest import ReleaseFile

BUNDLE_FORMAT = "socfortress-wazuh-rules-bundle/1"
MAX_BUNDLE_BYTES = 16 * 1024 * 1024
SIGNATURE_BYTES = 64


class BundleRefused(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class VerifiedRelease:
    manifest: Manifest
    files: Mapping[str, bytes]
    key_id: str
    bundle_sha256: str
    manifest_sha256: str

    @property
    def sequence(self) -> int:
        return self.manifest.sequence

    def file(self, name: str) -> Optional[ReleaseFile]:
        return next((f for f in self.manifest.files if f.name == name), None)

    def pack(self, pack_id: str) -> Optional[Pack]:
        return next((p for p in self.manifest.packs if p.id == pack_id), None)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def lf(data: bytes) -> bytes:
    """DATA with every CRLF made LF, as the release tool hashes it (``sha256_lf``)."""
    return data.replace(b"\r\n", b"\n")


def _b64(value: object, what: str) -> bytes:
    if not isinstance(value, str):
        raise BundleRefused(f"The bundle's {what} is not base64 text.")
    try:
        return base64.b64decode(value.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError):
        raise BundleRefused(f"The bundle's {what} is not base64.")


def _no_duplicates(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError("a key is repeated")
        seen[key] = value
    return seen


def _no_constants(name):
    raise ValueError(f"{name} is not JSON")


def _manifest_document(raw: bytes) -> object:
    """The manifest's JSON: ASCII only, no repeated key, no NaN or Infinity, as the release tool writes it."""
    try:
        text = raw.decode("ascii")
        return json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_no_constants)
    except (UnicodeDecodeError, ValueError):
        raise BundleRefused("The signed manifest is not the canonical JSON the release tool writes.")


def _first_problem(error: ValidationError) -> str:
    """Where the manifest breaks its format: field names and positions only, never the value."""
    first = error.errors()[0] if error.errors() else {}
    location = ".".join(str(part) for part in first.get("loc", ())) or "the manifest"
    return f"The signed manifest does not match its format (at {location})."


def _check_consistency(manifest: Manifest, files: Dict[str, bytes]) -> None:
    names = [f.name for f in manifest.files]
    if len(set(names)) != len(names):
        raise BundleRefused("The signed manifest names a file twice.")
    if set(files) != set(names):
        raise BundleRefused("The bundle's files are not exactly the files its signed manifest names.")
    for entry in manifest.files:
        content = files[entry.name]
        if len(content) != entry.size or sha256(content) != entry.sha256:
            raise BundleRefused(f"{entry.name} is not the file the signed manifest names (size or SHA-256).")
        if sha256(lf(content)) != entry.sha256_lf:
            raise BundleRefused(f"{entry.name}'s line-ending-free SHA-256 is not the one the signed manifest names.")
    pack_ids = [p.id for p in manifest.packs]
    if len(set(pack_ids)) != len(pack_ids):
        raise BundleRefused("The signed manifest names a pack twice.")
    by_name = {f.name: f for f in manifest.files}
    for entry in manifest.files:
        if entry.pack not in pack_ids:
            raise BundleRefused(f"{entry.name} belongs to a pack the signed manifest doesn't list.")
    for pack in manifest.packs:
        if pack.changed_in > manifest.sequence:
            raise BundleRefused(f"Pack {pack.id} changed in a later release than this one.")
        for listed, directory in ((pack.files, RULES_DIR), (pack.decoders, DECODERS_DIR)):
            for name in listed:
                entry = by_name.get(name)
                if entry is None or entry.pack != pack.id or entry.dir != directory:
                    raise BundleRefused(f"Pack {pack.id} lists {name}, which isn't one of its files in {directory}.")
    for sample in manifest.samples:
        if sample.pack not in pack_ids:
            raise BundleRefused("A sample event belongs to a pack the signed manifest doesn't list.")


def verify_bundle(raw: bytes, keys: List[TrustedKey], moment: datetime) -> VerifiedRelease:
    """The release RAW holds, verified with KEYS (not empty) as of MOMENT; BundleRefused when it can't be trusted."""
    if not keys:
        raise ValueError("no trusted release key: the caller says 'not configured' before asking")
    if len(raw) > MAX_BUNDLE_BYTES:
        raise BundleRefused(f"The bundle is larger than {MAX_BUNDLE_BYTES // (1024 * 1024)} MiB.")
    try:
        bundle = json.loads(raw)
    except (UnicodeDecodeError, ValueError):
        raise BundleRefused("The bundle is not JSON.")
    if not isinstance(bundle, dict) or bundle.get("bundle_format") != BUNDLE_FORMAT:
        raise BundleRefused(f"The bundle is not a {BUNDLE_FORMAT} bundle.")
    manifest_bytes = _b64(bundle.get("manifest"), "manifest")
    signature = _b64(bundle.get("signature"), "signature")
    if len(signature) != SIGNATURE_BYTES:
        raise BundleRefused("The bundle's signature is not a 64-byte Ed25519 signature.")
    try:
        signer = find_signer(keys, signature, manifest_bytes, moment)
    except UntrustedSignature as e:
        if e.expired is not None:
            raise BundleRefused(
                f"The release is signed with release key {e.expired.key_id}, which this CoPilot stopped trusting on "
                f"{utc_text(e.expired.not_after)}: update CoPilot to trust the key SOCFortress signs with now.",
            )
        trusted = ", ".join(e.trusted_key_ids) or "none"
        raise BundleRefused(f"The signature doesn't verify with a release key this CoPilot trusts ({trusted}).")
    document = _manifest_document(manifest_bytes)
    try:
        manifest = Manifest.model_validate(document)
    except ValidationError as e:
        raise BundleRefused(_first_problem(e))
    if manifest.key_id != signer.key_id:
        raise BundleRefused(f"The signed manifest names release key {manifest.key_id}, but {signer.key_id} signed it.")
    encoded = bundle.get("files")
    if not isinstance(encoded, dict):
        raise BundleRefused("The bundle has no files object.")
    files = {name: _b64(value, "file content") for name, value in encoded.items()}
    _check_consistency(manifest, files)
    return VerifiedRelease(
        manifest=manifest,
        files=files,
        key_id=signer.key_id,
        bundle_sha256=sha256(raw),
        manifest_sha256=sha256(manifest_bytes),
    )
