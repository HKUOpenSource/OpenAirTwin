from __future__ import annotations

from html import unescape
from pathlib import Path
import re
import subprocess
import unittest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ARCHITECTURE_HTML = PROJECT_ROOT / "docs" / "architecture" / "openairtwin-architecture.html"


def tracked_document_paths() -> tuple[Path, ...]:
    result = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard", "-z"],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
    )
    paths: list[Path] = []
    for raw in result.stdout.split(b"\0"):
        if not raw:
            continue
        relative = raw.decode("utf-8")
        if relative in {"README.md", "CHANGELOG.md"} or (
            relative.startswith("docs/") and relative.endswith((".md", ".html"))
        ):
            path = PROJECT_ROOT / relative
            if path.is_file():
                paths.append(path)
    return tuple(sorted(paths))


def document_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class RadarDocumentationTests(unittest.TestCase):
    def test_release_documents_do_not_restore_stale_radar_claims(self) -> None:
        combined = "\n".join(document_text(path) for path in tracked_document_paths())
        for stale in (
            "33blocks",
            "e913c9bf161243b9b6b1085677908edc",
            "blocked_pending_written_permission",
            "Link and Radar Sensing remain synchronous",
            "shared by all four analysis Features",
            "visual snapshots for all four modes",
            "all four current analysis Features",
        ):
            with self.subTest(stale=stale):
                self.assertNotIn(stale, combined)

    def test_radar_architecture_documents_the_fifth_feature_and_job_flow(self) -> None:
        architecture = unescape(document_text(ARCHITECTURE_HTML))
        for expected in (
            'data-feature-row="radar"',
            'id: "radar-front"',
            'id: "radar-api"',
            'id: "radar-back"',
            'id: "radar-exec"',
            'from: "feature-core", to: "radar-front"',
            'from: "radar-exec", to: "rt-scene"',
            "/api/radar/jobs",
            "shared by all five analysis Features",
            "Playwright E2E behavior, Axe accessibility",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, architecture)

    def test_processing_view_documentation_omits_detection_association_discussion(self) -> None:
        processing_view = re.compile(r"mean[- ]subtracted", re.IGNORECASE)
        prohibited = re.compile(
            r"\b(?:association|associated|unassociated|target\s+id)\b",
            re.IGNORECASE,
        )
        for path in tracked_document_paths():
            for paragraph in re.split(r"\n\s*\n", document_text(path)):
                if processing_view.search(paragraph):
                    with self.subTest(path=path):
                        self.assertIsNone(prohibited.search(paragraph))


if __name__ == "__main__":
    unittest.main()
