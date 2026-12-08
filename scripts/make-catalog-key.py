#!/usr/bin/env python3
"""Make a new CrownOS catalog signing key, once.

Writes the public key to keys/crownos-catalog.ed25519.pub (commit it, and give
the same file to the installer app) and prints the private seed as base64.
Store that line as the CROWNOS_CATALOG_KEY secret of the publishing repository
and in a password manager. It is not written to disk.
"""
import base64
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

public_path = Path(__file__).resolve().parent.parent / "keys" / "crownos-catalog.ed25519.pub"
if public_path.exists() and "--force" not in sys.argv:
    sys.exit(f"{public_path} exists; a new key makes every installed app distrust new catalogs. Use --force.")
key = Ed25519PrivateKey.generate()
seed = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
public_path.parent.mkdir(parents=True, exist_ok=True)
public_path.write_bytes(key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))
print(f"public key: {public_path}", file=sys.stderr)
print(base64.b64encode(seed).decode())
