#!/usr/bin/env python3
"""Make the signed CrownOS catalog from the Aurora catalog of the base image.

The Aurora catalog of the payload that the CrownOS image is layered on already
lists every supported Mac with its native metadata. This keeps those models and
replaces only what changed: the payload and metadata artifacts (URL, size,
digests, parts) and the installation profile. The sequence is the issue time in
seconds, so a newer catalog always has a higher sequence.

Outputs in --output:
  catalog.json          the exact bytes that are signed
  catalog.json.sig      raw 64-byte Ed25519 signature of catalog.json
  catalog.signed.json   {"schema_version": 1, "catalog": b64, "signature": b64}
  trust-root.ed25519.pub  raw 32-byte public key

The private key is a raw 32-byte Ed25519 seed, read from the file named by
--key or, when --key is "-", as base64 from the CROWNOS_CATALOG_KEY variable.

Usage:
  make-catalog.py --aurora-catalog FILE --payload-dir DIR --base-url URL
                  --profile NAME --key FILE|- --output DIR [--channel NAME]
                  [--installer-url URL] [--minimum-installer X.Y.Z]
                  [--release-lock FILE] [--now ISO8601]

--release-lock limits the catalog to the boards that the release qualified.
"""
from __future__ import annotations

import argparse
import base64
import datetime
import hashlib
import json
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

PART_SUFFIX = ".part"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def artifact(path: Path, base_url: str) -> dict:
    return {
        "sourceURL": f"{base_url}/{path.name}",
        "fileName": path.name,
        "sizeBytes": path.stat().st_size,
    }


def load_key(argument: str) -> Ed25519PrivateKey:
    if argument == "-":
        seed = base64.b64decode(os.environ["CROWNOS_CATALOG_KEY"])
    else:
        seed = Path(argument).read_bytes()
    if len(seed) != 32:
        raise ValueError("the catalog key must be a raw 32-byte Ed25519 seed")
    return Ed25519PrivateKey.from_private_bytes(seed)


def payload_files(payload_dir: Path) -> tuple[Path, Path, list[Path], str]:
    delivery = json.loads((payload_dir / "delivery.json").read_text())
    names = list(delivery["artifacts"])
    zip_name = next(name for name in names if name.endswith(".zip"))
    metadata_name = next(name for name in names if name.endswith(".json"))
    parts = sorted(payload_dir.glob(zip_name + PART_SUFFIX + "*"))
    if not parts:
        raise ValueError("the payload must be split into parts")
    zip_digest = delivery["artifacts"][zip_name]["sha256"]
    if sum(part.stat().st_size for part in parts) != delivery["artifacts"][zip_name]["bytes"]:
        raise ValueError("the parts do not add up to the payload size")
    return payload_dir / zip_name, payload_dir / metadata_name, parts, zip_digest


def build_catalog(aurora: dict, payload_dir: Path, base_url: str, profile: str,
                  channel: str, installer_url: str | None, now: datetime.datetime,
                  minimum_installer: str | None = None, boards: set[str] | None = None) -> dict:
    zip_path, metadata_path, parts, zip_digest = payload_files(payload_dir)
    zip_size = sum(part.stat().st_size for part in parts)
    payload = {
        "sourceURL": f"{base_url}/{zip_path.name}",
        "fileName": zip_path.name,
        "sizeBytes": zip_size,
        "parts": [dict(artifact(part, base_url), sha256="sha256:" + sha256_file(part)) for part in parts],
    }
    metadata = artifact(metadata_path, base_url)
    metadata_digest = "sha256:" + sha256_file(metadata_path)
    evidence = "crownos-" + zip_path.stem

    models = []
    for model in aurora["models"]:
        if model.get("status") != "enabled":
            continue
        if boards is not None and model["deviceIdentifier"] not in boards:
            continue
        model = dict(model)
        model.update({
            "payloadArtifact": payload,
            "payloadDigest": "sha256:" + zip_digest,
            "metadataArtifact": metadata,
            "metadataDigest": metadata_digest,
            "installationProfile": profile,
            "evidenceRevision": evidence,
        })
        models.append(model)
    if not models:
        raise ValueError("the Aurora catalog has no enabled model")
    if boards is not None:
        missing = boards - {model["deviceIdentifier"] for model in models}
        if missing:
            raise ValueError(f"Aurora does not enable the qualified boards {sorted(missing)}")

    catalog = {
        "schemaVersion": aurora["schemaVersion"],
        "channel": channel,
        "sequence": int(now.timestamp()),
        "issuedAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "installer": dict(aurora.get("installer", {})),
        "models": models,
    }
    if installer_url:
        catalog["installer"]["downloadURL"] = installer_url
    if minimum_installer:
        catalog["installer"]["minimumVersion"] = minimum_installer
        catalog["installer"]["latestVersion"] = minimum_installer
    return catalog


def write_outputs(catalog: dict, key: Ed25519PrivateKey, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    document = (json.dumps(catalog, indent=2) + "\n").encode()
    signature = key.sign(document)
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    key.public_key().verify(signature, document)
    (output / "catalog.json").write_bytes(document)
    (output / "catalog.json.sig").write_bytes(signature)
    (output / "trust-root.ed25519.pub").write_bytes(public)
    envelope = {
        "schema_version": 1,
        "catalog": base64.b64encode(document).decode(),
        "signature": base64.b64encode(signature).decode(),
    }
    (output / "catalog.signed.json").write_text(json.dumps(envelope) + "\n")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--aurora-catalog", type=Path, required=True)
    parser.add_argument("--payload-dir", type=Path, required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--channel", default="testing")
    parser.add_argument("--installer-url")
    parser.add_argument("--minimum-installer")
    parser.add_argument("--release-lock", type=Path)
    parser.add_argument("--now")
    arguments = parser.parse_args(argv)

    now = (datetime.datetime.fromisoformat(arguments.now) if arguments.now
           else datetime.datetime.now(datetime.timezone.utc))
    aurora = json.loads(arguments.aurora_catalog.read_text())
    boards = None
    if arguments.release_lock:
        boards = set(json.loads(arguments.release_lock.read_text())["models"].values())
    catalog = build_catalog(aurora, arguments.payload_dir, arguments.base_url.rstrip("/"),
                            arguments.profile, arguments.channel, arguments.installer_url, now,
                            arguments.minimum_installer, boards)
    write_outputs(catalog, load_key(arguments.key), arguments.output)
    print(f"catalog: {len(catalog['models'])} models, sequence {catalog['sequence']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
