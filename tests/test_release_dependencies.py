import json
from pathlib import Path

from tools.audit_release_dependencies import audit_lockfile, audit_runtime_contract, run_audit
from tools.release_dependencies import VENDORED_RUNTIME_FILES


def test_release_dependency_audit_passes_for_repository() -> None:
    repository = Path(__file__).resolve().parents[1]
    report, violations = run_audit(repository)

    assert violations == []
    assert report["schemaVersion"] == 1
    assert any(item["name"] == "deepmimo" for item in report["dependencies"])
    assert any(item["name"] == "react" for item in report["dependencies"])


def test_runtime_contract_audit_rejects_stale_python_version_in_notices(tmp_path: Path) -> None:
    repository = Path(__file__).resolve().parents[1]
    stale_notices = (repository / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8").replace(
        "| Sionna RT | 2.2.0 |",
        "| Sionna RT | 2.0.1 |",
    )
    (tmp_path / "THIRD_PARTY_NOTICES.md").write_text(stale_notices, encoding="utf-8")
    for relative_path in VENDORED_RUNTIME_FILES:
        target = tmp_path / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("vendored\n", encoding="utf-8")

    violations = audit_runtime_contract(tmp_path)

    assert violations == [
        "THIRD_PARTY_NOTICES.md is missing or out of sync for Sionna RT 2.2.0 (Apache-2.0)"
    ]


def test_lockfile_audit_rejects_unknown_license(tmp_path: Path) -> None:
    lockfile = tmp_path / "package-lock.json"
    lockfile.write_text(
        json.dumps(
            {
                "packages": {
                    "": {"name": "fixture"},
                    "node_modules/unlicensed": {"version": "1.0.0"},
                }
            }
        ),
        encoding="utf-8",
    )

    _records, violations = audit_lockfile(lockfile)

    assert violations == [
        f"{lockfile}:node_modules/unlicensed: unknown or unapproved license None for unlicensed@1.0.0"
    ]
