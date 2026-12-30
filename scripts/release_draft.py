"""Publish only the checked files from this workflow attempt."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def api(path, *args):
    endpoint = f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}"
    return json.loads(subprocess.check_output(["gh", "api", endpoint, *args]))


def pages(path):
    for page in api(path, "--paginate", "--slurp"):
        yield from page


def verify_files(release_id, files):
    expected = {}
    for path in files:
        with path.open("rb") as data:
            expected[path.name] = "sha256:" + hashlib.file_digest(data, "sha256").hexdigest()
    assets = list(pages(f"releases/{release_id}/assets?per_page=100"))
    if not expected or len(assets) != len(expected) or any(
        asset["state"] != "uploaded" or asset["name"] not in expected or asset.get("digest") != expected[asset["name"]]
        for asset in assets
    ):
        raise ValueError("draft files differ from the local build")


def run(phase):
    tag = os.environ["GITHUB_REF_NAME"]
    commit = os.environ["GITHUB_SHA"]
    version = os.environ["CROWNOS_RELEASE_VERSION"]
    staging = f"draft-{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}"
    if tag != f"v{version}" or api(f"commits/{tag}")["sha"] != commit:
        raise ValueError("the release tag does not point to this build")
    if any(item["tag_name"] == tag for item in pages("releases?per_page=100")):
        raise ValueError(f"{tag} already has a release or draft. Inspect it before retrying.")
    files = sorted(Path("out").iterdir())
    if phase == "upload":
        draft = api("releases", "-X", "POST", "-F", "draft=true", "-f", f"tag_name={staging}",
                    "-f", f"target_commitish={commit}", "-f", f"name=CrownOS {version} for Apple silicon Macs",
                    "-f", "body=Install with the CrownOS Installer app. See release-lock.json for supported models.")
        release_id = int(draft["id"])
        subprocess.run(["gh", "release", "upload", staging, *files], check=True)
        verify_files(release_id, files)
        with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
            print(f"release_id={release_id}", file=output)
    elif phase == "publish":
        release_id = int(os.environ["RELEASE_ID"])
        endpoint = f"releases/{release_id}"
        draft = api(endpoint)
        if not draft["draft"] or draft["tag_name"] != staging or draft["target_commitish"] != commit:
            raise ValueError("this draft does not belong to this workflow attempt")
        verify_files(release_id, files)
        api(endpoint, "-X", "PATCH", "-f", f"tag_name={tag}", "-F", "draft=false", "-f", "make_latest=false")
    else:
        raise ValueError("expected upload or publish")


if __name__ == "__main__":
    run(sys.argv[1])
