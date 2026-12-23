"""Select PR checks and choose a single tutorial build for master pushes."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess


def select_checks(paths: list[str], *, full: bool = False) -> dict[str, bool]:
    full = full or any(
        path.startswith((".github/workflows/", ".github/actions/"))
        or path in {"tools/ci_scope.py", "tests/test_ci_scope.py"}
        for path in paths
    )
    checks = dict.fromkeys(("full", "tutorial", "runtime", "audit", "release"), full)
    for path in paths:
        if path == "requirements-audit.txt":
            checks["audit"] = True
            continue
        if path.startswith(("website/", "docs/", "tests/browser/tutorial-site", "tests/browser/package")) or path == "README.md":
            checks["tutorial"] = True
        if (
            path.startswith(("requirements", "scene/"))
            or (path.startswith("backend/") and not path.startswith("backend/static/"))
            or path in {
                "install.py",
                "tests/test_real_runtime.py",
                "tests/test_gba_geometry.py",
                "tests/test_gba_integration.py",
            }
        ):
            checks["runtime"] = True
        if (
            Path(path).name in {"package.json", "package-lock.json", "LICENSE", "THIRD_PARTY_NOTICES.md"}
            or path.startswith(("requirements", "backend/static/lib/", "tools/release_dependencies", "tools/audit_release_dependencies"))
            or path in {"docs/guides/data-licenses.md", "tests/test_release_dependencies.py"}
        ):
            checks["audit"] = True
        if (
            path.startswith(("requirements", "workbench/scripts/", "tools/build_release", "tools/smoke_release", "tools/check_release", "tools/run_production_server", "tests/test_release", "tests/test_installer", "tests/test_workbench_build"))
            or path in {"install.py", "workbench/vite.config.ts", "workbench/package.json", "workbench/package-lock.json", "backend/server.py", "backend/static/index.html"}
        ):
            checks["release"] = True
    return checks


def changed_paths(revision: str) -> list[str]:
    # No rename detection: moves must check both the old and new paths.
    diff = subprocess.check_output(["git", "diff", "--name-only", "--no-renames", "-z", revision])
    return [path.decode("utf-8") for path in diff.split(b"\0") if path]


def workflow_checks(env: dict[str, str]) -> dict[str, bool]:
    event = env["GITHUB_EVENT_NAME"]
    paths = []
    pages = False
    if event == "pull_request":
        paths = changed_paths(f"{env['PR_BASE_SHA']}...{env['PR_HEAD_SHA']}")
    elif event == "push" and env["GITHUB_REF"] == "refs/heads/master":
        # Compare the entire push, including deletions and multi-commit merges.
        # A new branch or force-push can have no reachable previous commit.
        before = env["PUSH_BEFORE_SHA"]
        if before == "0" * 40:
            pages = True
        elif subprocess.run(["git", "cat-file", "-e", before], capture_output=True).returncode:
            print("::warning::Previous push is unavailable. Run Deploy tutorial site manually if needed.")
        else:
            paths = changed_paths(f"{before}..{env['GITHUB_SHA']}")
            pages = any(
                path.startswith(("website/", "docs/", ".github/actions/test-tutorial/"))
                or path == ".github/workflows/deploy-pages.yml"
                for path in paths
            )

    return {**select_checks(paths, full=event != "pull_request"), "pages": pages}


def main() -> None:
    checks = workflow_checks(dict(os.environ))
    output = "".join(f"{key}={str(value).lower()}\n" for key, value in checks.items())
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
        stream.write(output)
    print(output, end="")


if __name__ == "__main__":
    main()
