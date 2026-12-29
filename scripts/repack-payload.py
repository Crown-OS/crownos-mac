#!/usr/bin/env python3
"""Write the CrownOS payload: the Aurora payload with a new root.img.

Every member of the Aurora zip except root.img is copied unchanged, in the same
order, with the same compression the Aurora image builder uses (deflate level 3,
ZIP64). The installer data keeps Aurora's partitions, boot objects and board
records; it changes only the names, the profile, the package name and the size
of the root partition.

Outputs in --output: <profile>-<release id>.zip.partNN (1 GiB each),
installer-data-<profile>.json and delivery.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import zipfile
from contextlib import ExitStack
from pathlib import Path

PART_BYTES = 1 << 30
COPY_BYTES = 1 << 20
ROOT_MEMBER = "root.img"


def copy_members(source: Path, root_image: Path, destination: Path) -> None:
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(
        destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3, allowZip64=True
    ) as payload:
        names = original.namelist()
        if ROOT_MEMBER not in names:
            raise ValueError("the Aurora payload has no root.img")
        for info in original.infolist():
            if info.filename == ROOT_MEMBER:
                payload.write(root_image, ROOT_MEMBER)
                continue
            copied = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            copied.external_attr = info.external_attr
            copied.compress_type = zipfile.ZIP_DEFLATED
            with original.open(info) as reader, payload.open(copied, "w", force_zip64=True) as writer:
                shutil.copyfileobj(reader, writer, COPY_BYTES)


def check_destination(payload: Path) -> None:
    prefix = f"{payload.name}.part"
    if any(path.name.startswith(prefix) for path in payload.parent.iterdir()):
        raise FileExistsError(f"Parts for {payload.name} already exist. Use a fresh output directory.")


def split(payload: Path) -> tuple[int, str]:
    check_destination(payload)
    digest = hashlib.sha256()
    size = payload.stat().st_size
    with ExitStack() as incomplete, payload.open("rb") as stream:
        for index, offset in enumerate(range(0, size, PART_BYTES)):
            remaining = min(PART_BYTES, size - offset)
            part = payload.with_name(f"{payload.name}.part{index:02d}")
            with part.open("xb") as output:
                incomplete.callback(part.unlink, missing_ok=True)
                while remaining:
                    block = stream.read(min(COPY_BYTES, remaining))
                    if not block:
                        raise OSError("payload ended before the expected size")
                    output.write(block)
                    digest.update(block)
                    remaining -= len(block)
        if stream.read(1):
            raise OSError("payload grew during the split")
        payload.unlink()
        incomplete.pop_all()
    return size, digest.hexdigest()


def rewrite_metadata(metadata: dict, package: str, profile: str, title: str, root_bytes: int) -> dict:
    systems = metadata["os_list"]
    if len(systems) != 1:
        raise ValueError("expected one operating system in the Aurora installer data")
    system = dict(systems[0])
    partitions = [dict(partition) for partition in system["partitions"]]
    roots = [partition for partition in partitions if partition.get("image") == ROOT_MEMBER]
    if len(roots) != 1:
        raise ValueError("expected one root partition")
    roots[0]["size"] = f"{root_bytes}B"
    system.update({
        "name": title,
        "default_os_name": title,
        "package": package,
        "installation_profile": profile,
        "partitions": partitions,
    })
    return {**metadata, "os_list": [system]}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aurora-zip", type=Path, required=True)
    parser.add_argument("--aurora-metadata", type=Path, required=True)
    parser.add_argument("--root-image", type=Path, required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args(argv)

    arguments.output.mkdir(parents=True, exist_ok=True)
    package = f"{arguments.profile}-{arguments.release_id}.zip"
    payload = arguments.output / package
    check_destination(payload)
    copy_members(arguments.aurora_zip, arguments.root_image, payload)
    size, digest = split(payload)

    metadata = rewrite_metadata(json.loads(arguments.aurora_metadata.read_text()), package,
                                arguments.profile, arguments.title, arguments.root_image.stat().st_size)
    metadata_path = arguments.output / f"installer-data-{arguments.profile}.json"
    metadata_bytes = (json.dumps(metadata, indent=2) + "\n").encode()
    metadata_path.write_bytes(metadata_bytes)

    delivery = {
        "schema": 1,
        "installation_profile": arguments.profile,
        "release_id": arguments.release_id,
        "artifacts": {
            package: {"bytes": size, "sha256": digest},
            metadata_path.name: {"bytes": len(metadata_bytes), "sha256": hashlib.sha256(metadata_bytes).hexdigest()},
        },
    }
    (arguments.output / "delivery.json").write_text(json.dumps(delivery, indent=2) + "\n")
    print(json.dumps(delivery, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
