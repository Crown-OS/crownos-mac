#!/usr/bin/env python3
"""Write the manifest.toml that crownos-updated reads for Apple Silicon Macs.

  make-repository-manifest.py --packages packages.tsv --installable crownos.list
      --version VERSION --build-id COMMIT --channel testing|stable
      [--previous-releases JSON] [--output FILE]

packages.tsv comes from index-repository. crownos.list comes from
collect-runtime: an update must not ask for a package that the image left out.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

PLATFORM = "apple-silicon"
ARCHITECTURE = "aarch64"
PLATFORM_PACKAGE = f"crownos-platform-{PLATFORM}"
REQUIRED = {"crownos-base", "crownos-keyring", "crownos-release", PLATFORM_PACKAGE}
VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:\.r(\d+)\.g[0-9a-f]{4,40})?")


def order(version: str) -> tuple[int, ...]:
    match = VERSION.fullmatch(version)
    if not match:
        raise ValueError(f"not a CrownOS version: {version}")
    return tuple(int(part or 0) for part in match.groups())


def build_manifest(packages: dict[str, str], installable: set[str], version: str, build_id: str,
                   channel: str, previous: list[str]) -> dict:
    if channel not in ("testing", "stable") or (channel == "stable" and ".r" in version):
        raise ValueError("a stable manifest needs a release version")
    if not re.fullmatch(r"[0-9a-f]{40}", build_id):
        raise ValueError("the build ID is a commit")
    if missing := REQUIRED - set(packages):
        raise ValueError(f"the repository misses {sorted(missing)}")
    if missing := (REQUIRED - installable) | (installable - set(packages)):
        raise ValueError(f"the image and the repository disagree about {sorted(missing)}")
    if packages["crownos-release"].rsplit("-", 1)[0] != version:
        raise ValueError(f"crownos-release is {packages['crownos-release']}, not {version}")
    return {
        "version": version,
        "build_id": build_id,
        "platform": PLATFORM,
        "architecture": ARCHITECTURE,
        "channel": channel,
        "restart": "reboot",
        "notes": "notes.md",
        "releases": [release for release in previous if order(release) < order(version)] + [version],
        "packages": sorted(installable),
        "online": [],
        "retired": [],
        "package": [{"name": name, "version": packages[name]} for name in sorted(packages)],
    }


def to_toml(manifest: dict) -> str:
    # A JSON string or string array of ASCII text is also valid TOML.
    lines = [f"{key} = {json.dumps(value)}" for key, value in manifest.items() if key != "package"]
    for package in manifest["package"]:
        lines += ["", "[[package]]", *(f"{key} = {json.dumps(value)}" for key, value in package.items())]
    return "\n".join(lines) + "\n"


def read_packages(path: Path) -> dict[str, str]:
    packages = {}
    for line in path.read_text().splitlines():
        name, version, architecture = line.split("\t")
        if architecture not in ("any", ARCHITECTURE) or name in packages:
            raise ValueError(f"unexpected package {line!r}")
        packages[name] = version
    return packages


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--packages", type=Path, required=True)
    parser.add_argument("--installable", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--build-id", required=True)
    parser.add_argument("--channel", required=True)
    parser.add_argument("--previous-releases", type=json.loads, default=[])
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args(argv)
    try:
        manifest = to_toml(build_manifest(
            read_packages(arguments.packages), set(arguments.installable.read_text().split()),
            arguments.version, arguments.build_id, arguments.channel, arguments.previous_releases))
    except ValueError as error:
        print(f"repository-manifest: {error}", file=sys.stderr)
        return 1
    if arguments.output:
        arguments.output.write_text(manifest)
    else:
        print(manifest, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
