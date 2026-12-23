from __future__ import annotations

import json
from pathlib import Path
import re


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ARCH_DOC_ROOT = PROJECT_ROOT / "docs" / "architecture"
CONTRACTS_ROOT = ARCH_DOC_ROOT / "contracts"
JS_ROOT = PROJECT_ROOT / "backend" / "static" / "js"
WORKBENCH_SRC = PROJECT_ROOT / "workbench" / "src"


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _registered_shell_commands() -> list[str]:
    runtime_source = (WORKBENCH_SRC / "app-shell" / "app-shell-runtime.tsx").read_text(encoding="utf-8")
    match = re.search(
        r"const SHELL_AND_CONTROL_COMMANDS = new Set\(\[(.*?)\]\);",
        runtime_source,
        re.DOTALL,
    )
    assert match is not None, "SHELL_AND_CONTROL_COMMANDS missing from app-shell-runtime.tsx"
    return re.findall(r'"([^"]+)"', match.group(1))


def test_registered_shell_commands_follow_naming_and_doc_contract() -> None:
    commands = _registered_shell_commands()
    assert commands
    assert len(set(commands)) == len(commands)
    assert all(re.fullmatch(r"[a-z][A-Za-z0-9]*(?:\.[a-z][A-Za-z0-9]*)+", name) for name in commands)

    ui_doc = (ARCH_DOC_ROOT / "ui-workbench.md").read_text(encoding="utf-8")
    for command in commands:
        assert f"`{command}`" in ui_doc, f"Undocumented CommandBus command: {command}"


def test_ui_workbench_doc_matches_production_shell_anchors_and_features() -> None:
    ui_doc = (ARCH_DOC_ROOT / "ui-workbench.md").read_text(encoding="utf-8")
    all_tsx = "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(WORKBENCH_SRC.rglob("*.tsx"))
    )
    for anchor in (
        "top-workspace-bar",
        "left-inspector",
        "device-bar",
        "right-analysis-drawer",
        "entry-screen",
        "world-map",
        "loading-overlay",
    ):
        assert anchor in ui_doc
        assert f'data-testid="{anchor}"' in all_tsx, f"Missing production anchor: {anchor}"

    for feature in ("Link", "Mobility", "Radio Map", "DeepMIMO", "Radar"):
        assert feature in ui_doc


def test_typed_feature_and_ui_contract_surface_is_present() -> None:
    source = (JS_ROOT / "core" / "ui_contracts.d.ts").read_text(encoding="utf-8")
    for declaration in (
        "FeatureDefinition", "FeatureInstance", "UiRef", "UiViewModel", "UiCommand",
        "FeatureLifecycle", "FeatureFactoryContext", "FeatureRefContext",
        "FeatureUiContract", "PickingTargetDefinition",
    ):
        assert re.search(rf"\b(?:interface|type)\s+{declaration}\b", source)
    for lifecycle in ("attachEvents", "activate", "deactivate", "render", "onSettingsChanged", "dispose"):
        assert lifecycle in source
    for factory in (
        "createState", "createRefs", "queryDom", "createTransport", "createResultView",
        "createController", "createRenderer", "createFeature",
    ):
        assert factory in source


def _matching_js_files(pattern: re.Pattern[str]) -> list[str]:
    matches = []
    for path in sorted(JS_ROOT.rglob("*.js")):
        if path.name == "radar-demo.js":
            continue
        if pattern.search(path.read_text(encoding="utf-8")):
            matches.append(path.relative_to(PROJECT_ROOT).as_posix())
    return matches


def test_imperative_dom_and_inline_styles_are_closed_allowlists() -> None:
    exceptions = load_json(CONTRACTS_ROOT / "imperative-ui-exceptions.json")
    imperative_pattern = re.compile(
        r"\b(?:document\.(?:createElement|getElementById|querySelector|querySelectorAll)"
        r"|\.innerHTML\b|insertAdjacentHTML|replaceChildren\b)"
    )
    inline_style_pattern = re.compile(r"\.style\.(?:setProperty|removeProperty|[A-Za-z]+\s*=)|setAttribute\(\"style\"")
    assert _matching_js_files(imperative_pattern) == exceptions["imperativeDomFiles"]
    assert _matching_js_files(inline_style_pattern) == exceptions["inlineRuntimeStyleFiles"]

    runtime_properties: set[str] = set()
    property_pattern = re.compile(r'style\.setProperty\("(--[a-z0-9-]+)"')
    for path in JS_ROOT.rglob("*.js"):
        if path.name != "radar-demo.js":
            runtime_properties.update(property_pattern.findall(path.read_text(encoding="utf-8")))
    assert sorted(runtime_properties) == exceptions["runtimeCustomProperties"]


def test_adrs_are_consistent_and_architecture_overview_links_contracts() -> None:
    for name in (
        "0001-react-typescript-vite-workbench.md",
        "0003-adopt-astryx-design-system.md",
    ):
        source = (PROJECT_ROOT / "docs" / "adr" / name).read_text(encoding="utf-8")
        assert "- Status: Accepted" in source
        assert "## Decision" in source
        assert "## Consequences" in source

    superseded = (
        PROJECT_ROOT / "docs" / "adr" / "0002-internal-ui-components-without-styled-framework.md"
    ).read_text(encoding="utf-8")
    assert "Superseded by ADR 0003" in superseded

    overview = (ARCH_DOC_ROOT / "overview.md").read_text(encoding="utf-8")
    for target in (
        "ui-workbench.md",
        "contracts/component-manifest.json",
        "contracts/imperative-ui-exceptions.json",
        "rendering-and-rt-cache.md",
        "../reference/explorer-api.md",
    ):
        assert target in overview
