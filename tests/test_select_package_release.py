import json
import subprocess
import unittest
from pathlib import Path

SELECTOR = Path(__file__).resolve().parents[1] / "scripts/select-package-release.jq"


def release(tag, published, *, draft=False):
    return {
        "tagName": tag,
        "createdAt": "2026-12-11T11:53:24Z",
        "publishedAt": published,
        "isDraft": draft,
    }


# These three releases point at the same commit and have identical createdAt.
TIED_RELEASES = [
    release("packages-49009203189", "2026-12-12T19:24:58Z"),
    release("packages-48860620211", "2026-12-11T20:27:54Z"),
    release("packages-48767087642", "2026-12-11T13:00:46Z"),
]


def select(releases):
    result = subprocess.run(
        ["jq", "-r", "-f", str(SELECTOR)],
        input=json.dumps(releases),
        text=True,
        capture_output=True,
        check=True,
    )
    return result.stdout.strip()


class SelectPackageReleaseTests(unittest.TestCase):
    def test_newest_publication_wins_when_creation_times_tie(self):
        self.assertEqual(select(TIED_RELEASES), "packages-49009203189")
        self.assertEqual(select(TIED_RELEASES[::-1]), "packages-49009203189")

    def test_ignores_drafts_unpublished_releases_images_and_rolling_alias(self):
        unrelated = [
            release("packages-999", "2026-12-13T09:00:00Z", draft=True),
            release("packages-998", None),
            release("image-999", "2026-12-13T09:00:00Z"),
            release("packages", "2026-12-13T09:00:00Z"),
        ]
        self.assertEqual(select(unrelated + TIED_RELEASES), "packages-49009203189")
        self.assertEqual(select(unrelated), "")

    def test_breaks_equal_publication_times_by_tag(self):
        same_time = "2026-12-13T09:00:00Z"
        tied = [release("packages-102", same_time), release("packages-101", same_time)]
        self.assertEqual(select(tied), "packages-102")
        self.assertEqual(select(tied[::-1]), "packages-102")

    def test_empty_list_produces_no_tag(self):
        self.assertEqual(select([]), "")
