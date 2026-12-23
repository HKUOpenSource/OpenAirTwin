import subprocess

import pytest

from tools.ci_scope import select_checks, workflow_checks


@pytest.mark.parametrize("path, enabled", [
    ("backend/static/js/entry_map.js", set()),
    ("website/src/main.js", {"tutorial"}),
    ("docs/architecture/overview.md", {"tutorial"}),
    ("docs/guides/data-licenses.md", {"tutorial", "audit"}),
    ("backend/solver.py", {"runtime"}),
    ("tests/test_real_runtime.py", {"runtime"}),
    ("tests/test_gba_geometry.py", {"runtime"}),
    ("tests/test_gba_integration.py", {"runtime"}),
    ("tests/test_gba_parquet.py", set()),
    ("requirements.txt", {"runtime", "audit", "release"}),
    ("requirements-audit.txt", {"audit"}),
    ("workbench/package-lock.json", {"audit", "release"}),
    ("website/package-lock.json", {"tutorial", "audit"}),
    ("tests/browser/package-lock.json", {"tutorial", "audit"}),
    ("backend/static/lib/three.module.js", {"audit"}),
    ("install.py", {"runtime", "release"}),
    ("tools/build_release.py", {"release"}),
])
def test_optional_checks_follow_changed_dependencies(path, enabled):
    assert {key for key, value in select_checks([path]).items() if value} == enabled


@pytest.mark.parametrize("paths, full", [
    ([], True),
    ([".github/workflows/ci.yml"], False),
    ([".github/actions/setup-python/action.yml"], False),
    (["tools/ci_scope.py"], False),
    (["tests/test_ci_scope.py"], False),
])
def test_full_runs_and_ci_changes_exercise_every_job(paths, full):
    assert all(select_checks(paths, full=full).values())


def test_changes_across_scopes_are_combined():
    checks = select_checks(["website/deleted.js", "backend/new.py"])
    assert checks["tutorial"] and checks["runtime"]
    assert not checks["release"]


@pytest.mark.parametrize("event,ref", [
    ("pull_request", "refs/pull/58/merge"),
    ("schedule", "refs/heads/master"),
    ("workflow_dispatch", "refs/heads/master"),
    ("push", "refs/heads/feature"),
])
def test_non_master_pushes_and_validation_runs_never_publish(event, ref, monkeypatch):
    def diff(revision):
        assert revision == "base...head"
        return ["docs/example.md"]

    monkeypatch.setattr("tools.ci_scope.changed_paths", diff)
    checks = workflow_checks({
        "GITHUB_EVENT_NAME": event, "GITHUB_REF": ref,
        "PR_BASE_SHA": "base", "PR_HEAD_SHA": "head",
    })
    assert checks["tutorial"] and not checks["pages"]


def test_pages_uses_the_entire_master_push_and_includes_deletions(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()

    def commit():
        git("add", "-A")
        git("-c", "user.name=CI", "-c", "user.email=ci@example.org", "commit", "-qm", "fixture")
        return git("rev-parse", "HEAD")

    def push(before, head):
        checks = workflow_checks({
            "GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/heads/master",
            "PUSH_BEFORE_SHA": before, "GITHUB_SHA": head,
        })
        assert checks["full"] and checks["tutorial"]
        return checks["pages"]

    git("init", "-q")
    page = tmp_path / "docs" / "old.md"
    page.parent.mkdir()
    page.write_text("Old page")
    base = commit()
    page.unlink()
    deletion = commit()
    (tmp_path / "backend.py").write_text("pass")
    head = commit()
    assert push("0" * 40, base)
    assert push(base, head)
    assert not push(deletion, head)
    assert not push("f" * 40, head)
