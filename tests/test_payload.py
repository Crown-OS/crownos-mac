"""Checks repack-payload.py and make-catalog.py on a small fake Aurora payload.

Run: python3 -m unittest discover -s tests
"""
import base64
import hashlib
import importlib.util
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


repack = load("repack-payload")
catalog = load("make-catalog")


def fake_aurora(directory: Path) -> tuple[Path, Path, dict]:
    aurora_zip = directory / "arch-minimal-build-1.zip"
    with zipfile.ZipFile(aurora_zip, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
        archive.writestr("aurora-volume.icns", b"icon")
        archive.writestr("boot.img", b"boot" * 1000)
        archive.writestr("esp/m1n1/boot.bin", b"m1n1")
        archive.writestr("root.img", b"old root")
    metadata = {"os_list": [{
        "name": "Aurora Alarm (minimal)", "default_os_name": "Aurora Alarm",
        "package": aurora_zip.name, "installation_profile": "arch-minimal", "layout_kind": "alarm-btrfs-v1",
        "partitions": [
            {"name": "EFI", "type": "EFI", "size": "536870912B", "source": "esp"},
            {"name": "Boot", "type": "Linux", "size": "1073741824B", "image": "boot.img"},
            {"name": "Root", "type": "Linux", "size": "8B", "image": "root.img", "expand": True},
        ],
    }]}
    metadata_path = directory / "installer-data-arch-minimal.json"
    metadata_path.write_text(json.dumps(metadata))
    aurora_catalog = {
        "schemaVersion": 5, "channel": "testing", "sequence": 1, "issuedAt": "2026-01-01T00:00:00Z",
        "installer": {"downloadURL": "https://example.invalid/aurora"},
        "models": [
            {"deviceIdentifier": "apple,j613", "status": "enabled", "installationProfile": "arch-minimal"},
            {"deviceIdentifier": "apple,j000", "status": "disabled", "installationProfile": "arch-minimal"},
        ],
    }
    return aurora_zip, metadata_path, aurora_catalog


class PayloadTest(unittest.TestCase):
    def test_repeated_local_release_stops_before_rebuilding_the_zip(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source, metadata, _ = fake_aurora(directory)
            root_image = directory / "root.img"
            root_image.write_bytes(b"first build")
            output = directory / "out"
            arguments = ["--aurora-zip", str(source), "--aurora-metadata", str(metadata),
                         "--root-image", str(root_image), "--profile", "desktop",
                         "--title", "CrownOS", "--release-id", "local", "--output", str(output)]
            self.assertEqual(repack.main(arguments), 0)
            original = {file.name: file.read_bytes() for file in output.iterdir()}
            root_image.write_bytes(b"second build")
            with patch.object(repack, "copy_members", wraps=repack.copy_members) as copy:
                with self.assertRaises(FileExistsError):
                    repack.main(arguments)
                copy.assert_not_called()
            self.assertEqual({file.name: file.read_bytes() for file in output.iterdir()}, original)

    def test_reusing_a_release_cannot_mix_new_and_old_parts(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(repack, "PART_BYTES", 8):
            payload = Path(temporary) / "fixture.zip"
            original = bytes(range(19))
            payload.write_bytes(original)
            repack.split(payload)
            payload.write_bytes(b"shorter")
            with self.assertRaises(FileExistsError):
                repack.split(payload)
            parts = sorted(payload.parent.glob("fixture.zip.part*"))
            self.assertEqual(b"".join(part.read_bytes() for part in parts), original)
            self.assertEqual(payload.read_bytes(), b"shorter")

    def test_a_changed_payload_leaves_no_partial_release(self):
        for initial_size in (9, 11):
            with self.subTest(initial_size=initial_size), tempfile.TemporaryDirectory() as temporary:
                payload = Path(temporary) / "fixture.zip"
                payload.write_bytes(b"0123456789")
                with (patch.object(repack, "PART_BYTES", 8),
                      patch.object(Path, "stat", return_value=SimpleNamespace(st_size=initial_size)),
                      self.assertRaises(OSError)):
                    repack.split(payload)
                self.assertEqual(payload.read_bytes(), b"0123456789")
                self.assertEqual(list(payload.parent.glob("fixture.zip.part*")), [])

    def test_split_keeps_exact_parts_and_the_final_partial_part(self):
        for size in (8, 9, 16, 19):
            with self.subTest(size=size), tempfile.TemporaryDirectory() as temporary:
                payload = Path(temporary) / "fixture.zip"
                data = bytes(range(size))
                payload.write_bytes(data)
                with patch.object(repack, "PART_BYTES", 8), patch.object(repack, "COPY_BYTES", 3):
                    self.assertEqual(repack.split(payload), (size, hashlib.sha256(data).hexdigest()))
                self.assertFalse(payload.exists())
                parts = sorted(payload.parent.glob("fixture.zip.part*"))
                self.assertEqual([part.read_bytes() for part in parts],
                                 [data[offset:offset + 8] for offset in range(0, size, 8)])

    def test_repack_and_sign(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            aurora_zip, metadata_path, aurora_catalog = fake_aurora(directory)
            new_root = directory / "root.img"
            new_root.write_bytes(b"new root with crownos" * 100)
            output = directory / "out"
            repack.main(["--aurora-zip", str(aurora_zip), "--aurora-metadata", str(metadata_path),
                         "--root-image", str(new_root), "--profile", "crownos-desktop",
                         "--title", "CrownOS", "--release-id", "7", "--output", str(output)])

            parts = sorted(output.glob("crownos-desktop-7.zip.part*"))
            self.assertEqual(len(parts), 1)
            joined = directory / "joined.zip"
            joined.write_bytes(b"".join(part.read_bytes() for part in parts))
            with zipfile.ZipFile(joined) as archive, zipfile.ZipFile(aurora_zip) as original:
                self.assertEqual(archive.namelist(), original.namelist())
                self.assertEqual(archive.read("root.img"), new_root.read_bytes())
                for name in ("boot.img", "esp/m1n1/boot.bin", "aurora-volume.icns"):
                    self.assertEqual(archive.read(name), original.read(name))

            delivery = json.loads((output / "delivery.json").read_text())
            self.assertEqual(delivery["artifacts"]["crownos-desktop-7.zip"]["sha256"],
                             hashlib.sha256(joined.read_bytes()).hexdigest())
            system = json.loads((output / "installer-data-crownos-desktop.json").read_text())["os_list"][0]
            self.assertEqual(system["installation_profile"], "crownos-desktop")
            self.assertEqual(system["package"], "crownos-desktop-7.zip")
            self.assertEqual(system["layout_kind"], "alarm-btrfs-v1")
            self.assertEqual(system["partitions"][2]["size"], f"{new_root.stat().st_size}B")

            key_path = directory / "key"
            key_path.write_bytes(bytes(range(32)))
            aurora_catalog_path = directory / "catalog.json"
            aurora_catalog_path.write_text(json.dumps(aurora_catalog))
            signed = directory / "signed"
            catalog.main(["--aurora-catalog", str(aurora_catalog_path), "--payload-dir", str(output),
                          "--base-url", "https://example.invalid/download/image-7", "--profile", "crownos-desktop",
                          "--key", str(key_path), "--output", str(signed)])
            envelope = json.loads((signed / "catalog.signed.json").read_text())
            # The installer app (SignedCatalogEnvelope.decode) takes exactly these
            # keys, an integer schema_version and strict base64.
            self.assertEqual(set(envelope), {"schema_version", "catalog", "signature"})
            self.assertIs(type(envelope["schema_version"]), int)
            self.assertEqual(envelope["schema_version"], 1)
            base64.b64decode(envelope["catalog"], validate=True)
            base64.b64decode(envelope["signature"], validate=True)
            document = base64.b64decode(envelope["catalog"])
            Ed25519PublicKey.from_public_bytes((signed / "trust-root.ed25519.pub").read_bytes()).verify(
                base64.b64decode(envelope["signature"]), document)
            body = json.loads(document)
            self.assertEqual(body["channel"], "testing")
            self.assertEqual([model["deviceIdentifier"] for model in body["models"]], ["apple,j613"])
            model = body["models"][0]
            self.assertEqual(model["installationProfile"], "crownos-desktop")
            self.assertEqual(model["payloadDigest"], "sha256:" + delivery["artifacts"]["crownos-desktop-7.zip"]["sha256"])
            self.assertTrue(model["payloadArtifact"]["parts"][0]["sourceURL"].startswith("https://example.invalid/download/image-7/"))


if __name__ == "__main__":
    unittest.main()
