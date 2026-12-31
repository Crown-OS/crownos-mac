"""Exercise the package checkout with a local ISO history and a runner-only Mac patch."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class PrepareISOTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.iso = self.root / "iso"
        self.iso.mkdir()
        self.script = self.root / "scripts/prepare-crownos-iso"
        self.script.parent.mkdir()
        shutil.copy(Path(__file__).resolve().parents[1] / "scripts" / self.script.name, self.script)
        self.env = self.root / "github-env"

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.iso, *args], text=True).strip()

    def write(self, path, text):
        file = self.iso / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def test_replay_preserves_mac_files_and_records_fetchable_version(self):
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.write("packages/system.list", "base\nlinux\n")
        self.write("scripts/lib.sh", 'iso_version() { git describe --tags --exact-match; }\n')
        legacy = self.commit("old layout")
        self.write("packages/system.list", "base\n")
        self.write("packages/platforms/apple-silicon/platform.list", "scx-tools\n")
        for name in ("base", "platform", "keyring", "release"):
            self.write(f"packaging/crownos-{name}/PKGBUILD", name)
        platform = self.commit("split platform packages")
        self.git("tag", "1.0.0")
        self.git("clone", "--bare", "-q", ".", str(self.root / "origin"))
        self.git("remote", "add", "origin", str(self.root / "origin"))
        (self.root / "config").mkdir()
        (self.root / "config/crownos-mac.env").write_text(
            f"CROWNOS_ISO_LEGACY_PIN={legacy}\nCROWNOS_ISO_PLATFORM_PIN={platform}\nCROWNOS_PLATFORM=apple-silicon\n")

        for pin in (legacy, platform):
            with self.subTest(pin=pin):
                self.git("switch", "-q", "--detach", pin)
                if pin == legacy:
                    self.write("packages/system.list", "base\nlinux\nlinux-headers\n")
                self.write("packages/desktop.list", "v4l2loopback-dkms\n")
                self.commit("Mac camera")
                self.env.write_text("")
                subprocess.run([self.script, self.iso, pin], check=True, env=os.environ | {"GITHUB_ENV": str(self.env)})
                self.assertEqual(self.env.read_text(), f"CROWNOS_RELEASE_VERSION=1.0.0\nCROWNOS_BUILD_ID={platform}\n")
                self.assertEqual(self.git("rev-parse", "HEAD^"), platform)
                self.assertEqual((self.iso / "packages/system.list").read_text(), "base\n")
                self.assertEqual((self.iso / "packages/desktop.list").read_text(), "v4l2loopback-dkms\n")
