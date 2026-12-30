#!/usr/bin/env python3
"""Pin and check the exact Aurora image and CrownOS packages of a Mac release.

config/release-lock.json names one Aurora payload, one package build made
against that payload, and the Macs qualified with the pair. release.yml builds
only from this file, so a new Aurora image or package build never reaches a
release on its own.

  release_lock.py pin --version X.Y.Z --minimum-installer X.Y.Z --aurora DIR
      --packages DIR --packages-tag TAG --model Mac14,2=apple,j413 ... [--output FILE]
  release_lock.py show LOCK FIELD
  release_lock.py verify LOCK --version X.Y.Z [--aurora DIR] [--packages DIR]

The Aurora directory is the output of fetch-aurora. The packages directory
holds every asset of a packages-<run id> release.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

DEFAULT_LOCK = Path(__file__).resolve().parent.parent / "config/release-lock.json"
VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
DIGEST = re.compile(r"[0-9a-f]{64}")
HARDWARE_MODEL = re.compile(r"[A-Za-z]+\d+,\d+")
BOARD = re.compile(r"apple,j\d+[a-z]*")
SHAPE = {
    "": {"schema_version", "version", "minimum_installer", "aurora", "packages", "models"},
    "aurora": {"tag", "payload_sha256", "metadata_sha256", "catalog_sha256"},
    "packages": {"tag", "sha256sums_sha256", "workspace_commit", "iso_commit"},
}


class LockError(ValueError):
    pass


def require(condition: object, message: str) -> None:
    if not condition:
        raise LockError(message)


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate(lock: dict) -> dict:
    require(set(lock) == SHAPE[""] and lock["schema_version"] == 1, "unsupported release lock")
    for section in ("aurora", "packages"):
        require(isinstance(lock[section], dict) and set(lock[section]) == SHAPE[section],
                f"the {section} section is incomplete")
        for name, value in lock[section].items():
            if name.endswith("_sha256"):
                require(DIGEST.fullmatch(value), f"{section}.{name} is not a SHA-256 digest")
            if name.endswith("_commit"):
                require(re.fullmatch(r"[0-9a-f]{40}", value), f"{section}.{name} is not a commit")
    for name in ("version", "minimum_installer"):
        require(VERSION.fullmatch(lock[name]), f"{name} must be X.Y.Z")
    require(re.fullmatch(r"payload-[a-z0-9-]+-\d+", lock["aurora"]["tag"]), "invalid Aurora tag")
    require(re.fullmatch(r"packages-\d+", lock["packages"]["tag"]), "invalid packages tag")
    models = lock["models"]
    require(isinstance(models, dict) and models, "a release needs at least one qualified Mac")
    for model, board in models.items():
        require(HARDWARE_MODEL.fullmatch(model) and BOARD.fullmatch(board),
                f"invalid model {model}={board}")
    require(len(set(models.values())) == len(models), "two models name the same board")
    return lock


def aurora_pins(directory: Path) -> dict:
    environment = dict(line.split("=", 1) for line in (directory / "aurora.env").read_text().splitlines())
    return {
        "tag": environment["AURORA_TAG"],
        "payload_sha256": sha256_file(Path(environment["AURORA_ZIP"])),
        "metadata_sha256": sha256_file(Path(environment["AURORA_METADATA"])),
        "catalog_sha256": sha256_file(Path(environment["AURORA_CATALOG"])),
    }


def package_pins(directory: Path, tag: str, aurora_tag: str, version: str) -> dict:
    """Checks that SHA256SUMS covers exactly the files, then that the packages
    were compiled against the pinned Aurora root."""
    sums = directory / "SHA256SUMS"
    listed = {}
    for line in sums.read_text().splitlines():
        digest, _, name = line.partition("  ")
        require(DIGEST.fullmatch(digest) and name and "/" not in name and name not in listed,
                "malformed SHA256SUMS")
        listed[name] = digest
    present = {path.name for path in directory.iterdir()} - {sums.name}
    require(present == set(listed), f"SHA256SUMS does not match the files: {sorted(present ^ set(listed))}")
    for name, digest in listed.items():
        path = directory / name
        require(path.is_file() and not path.is_symlink() and sha256_file(path) == digest,
                f"{name} does not match SHA256SUMS")
    require(any(re.search(r"\.pkg\.tar\.\w+$", name) for name in listed), "the build holds no packages")
    require("failed-components.txt" not in listed, "a component failed in this package build")
    build = json.loads((directory / "build.json").read_text())
    require(build.get("version") == version, f"package build must be for CrownOS {version}")
    require(build["aurora_tag"] == aurora_tag,
            f"the packages were built against {build['aurora_tag']}, not {aurora_tag}")
    return {"tag": tag, "sha256sums_sha256": sha256_file(sums),
            "workspace_commit": build["workspace_commit"], "iso_commit": build["iso_commit"]}


def verify(lock: dict, version: str, aurora: Path | None, packages: Path | None) -> None:
    require(lock["version"] == version, f"the lock pins {lock['version']}, not {version}")
    if aurora:
        require(aurora_pins(aurora) == lock["aurora"], "the Aurora image differs from the lock")
    if packages:
        found = package_pins(packages, lock["packages"]["tag"], lock["aurora"]["tag"], version)
        require(found == lock["packages"], "the packages differ from the lock")


def show(lock: dict, field: str) -> str:
    value: object = lock
    for part in field.split("."):
        require(isinstance(value, dict) and part in value, f"no field {field}")
        value = value[part]
    return value if isinstance(value, str) else json.dumps(value)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    pin = commands.add_parser("pin")
    pin.add_argument("--version", required=True)
    pin.add_argument("--minimum-installer", required=True)
    pin.add_argument("--aurora", type=Path, required=True)
    pin.add_argument("--packages", type=Path, required=True)
    pin.add_argument("--packages-tag", required=True)
    pin.add_argument("--model", action="append", required=True, metavar="MODEL=BOARD")
    pin.add_argument("--output", type=Path, default=DEFAULT_LOCK)
    show_command = commands.add_parser("show")
    show_command.add_argument("lock", type=Path)
    show_command.add_argument("field")
    check = commands.add_parser("verify")
    check.add_argument("lock", type=Path)
    check.add_argument("--version", required=True)
    check.add_argument("--aurora", type=Path)
    check.add_argument("--packages", type=Path)
    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "pin":
            aurora = aurora_pins(arguments.aurora)
            lock = validate({
                "schema_version": 1,
                "version": arguments.version,
                "minimum_installer": arguments.minimum_installer,
                "aurora": aurora,
                "packages": package_pins(arguments.packages, arguments.packages_tag, aurora["tag"], arguments.version),
                "models": dict(item.split("=", 1) for item in arguments.model if "=" in item),
            })
            arguments.output.write_text(json.dumps(lock, indent=2) + "\n")
            print(f"pinned {arguments.output}")
            return 0
        lock = validate(json.loads(arguments.lock.read_text()))
        if arguments.command == "show":
            print(show(lock, arguments.field))
        else:
            verify(lock, arguments.version, arguments.aurora, arguments.packages)
            print(f"release {arguments.version} matches the lock")
    except (LockError, KeyError, OSError, json.JSONDecodeError) as error:
        print(f"release-lock: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
