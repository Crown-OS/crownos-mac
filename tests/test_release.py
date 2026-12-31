"""Checks the release lock, the update repository and its manifest with
synthetic files, a stub of the crownos-iso publishing code and a key that
exists only for the test.

Run: python3 -m unittest discover -s tests
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from contextlib import chdir, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
COMMIT = "a" * 40


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release_lock = load("release_lock")
release_draft = load("release_draft")
repository_manifest = load("make-repository-manifest")
catalog = load("make-catalog")


class TemporaryDirectoryTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)


class ReleaseDraftTest(TemporaryDirectoryTest):
    def setUp(self):
        super().setUp()
        self.enterContext(chdir(self.directory))
        self.enterContext(patch.dict(os.environ, GITHUB_REF_NAME="v1.2.3", GITHUB_SHA=COMMIT,
                                     CROWNOS_RELEASE_VERSION="1.2.3", GITHUB_RUN_ID="9",
                                     GITHUB_RUN_ATTEMPT="2", GITHUB_OUTPUT="outputs", RELEASE_ID="42"))
        Path("out").mkdir()
        Path("out/catalog.json").write_bytes(b"catalog")
        self.draft = {"id": 42, "tag_name": "draft-9-2", "target_commitish": COMMIT, "draft": True}
        self.asset = {"name": "catalog.json", "state": "uploaded",
                      "digest": "sha256:" + hashlib.sha256(b"catalog").hexdigest()}
        self.releases = [{"tag_name": "draft-9-1"}]
        self.published = []
        self.enterContext(patch.object(release_draft, "api", side_effect=self.api))

    def api(self, path, *args):
        if "PATCH" in args:
            self.published.append((path, args))
        return {"commits/v1.2.3": {"sha": COMMIT}, "releases?per_page=100": [self.releases],
                "releases": self.draft, "releases/42": self.draft,
                "releases/42/assets?per_page=100": [[self.asset]]}[path]

    def test_retries_publish_only_the_new_draft_by_id(self):
        with patch.object(subprocess, "run") as upload:
            release_draft.run("upload")
            self.assertEqual(upload.call_args.args[0][3], "draft-9-2")
        self.assertEqual(Path("outputs").read_text(), "release_id=42\n")
        release_draft.run("publish")
        self.assertEqual(len(self.published), 1)
        self.assertEqual(self.published[0][0], "releases/42")
        self.assertIn("tag_name=v1.2.3", self.published[0][1])

    def test_wrong_attempt_changed_upload_or_existing_tag_stops_publication(self):
        for item, change in [(self.draft, {"tag_name": "draft-9-1"}), (self.draft, {"draft": False}),
                             (self.asset, {"digest": "changed"}), (self.asset, {"name": "other"})]:
            with patch.dict(item, change), self.assertRaises(ValueError):
                release_draft.run("publish")
        self.releases.append({"tag_name": "v1.2.3"})
        with self.assertRaises(ValueError):
            release_draft.run("upload")
        self.assertFalse(self.published)

    def test_image_retries_the_same_draft_and_recognizes_a_lost_response(self):
        for published in (False, True):
            with self.subTest(published=published), patch.object(subprocess, "run") as upload, \
                    patch.object(release_draft.time, "sleep") as sleep:
                self.draft.update(tag_name="draft-image-9-2", draft=True)
                self.published.clear()

                def fail_once(path, *args):
                    result = self.api(path, *args)
                    if "PATCH" in args and len(self.published) == 1:
                        if published:
                            self.draft.update(tag_name="image-9", draft=False)
                        raise subprocess.CalledProcessError(1, "gh api")
                    return result

                with patch.object(release_draft, "api", side_effect=fail_once), redirect_stdout(StringIO()):
                    release_draft.publish_image("Inputs: test")
                upload.assert_called_once()
                self.assertEqual(upload.call_args.args[0][3], "draft-image-9-2")
                sleep.assert_called_once_with(10)
                self.assertEqual(len(self.published), 1 if published else 2)
                for path, args in self.published:
                    self.assertEqual(path, "releases/42")
                    self.assertIn("tag_name=image-9", args)
                    self.assertIn("make_latest=true", args)

    def test_image_refuses_a_different_draft_or_damaged_upload(self):
        self.draft["tag_name"] = "draft-image-9-2"
        for item, change in [(self.draft, {"target_commitish": "another"}), (self.draft, {"tag_name": "draft-image-9-1"}),
                             (self.asset, {"digest": "wrong"})]:
            with patch.dict(item, change), patch.object(subprocess, "run"), self.assertRaises(ValueError):
                release_draft.publish_image("Inputs: test")
        self.assertFalse(self.published)


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class ReleaseSelectionTest(unittest.TestCase):
    def test_publication_order_wins_when_releases_share_a_commit(self):
        releases = [{"tagName": tag, "isDraft": draft, "createdAt": "2026-12-27", "publishedAt": date}
                    for tag, draft, date in [("packages-3", True, None), ("image-4", False, "2026-12-31"),
                                             ("packages-2", False, "2026-12-30"), ("packages-1", False, "2026-12-27")]]
        result = subprocess.check_output(
            ["bash", "-c", 'source "$1"; gh() { cat; }; latest_release repo packages-', "-", SCRIPTS / "lib.sh"],
            input=json.dumps(releases), text=True)
        self.assertEqual(result.strip(), "packages-2")


class ReleaseLockTest(TemporaryDirectoryTest):
    def setUp(self):
        super().setUp()
        self.aurora = self.directory / "aurora"
        self.aurora.mkdir()
        for name in ("payload.zip", "installer-data.json", "catalog.json"):
            (self.aurora / name).write_text(name)
        (self.aurora / "aurora.env").write_text(
            f"AURORA_TAG=payload-arch-minimal-7\nAURORA_ZIP={self.aurora}/payload.zip\n"
            f"AURORA_METADATA={self.aurora}/installer-data.json\nAURORA_CATALOG={self.aurora}/catalog.json\n")
        self.packages = self.directory / "packages"
        self.packages.mkdir()
        (self.packages / "crownbar-1-1-aarch64.pkg.tar.zst").write_text("package")
        self.write_build("payload-arch-minimal-7")
        self.lock = self.directory / "lock.json"

    def write_build(self, aurora_tag, version="1.2.3"):
        (self.packages / "build.json").write_text(json.dumps(
            {"aurora_tag": aurora_tag, "version": version, "workspace_commit": COMMIT, "iso_commit": "b" * 40}))
        self.write_sums()

    def write_sums(self):
        files = [path for path in sorted(self.packages.iterdir()) if path.name != "SHA256SUMS"]
        (self.packages / "SHA256SUMS").write_text("".join(
            f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in files))

    def pin(self, *models):
        return release_lock.main([
            "pin", "--version", "1.2.3", "--minimum-installer", "1.0.0", "--aurora", str(self.aurora),
            "--packages", str(self.packages), "--packages-tag", "packages-9", "--output", str(self.lock),
            *(argument for model in models for argument in ("--model", model))])

    def verify(self, version="1.2.3"):
        return release_lock.main(["verify", str(self.lock), "--version", version,
                                  "--aurora", str(self.aurora), "--packages", str(self.packages)])

    def test_accepts_only_the_pinned_pair(self):
        self.assertEqual(self.pin("Mac14,2=apple,j413"), 0)
        self.assertEqual(self.verify(), 0)
        self.assertEqual(self.verify("1.2.4"), 1)
        (self.aurora / "payload.zip").write_text("newer")
        self.assertEqual(self.verify(), 1)

    def test_refuses_changed_or_additional_packages(self):
        self.pin("Mac14,2=apple,j413")
        (self.packages / "extra-1-1-any.pkg.tar.zst").write_text("extra")
        self.assertEqual(self.verify(), 1)
        self.write_sums()
        self.assertEqual(self.verify(), 1)

    def test_refuses_packages_built_against_another_image(self):
        self.write_build("payload-arch-minimal-6")
        self.assertEqual(self.pin("Mac14,2=apple,j413"), 1)
        self.assertFalse(self.lock.exists())

    def test_refuses_packages_from_another_crownos_version(self):
        self.write_build("payload-arch-minimal-7", "1.2.4")
        self.assertEqual(self.pin("Mac14,2=apple,j413"), 1)
        self.assertFalse(self.lock.exists())

    def test_refuses_an_incomplete_build_and_bad_models(self):
        self.assertEqual(self.pin("j413"), 1)
        self.assertEqual(self.pin("Mac14,2=apple,j413", "Mac14,7=apple,j413"), 1)
        (self.packages / "failed-components.txt").write_text("crowndock\n")
        self.write_sums()
        self.assertEqual(self.pin("Mac14,2=apple,j413"), 1)


class CatalogBoardsTest(TemporaryDirectoryTest):
    def test_a_release_names_only_the_qualified_boards(self):
        (self.directory / "installer-data.json").write_text("{}")
        (self.directory / "payload.zip.part00").write_text("payload")
        (self.directory / "delivery.json").write_text(json.dumps({"artifacts": {
            "payload.zip": {"sha256": "0" * 64, "bytes": 7}, "installer-data.json": {}}}))
        aurora = {"schemaVersion": 5, "installer": {}, "models": [
            {"deviceIdentifier": board, "status": "enabled"} for board in ("apple,j413", "apple,j613")]}
        now = catalog.datetime.datetime(2026, 1, 1, tzinfo=catalog.datetime.timezone.utc)

        def build(boards):
            return catalog.build_catalog(aurora, self.directory, "https://example.invalid", "crownos-desktop",
                                         "stable", None, now, "1.0.0", boards)

        result = build({"apple,j413"})
        self.assertEqual([model["deviceIdentifier"] for model in result["models"]], ["apple,j413"])
        self.assertEqual(result["installer"]["minimumVersion"], "1.0.0")
        with self.assertRaises(ValueError):
            build({"apple,j413", "apple,j999"})


class RepositoryManifestTest(unittest.TestCase):
    packages = {"crownos-base": "0.1-1", "crownos-keyring": "0.1-1", "crownos-release": "1.2.3-1",
                "crownos-platform-apple-silicon": "0.1-1", "crownbar": "0.1-1"}

    def build(self, **changes):
        arguments = {"packages": self.packages, "installable": set(self.packages), "version": "1.2.3",
                     "build_id": COMMIT, "channel": "stable", "previous": ["1.0.0", "1.2.3"]} | changes
        return repository_manifest.build_manifest(**arguments)

    def test_names_the_platform_and_the_upgrade_steps(self):
        manifest = tomllib.loads(repository_manifest.to_toml(self.build()))
        self.assertEqual((manifest["platform"], manifest["architecture"]), ("apple-silicon", "aarch64"))
        self.assertEqual(manifest["releases"], ["1.0.0", "1.2.3"])
        self.assertIn({"name": "crownos-release", "version": "1.2.3-1"}, manifest["package"])

    def test_refuses_a_repository_that_does_not_fit_the_image(self):
        without_platform = {name: version for name, version in self.packages.items() if "platform" not in name}
        for changes in ({"packages": without_platform}, {"installable": set(self.packages) | {"missing"}},
                        {"version": "1.2.4"}, {"version": "1.2.3.r1.gabcdef0"}, {"build_id": "main"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.build(**changes)


class UpdateRepositoryTest(unittest.TestCase):
    def section(self, channel):
        return subprocess.run(["bash", "-c", 'source "$1"; update_repository_conf "$2"', "-", SCRIPTS / "lib.sh", channel],
                              capture_output=True, text=True, check=False)

    def test_a_channel_needs_signed_packages(self):
        conf = self.section("v1.2.3").stdout
        self.assertIn("SigLevel = Required DatabaseOptional\n", conf)
        self.assertIn("Server = https://download.crownos.org/repo/apple-silicon/v1.2.3/$arch\n", conf)
        self.assertNotIn("TrustAll", conf)
        self.assertNotEqual(self.section("v1.2.3/../x").returncode, 0)

    def test_a_testing_image_without_a_key_keeps_its_repository(self):
        self.assertIn("releases/download/packages\n", self.section("").stdout)


STUB_LIBRARY = """
die() { echo "error: $*" >&2; exit 1; }
require_tools() { :; }
toml() { :; }
"""
STUB_REPOSITORY = """
release_tag() { echo "repo-$CROWNOS_PLATFORM-$1"; }
manifest_published() { [[ -e $STATE/$1 ]]; }
verified_manifest_field() { jq -r ".$2" "$STATE/$1"; }
asset_index() { cat "$STATE/$1.index"; }
asset_field() { awk -v name="$2" -v field="$3" '$1 == name { print $field }' <<<"$1"; }
check_repository_manifest() { grep -q 'platform = "apple-silicon"' "$1"; }
sign_file() { touch "$1.sig"; }
publish_repository() {
    python3 - "$3/manifest.toml" >"$STATE/$1" <<'EOF'
import json, sys, tomllib
print(json.dumps(tomllib.load(open(sys.argv[1], "rb"))))
EOF
    (cd "$2" && for f in *.pkg.tar.zst; do echo "$f 1 sha256:$(sha256sum "$f" | cut -d' ' -f1)"; done) >"$STATE/$1.index"
}
"""


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class PublishRepositoryTest(TemporaryDirectoryTest):
    def setUp(self):
        super().setUp()
        for name, text in (("lib.sh", STUB_LIBRARY), ("repo.sh", STUB_REPOSITORY)):
            path = self.directory / "iso/scripts" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        for name in ("state", "repository"):
            (self.directory / name).mkdir()
        self.package = self.directory / "repository/crownbar.pkg.tar.zst"
        self.package.write_text("package")

    def publish(self, channel, version="1.2.3", build=COMMIT):
        names = RepositoryManifestTest.packages | {"crownos-release": f"{version}-1"}
        (self.directory / "repository/packages.tsv").write_text(
            "".join(f"{name}\t{package_version}\tany\n" for name, package_version in names.items()))
        (self.directory / "crownos.list").write_text("\n".join(names))
        return subprocess.run(
            [SCRIPTS / "publish-repository", self.directory / "iso", self.directory / "repository",
             self.directory / "crownos.list", channel], check=False, capture_output=True, text=True,
            env=os.environ | {"STATE": str(self.directory / "state"), "GPGKEY": "test",
                              "CROWNOS_RELEASE_VERSION": version, "CROWNOS_BUILD_ID": build}).returncode

    def published(self, channel):
        return json.loads((self.directory / "state" / f"repo-apple-silicon-{channel}").read_text())

    def test_stable_follows_an_immutable_version(self):
        self.assertNotEqual(self.publish("stable"), 0)
        self.assertEqual(self.publish("v1.2.3"), 0)
        self.assertEqual(self.publish("stable"), 0)
        self.assertEqual(self.publish("v1.2.3"), 0)
        self.assertNotEqual(self.publish("v1.2.3", build="c" * 40), 0)
        self.package.write_text("rebuilt")
        self.assertNotEqual(self.publish("v1.2.3"), 0)
        self.assertNotEqual(self.publish("stable"), 0)

    def test_refuses_another_first_boot_list(self):
        self.assertEqual(self.publish("v1.2.3"), 0)
        stored = self.published("v1.2.3")
        stored["packages"].append("other")
        (self.directory / "state/repo-apple-silicon-v1.2.3").write_text(json.dumps(stored))
        self.assertNotEqual(self.publish("v1.2.3"), 0)
        self.assertNotEqual(self.publish("stable"), 0)

    def test_stable_records_its_history_and_does_not_go_back(self):
        for version in ("1.2.3", "1.3.0"):
            self.publish(f"v{version}", version)
            self.assertEqual(self.publish("stable", version), 0)
        self.assertEqual(self.published("stable")["releases"], ["1.2.3", "1.3.0"])
        self.assertNotEqual(self.publish("stable", "1.2.3"), 0)
        self.assertNotEqual(self.publish("v2.0.0", "1.3.0"), 0)


@unittest.skipUnless(shutil.which("repo-add") and shutil.which("gpg"), "needs pacman and gpg")
class IndexRepositoryTest(TemporaryDirectoryTest):
    def test_signs_packages_and_refuses_another_architecture(self):
        home = self.directory / "gnupg"
        home.mkdir(mode=0o700)
        environment = os.environ | {"GNUPGHOME": str(home), "GPGKEY": "test@example.invalid"}
        self.addCleanup(subprocess.run, ["gpgconf", "--kill", "gpg-agent"], env=environment)
        subprocess.run(["gpg", "--batch", "--quiet", "--passphrase", "", "--quick-gen-key", "test@example.invalid"],
                       env=environment, check=True, capture_output=True)
        repository = self.directory / "repository"
        repository.mkdir()

        def package(name, architecture):
            content = self.directory / name
            content.mkdir()
            (content / ".PKGINFO").write_text(
                f"pkgname = {name}\npkgbase = {name}\npkgver = 1.0-1\npkgdesc = test\narch = {architecture}\nsize = 0\n")
            subprocess.run(["bsdtar", "--zstd", "-cf", repository / f"{name}-1.0-1-{architecture}.pkg.tar.zst",
                            "-C", content, ".PKGINFO"], check=True)

        def index():
            return subprocess.run([SCRIPTS / "index-repository", repository], env=environment,
                                  check=False, capture_output=True, text=True)

        package("crownbar", "aarch64")
        result = index()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((repository / "packages.tsv").read_text(), "crownbar\t1.0-1\taarch64\n")
        for name in ("crownbar-1.0-1-aarch64.pkg.tar.zst", "crownos.db"):
            subprocess.run(["gpg", "--batch", "--verify", repository / f"{name}.sig", repository / name],
                           env=environment, check=True, capture_output=True)
        self.assertFalse((repository / "crownos.db").is_symlink())
        package("intel", "x86_64")
        self.assertNotEqual(index().returncode, 0)


if __name__ == "__main__":
    unittest.main()
