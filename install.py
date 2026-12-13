#!/usr/bin/env python3
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import venv
from zipfile import ZipFile


PROJECT_ROOT = Path(__file__).resolve().parent
VENV_DIR = PROJECT_ROOT / ".venv"
ENV_FILE = PROJECT_ROOT / ".oat-env"
POWERSHELL_ENV_FILE = PROJECT_ROOT / ".oat-env.ps1"
REQUIREMENTS_FILE = PROJECT_ROOT / "requirements.txt"
MIN_PYTHON = (3, 11)
SAMPLE_SCENE_TILES = ("11_SW_7A", "11_SW_7B", "11_SW_7C", "11_SW_7D")
SAMPLE_SCENE_URL = (
    "https://github.com/HKUOpenSource/OpenAirTwin/releases/download/"
    "sample-scene/OAT-Sample-Scene.zip"
)
SAMPLE_SCENE_SHA256 = "0713d27469de105a82d216bdd27b2cb4574ff6ecfab50b10058487e666ee2ab1"


@dataclass(frozen=True)
class GpuInfo:
    index: str
    name: str
    uuid: str | None = None


@dataclass(frozen=True)
class DoctorResult:
    status: str
    name: str
    detail: str
    suggestion: str = ""


def platform_key(system_name: str | None = None) -> str:
    name = (system_name or platform.system()).lower()
    if name.startswith("darwin"):
        return "macos"
    if name.startswith("win"):
        return "windows"
    if name.startswith("linux"):
        return "linux"
    return name or "unknown"


def python_version_ok(version_info: tuple[int, int, int] | tuple[int, int]) -> bool:
    return tuple(version_info[:2]) >= MIN_PYTHON


def python_version_message(version_info: tuple[int, ...] | None = None) -> str:
    version = version_info or sys.version_info
    current = ".".join(str(part) for part in version[:3])
    required = ".".join(str(part) for part in MIN_PYTHON)
    return f"Python {required}+ is required; current interpreter is Python {current}."


def venv_python_path(venv_dir: Path = VENV_DIR, system_name: str | None = None) -> Path:
    if platform_key(system_name) == "windows":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def parse_nvidia_smi_gpus(output: str) -> list[GpuInfo]:
    gpus: list[GpuInfo] = []
    pattern = re.compile(r"^\s*GPU\s+(\d+):\s*(.*?)\s*(?:\(UUID:\s*([^)]+)\))?\s*$")
    for line in output.splitlines():
        match = pattern.match(line)
        if not match:
            continue
        index, name, uuid = match.groups()
        gpus.append(GpuInfo(index=index, name=name.strip(), uuid=uuid.strip() if uuid else None))
    return gpus


def find_nvidia_smi() -> str | None:
    return shutil.which("nvidia-smi")


def detect_nvidia_gpus() -> tuple[list[GpuInfo], str]:
    executable = find_nvidia_smi()
    if not executable:
        return [], "nvidia-smi was not found"
    try:
        completed = subprocess.run(
            [executable, "-L"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except Exception as exc:
        return [], f"nvidia-smi failed: {exc}"
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "nvidia-smi returned a non-zero exit code").strip()
        return [], detail
    return parse_nvidia_smi_gpus(completed.stdout), completed.stdout.strip()


def resolve_gpu_selection(selection: str, gpus: list[GpuInfo]) -> str:
    text = str(selection).strip()
    if not text:
        raise ValueError("GPU selection cannot be empty")
    for gpu in gpus:
        if text == gpu.index:
            return gpu.index
    uuid_matches = [
        gpu.uuid
        for gpu in gpus
        if gpu.uuid and (text == gpu.uuid or gpu.uuid.startswith(text))
    ]
    if len(uuid_matches) == 1:
        return uuid_matches[0]
    if len(uuid_matches) > 1:
        matches = ", ".join(uuid_matches)
        raise ValueError(f"GPU UUID prefix '{selection}' is ambiguous: {matches}")
    if not gpus:
        return text
    valid = ", ".join(
        gpu.index if not gpu.uuid else f"{gpu.index} ({gpu.uuid})"
        for gpu in gpus
    )
    raise ValueError(f"Unknown GPU '{selection}'. Available GPUs: {valid}")


def choose_gpu_value(
    gpus: list[GpuInfo],
    *,
    requested_gpu: str | None,
    force_cpu: bool,
    assume_yes: bool,
) -> tuple[str | None, str]:
    if force_cpu:
        return "", "CPU mode requested; CUDA_VISIBLE_DEVICES will be empty."
    if requested_gpu is not None:
        return resolve_gpu_selection(requested_gpu, gpus), f"Using requested GPU {requested_gpu}."
    if not gpus:
        return None, "No NVIDIA GPU detected; CPU/LLVM fallback will be used when available."
    if len(gpus) == 1:
        return gpus[0].index, f"One NVIDIA GPU detected; using GPU {gpus[0].index}."
    if assume_yes or not sys.stdin.isatty():
        return None, "Multiple NVIDIA GPUs detected; leaving CUDA_VISIBLE_DEVICES unset. Re-run with --gpu to pin one."

    print("Multiple NVIDIA GPUs were detected:")
    for gpu in gpus:
        uuid_text = f" [{gpu.uuid}]" if gpu.uuid else ""
        print(f"  {gpu.index}: {gpu.name}{uuid_text}")
    answer = input("Select GPU index/UUID, or press Enter to leave unset: ").strip()
    if not answer:
        return None, "GPU selection skipped; CUDA_VISIBLE_DEVICES will be left unset."
    return resolve_gpu_selection(answer, gpus), f"Using selected GPU {answer}."


def shell_quote(value: str) -> str:
    if value == "":
        return "''"
    if re.match(r"^[A-Za-z0-9_./:@%+=,-]+$", value):
        return value
    return "'" + value.replace("'", "'\"'\"'") + "'"


def build_env_values(
    *,
    python_executable: Path,
    gpu_value: str | None,
    system_name: str | None = None,
) -> dict[str, str]:
    values = {
        "OAT_HOST": "127.0.0.1",
        "OAT_PORT": "8090",
        "OAT_DEEPMIMO_ENV_PYTHON": str(python_executable),
    }
    if gpu_value is not None:
        values["CUDA_VISIBLE_DEVICES"] = gpu_value
    if platform_key(system_name) == "windows":
        paths = windows_cache_paths(os.environ)
        values["CUDA_CACHE_PATH"] = str(paths["cuda_cache"])
    return values


def format_env_file(values: dict[str, str]) -> str:
    lines = [
        "# OpenAirTwin local runtime environment.",
        "# Generated by install.py. This file is intentionally not committed.",
    ]
    for key in sorted(values):
        lines.append(f"{key}={shell_quote(values[key])}")
    return "\n".join(lines) + "\n"


def powershell_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def format_powershell_env_file(values: dict[str, str]) -> str:
    lines = [
        "# OpenAirTwin local runtime environment for PowerShell.",
        "# Generated by install.py. This file is intentionally not committed.",
    ]
    for key in sorted(values):
        lines.append(f"$env:{key} = {powershell_quote(values[key])}")
    return "\n".join(lines) + "\n"


def write_env_file(values: dict[str, str], path: Path = ENV_FILE, *, dry_run: bool = False) -> None:
    if dry_run:
        print(f"[dry-run] Would write {path}")
        return
    path.write_text(format_env_file(values), encoding="utf-8")
    print(f"Wrote local environment config: {path}")


def write_powershell_env_file(
    values: dict[str, str],
    path: Path = POWERSHELL_ENV_FILE,
    *,
    dry_run: bool = False,
) -> None:
    if dry_run:
        print(f"[dry-run] Would write {path}")
        return
    path.write_text(format_powershell_env_file(values), encoding="utf-8")
    print(f"Wrote PowerShell environment config: {path}")


def sample_scene_present(scene_root: Path | None = None) -> bool:
    root = scene_root or PROJECT_ROOT / "scene"
    if not (root / "common" / "scene_common.xml").is_file():
        return False
    for tile in SAMPLE_SCENE_TILES:
        if not (root / "tiles" / f"{tile}.xml").is_file():
            return False
        mesh_dir = root / "meshes" / tile
        if not mesh_dir.is_dir() or not any(mesh_dir.rglob("*.ply")):
            return False
    return True


def choose_sample_scene_download(
    *,
    with_sample_scene: bool,
    no_sample_scene: bool,
    assume_yes: bool,
    interactive: bool | None = None,
) -> tuple[bool, str]:
    if with_sample_scene:
        return True, "Sample scene download requested."
    if no_sample_scene:
        return False, "Sample scene download skipped by request."
    if assume_yes:
        return False, "Sample scene download skipped in --yes mode. Re-run with --with-sample-scene to download it."

    is_interactive = sys.stdin.isatty() if interactive is None else interactive
    if not is_interactive:
        return False, "Sample scene download skipped in non-interactive mode. Re-run with --with-sample-scene to download it."

    answer = input("Download the 11_SW_7A-D sample scene now? This is about 161 MB. [y/N]: ").strip().lower()
    if answer in {"y", "yes"}:
        return True, "Sample scene download selected."
    return False, "Sample scene download skipped."


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_file(url: str, destination: Path) -> None:
    with urllib.request.urlopen(url, timeout=60) as response, open(destination, "wb") as output:
        shutil.copyfileobj(response, output)


def extract_sample_scene_zip(
    archive_path: Path,
    *,
    project_root: Path = PROJECT_ROOT,
    skip_existing: bool = True,
) -> tuple[int, int]:
    root = project_root.resolve()
    scene_root = (root / "scene").resolve()
    extracted = 0
    skipped = 0

    with ZipFile(archive_path) as archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            member_name = member.filename.replace("\\", "/")
            if member_name == "THIRD_PARTY_DATA.md":
                continue
            if not member_name.startswith("scene/"):
                raise ValueError(f"Unexpected sample scene archive entry: {member.filename}")

            target = (root / member_name).resolve()
            try:
                target.relative_to(scene_root)
            except ValueError:
                raise ValueError(f"Unsafe sample scene archive entry: {member.filename}") from None

            if skip_existing and target.exists():
                skipped += 1
                continue

            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, open(target, "wb") as output:
                shutil.copyfileobj(source, output)
            extracted += 1

    return extracted, skipped


def install_sample_scene(
    *,
    url: str = SAMPLE_SCENE_URL,
    expected_sha256: str = SAMPLE_SCENE_SHA256,
    project_root: Path = PROJECT_ROOT,
    dry_run: bool = False,
) -> None:
    if sample_scene_present(project_root / "scene"):
        print("Sample scene 11_SW_7A-D is already present; skipping download.")
        return
    if dry_run:
        print(f"[dry-run] Would download sample scene from {url}")
        print(f"[dry-run] Would verify SHA256 {expected_sha256}")
        print(f"[dry-run] Would extract scene/ into {project_root / 'scene'}")
        return

    with tempfile.TemporaryDirectory(prefix="openairtwin-sample-scene-") as tmp:
        archive_path = Path(tmp) / "sample-scene.zip"
        print(f"Downloading sample scene from {url}")
        download_file(url, archive_path)
        actual_sha256 = sha256_file(archive_path)
        if actual_sha256.lower() != expected_sha256.lower():
            raise RuntimeError(
                "Sample scene SHA256 mismatch: "
                f"expected {expected_sha256}, got {actual_sha256}"
            )
        extracted, skipped = extract_sample_scene_zip(archive_path, project_root=project_root)
        print(f"Sample scene installed: {extracted} files extracted, {skipped} existing files skipped.")


def windows_cache_paths(env: dict[str, str] | os._Environ[str]) -> dict[str, Path]:
    temp_root = Path(env.get("TEMP") or env.get("TMP") or tempfile.gettempdir())
    appdata_root = Path(env.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    drjit_cache = temp_root / "drjit"
    return {
        "drjit_cache": drjit_cache,
        "cuda_cache": appdata_root / "NVIDIA" / "ComputeCache",
        "optix_cache": drjit_cache,
    }


def directory_writable(path: Path, *, create: bool = False) -> tuple[bool, str]:
    try:
        if create:
            path.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            return False, "missing"
        if not path.is_dir():
            return False, "not a directory"
        with tempfile.NamedTemporaryFile(prefix=".oat-write-test-", dir=str(path), delete=True):
            pass
        return True, "writable"
    except Exception as exc:
        return False, str(exc)


def llvm_install_hint(system_name: str | None = None) -> str:
    key = platform_key(system_name)
    if key == "macos":
        return "Install LLVM with: brew install llvm"
    if key == "linux":
        return "Install LLVM with: sudo apt install llvm"
    if key == "windows":
        return "Install the official LLVM Windows installer, then reopen PowerShell."
    return "Install LLVM for your operating system and make sure it is visible to Python."


def parse_semver(raw: str) -> tuple[int, int, int] | None:
    match = re.match(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$", raw.strip())
    if not match:
        return None
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def node_version_ok(version: tuple[int, int, int]) -> bool:
    major = version[0]
    if major == 20:
        return version >= (20, 19, 0)
    if major == 22:
        return version >= (22, 13, 0)
    return major >= 24


def npm_version_ok(version: tuple[int, int, int]) -> bool:
    return version >= (10, 0, 0)


def node_install_hint(system_name: str | None = None) -> str:
    key = platform_key(system_name)
    if key == "macos":
        return "Install Node.js 22 LTS with: brew install node@22"
    if key == "linux":
        return (
            "Install Node.js 22 LTS (avoid older distro packages such as Ubuntu's Node 18) "
            "via nvm (https://github.com/nvm-sh/nvm) or NodeSource, then ensure 'node' and 'npm' are on PATH."
        )
    if key == "windows":
        return (
            "Install Node.js 22 LTS with: winget install OpenJS.NodeJS.LTS "
            "(or from https://nodejs.org/), then reopen PowerShell."
        )
    return "Install Node.js 20.19+ or 22.13+ with npm 10+ and ensure 'node' and 'npm' are on PATH."


def _read_tool_version(executable: str) -> str | None:
    try:
        completed = subprocess.run(
            [executable, "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except Exception:
        return None
    if completed.returncode != 0:
        return None
    return (completed.stdout or completed.stderr or "").strip()


def detect_node_toolchain() -> tuple[bool, str, str | None]:
    node_bin = shutil.which("node")
    if not node_bin:
        return False, "Node.js ('node') was not found on PATH", None
    npm_bin = shutil.which("npm")
    if not npm_bin:
        return False, "npm ('npm') was not found on PATH", None

    node_raw = _read_tool_version(node_bin)
    node_ver = parse_semver(node_raw) if node_raw else None
    if node_ver is None:
        return False, f"Unable to determine Node.js version from '{node_bin}'", None
    if not node_version_ok(node_ver):
        return (
            False,
            f"Node.js {node_raw} does not satisfy required engines (^20.19.0 || ^22.13.0 || >=24)",
            None,
        )

    npm_raw = _read_tool_version(npm_bin)
    npm_ver = parse_semver(npm_raw) if npm_raw else None
    if npm_ver is None:
        return False, f"Unable to determine npm version from '{npm_bin}'", None
    if not npm_version_ok(npm_ver):
        return False, f"npm {npm_raw} does not satisfy required engine (>=10)", None

    return True, f"node {node_raw}, npm {npm_raw}", npm_bin


def workbench_build_status(project_root: Path = PROJECT_ROOT) -> tuple[bool, str]:
    workbench_root = project_root / "backend" / "static" / "workbench"
    try:
        from backend.workbench import WorkbenchBuildError, load_workbench_build
    except ImportError:
        project_str = str(PROJECT_ROOT)
        if project_str not in sys.path:
            sys.path.insert(0, project_str)
        try:
            from backend.workbench import WorkbenchBuildError, load_workbench_build
        except ImportError:
            index_path = workbench_root / "index.html"
            if not index_path.is_file():
                return False, f"missing workbench entry: {index_path}"
            return True, str(workbench_root)

    try:
        build = load_workbench_build(workbench_root)
    except WorkbenchBuildError as exc:
        return False, str(exc)
    return True, f"build_id={build.build_id} ({build.root})"


def ensure_workbench_build(
    *,
    project_root: Path = PROJECT_ROOT,
    rebuild: bool = False,
    skip: bool = False,
    dry_run: bool = False,
    system_name: str | None = None,
) -> tuple[bool, str]:
    if skip:
        return True, "Workbench build skipped by request (--skip-workbench)."

    valid, detail = workbench_build_status(project_root)
    if not rebuild and valid:
        return True, f"Verified Workbench build is already present ({detail}); skipping local build."

    workbench_dir = project_root / "workbench"
    if not (workbench_dir / "package.json").is_file():
        if dry_run:
            return True, "[dry-run] Workbench source directory not found; skipping local Workbench build."
        return False, f"Workbench build is missing ({detail}) and {workbench_dir / 'package.json'} was not found."

    if dry_run:
        npm_cmd = shutil.which("npm") or "npm"
        run_command([npm_cmd, "--prefix", str(workbench_dir), "ci"], dry_run=True)
        run_command([npm_cmd, "--prefix", str(workbench_dir), "run", "build"], dry_run=True)
        return True, "Dry run: would build Workbench locally."

    node_ok, toolchain_detail, npm_executable = detect_node_toolchain()
    if not node_ok or not npm_executable:
        return False, f"Cannot build Workbench locally: {toolchain_detail}. {node_install_hint(system_name)}"

    print("Building production Workbench locally...")
    try:
        run_command([npm_executable, "--prefix", str(workbench_dir), "ci"])
        run_command([npm_executable, "--prefix", str(workbench_dir), "run", "build"])
    except subprocess.CalledProcessError as exc:
        return False, f"Local Workbench build failed with exit code {exc.returncode}."

    after_ok, after_detail = workbench_build_status(project_root)
    if not after_ok:
        return False, f"Workbench build verification failed: {after_detail}"
    return True, f"Built and verified local Workbench ({after_detail})."


def windows_cache_hint() -> str:
    return (
        "Close Python processes, clear stale files in %TEMP%\\drjit and "
        "%APPDATA%\\NVIDIA\\ComputeCache if needed, then rerun install.py --doctor."
    )


def run_probe(python_executable: Path, code: str, *, timeout: float = 30.0) -> tuple[bool, str]:
    try:
        completed = subprocess.run(
            [str(python_executable), "-c", code],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except Exception as exc:
        return False, str(exc)
    output = (completed.stdout or completed.stderr or "").strip()
    if completed.returncode != 0:
        return False, output or f"exit code {completed.returncode}"
    return True, output or "ok"


def python_executable_for_doctor() -> Path:
    candidate = venv_python_path()
    if candidate.exists():
        return candidate
    return Path(sys.executable)


def collect_doctor_results(
    *,
    python_executable: Path | None = None,
    create_windows_cache_dirs: bool = False,
    system_name: str | None = None,
    project_root: Path = PROJECT_ROOT,
) -> list[DoctorResult]:
    results: list[DoctorResult] = []
    py = python_executable or python_executable_for_doctor()
    system = platform_key(system_name)

    if python_version_ok(sys.version_info):
        results.append(DoctorResult("PASS", "bootstrap python", sys.version.split()[0]))
    else:
        results.append(DoctorResult("FAIL", "bootstrap python", python_version_message(), "Run install.py with Python 3.11+."))

    if py.exists():
        results.append(DoctorResult("PASS", "runtime python", str(py)))
    else:
        results.append(DoctorResult("FAIL", "runtime python", f"{py} does not exist", "Run python install.py first."))
        return results

    ok, detail = run_probe(py, "import sys; print(sys.version.split()[0])", timeout=10)
    if ok and python_version_ok(tuple(int(part) for part in detail.split(".")[:3])):
        results.append(DoctorResult("PASS", "runtime python version", detail))
    elif ok:
        results.append(DoctorResult("FAIL", "runtime python version", python_version_message(tuple(int(part) for part in detail.split(".")[:3]))))
    else:
        results.append(DoctorResult("FAIL", "runtime python version", detail))

    ok, detail = run_probe(py, "import pip; print(pip.__version__)", timeout=10)
    results.append(DoctorResult("PASS" if ok else "FAIL", "pip", detail, "" if ok else "Run python -m ensurepip --upgrade."))

    import_checks = [
        ("numpy", "import numpy as m; print(m.__version__)"),
        ("pyarrow", "import pyarrow as m, pyarrow.parquet; print(m.__version__)"),
        ("shapely", "import shapely as m; print(m.__version__)"),
        ("trimesh", "import trimesh as m; print(m.__version__)"),
        ("drjit", "import drjit as m; print(getattr(m, '__version__', 'unknown'))"),
        ("mitsuba", "import mitsuba as m; print(getattr(m, '__version__', 'unknown'))"),
        ("sionna.rt", "from sionna.rt import load_scene; print('ok')"),
        ("deepmimo", "import deepmimo as m; print(getattr(m, '__version__', 'unknown'))"),
    ]
    for name, code in import_checks:
        ok, detail = run_probe(py, code, timeout=30)
        results.append(
            DoctorResult(
                "PASS" if ok else "FAIL",
                f"import {name}",
                detail,
                "" if ok else "Run python install.py to install requirements.txt into .venv.",
            )
        )

    variants_code = (
        "import mitsuba as mi; "
        "variants = mi.variants() if hasattr(mi, 'variants') else []; "
        "print(','.join(variants))"
    )
    ok, detail = run_probe(py, variants_code, timeout=30)
    if ok:
        missing = [variant for variant in ("llvm_ad_rgb", "cuda_ad_rgb") if variant not in detail.split(",")]
        status = "PASS" if not missing else "WARN"
        suggestion = "" if not missing else "Mitsuba wheel should normally expose llvm_ad_rgb and cuda_ad_rgb variants."
        results.append(DoctorResult(status, "Mitsuba variants", detail or "no variants reported", suggestion))
    else:
        results.append(DoctorResult("FAIL", "Mitsuba variants", detail))

    gpus, gpu_detail = detect_nvidia_gpus()
    if gpus:
        detail = "; ".join(f"{gpu.index}: {gpu.name}" for gpu in gpus)
        results.append(DoctorResult("PASS", "NVIDIA GPU detection", detail))
    else:
        results.append(DoctorResult("WARN", "NVIDIA GPU detection", gpu_detail, "CPU fallback requires the Dr.Jit LLVM backend."))

    llvm_code = (
        "import drjit as dr\n"
        "from drjit.llvm import Float\n"
        "x = dr.arange(Float, 4)\n"
        "dr.eval(x)\n"
        "print('ok')\n"
    )
    ok, detail = run_probe(py, llvm_code, timeout=30)
    if ok:
        results.append(DoctorResult("PASS", "Dr.Jit LLVM backend", detail))
    else:
        status = "WARN" if gpus else "FAIL"
        results.append(DoctorResult(status, "Dr.Jit LLVM backend", detail, llvm_install_hint(system)))

    if gpus:
        cuda_code = (
            "import drjit as dr\n"
            "from drjit.cuda import Float\n"
            "x = dr.arange(Float, 4)\n"
            "dr.eval(x)\n"
            "print('ok')\n"
        )
        ok, detail = run_probe(py, cuda_code, timeout=45)
        results.append(
            DoctorResult(
                "PASS" if ok else "WARN",
                "Dr.Jit CUDA backend",
                detail,
                "" if ok else "Check NVIDIA driver/CUDA compatibility and CUDA_VISIBLE_DEVICES.",
            )
        )

    if system == "windows":
        for label, path in windows_cache_paths(os.environ).items():
            ok, detail = directory_writable(path, create=create_windows_cache_dirs)
            results.append(
                DoctorResult(
                    "PASS" if ok else "WARN",
                    f"Windows {label}",
                    f"{path}: {detail}",
                    "" if ok else windows_cache_hint(),
                )
            )

    wb_ok, wb_detail = workbench_build_status(project_root)
    results.append(
        DoctorResult(
            "PASS" if wb_ok else "FAIL",
            "Workbench production build",
            wb_detail,
            ""
            if wb_ok
            else "Run 'python3 install.py --rebuild-workbench' or 'npm --prefix workbench ci && npm --prefix workbench run build' (requires Node.js 20.19+ / 22.13+).",
        )
    )

    return results


def print_doctor_report(results: list[DoctorResult]) -> None:
    widths = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for result in results:
        widths[result.status] = widths.get(result.status, 0) + 1
        print(f"[{result.status}] {result.name}: {result.detail}")
        if result.suggestion:
            print(f"       {result.suggestion}")
    print(
        f"Summary: {widths.get('PASS', 0)} PASS, "
        f"{widths.get('WARN', 0)} WARN, {widths.get('FAIL', 0)} FAIL"
    )


def has_failures(results: list[DoctorResult]) -> bool:
    return any(result.status == "FAIL" for result in results)


def run_command(command: list[str], *, dry_run: bool = False) -> None:
    display = " ".join(shell_quote(part) for part in command)
    if dry_run:
        print(f"[dry-run] {display}")
        return
    print(display)
    subprocess.run(command, check=True)


def recreate_venv_if_requested(venv_dir: Path, *, recreate: bool, dry_run: bool = False) -> None:
    if not recreate or not venv_dir.exists():
        return
    if dry_run:
        print(f"[dry-run] Would remove {venv_dir}")
        return
    shutil.rmtree(venv_dir)


def ensure_venv(venv_dir: Path = VENV_DIR, *, recreate: bool = False, dry_run: bool = False) -> Path:
    recreate_venv_if_requested(venv_dir, recreate=recreate, dry_run=dry_run)
    python_path = venv_python_path(venv_dir)
    if python_path.exists():
        print(f"Using existing virtual environment: {venv_dir}")
        return python_path
    if dry_run:
        print(f"[dry-run] Would create virtual environment: {venv_dir}")
        return python_path
    print(f"Creating virtual environment: {venv_dir}")
    venv.EnvBuilder(with_pip=True).create(str(venv_dir))
    return python_path


def launch_command(system_name: str | None = None) -> str:
    py = venv_python_path()
    if platform_key(system_name) == "windows":
        return ". .\\.oat-env.ps1; .\\.venv\\Scripts\\python.exe -m backend.server"
    return "set -a; . ./.oat-env; set +a; ./.venv/bin/python -m backend.server"


def run_install(args: argparse.Namespace) -> int:
    if not args.dry_run and not python_version_ok(sys.version_info):
        print(python_version_message(), file=sys.stderr)
        return 2
    if args.dry_run and not python_version_ok(sys.version_info):
        print(f"[dry-run] {python_version_message()}")

    if not REQUIREMENTS_FILE.exists() and not args.dry_run:
        print(f"Missing requirements file: {REQUIREMENTS_FILE}", file=sys.stderr)
        return 2

    python_path = ensure_venv(VENV_DIR, recreate=args.recreate_venv, dry_run=args.dry_run)
    run_command([str(python_path), "-m", "pip", "install", "--upgrade", "pip", "setuptools", "wheel"], dry_run=args.dry_run)
    run_command([str(python_path), "-m", "pip", "install", "-r", str(REQUIREMENTS_FILE)], dry_run=args.dry_run)

    gpus, gpu_detail = detect_nvidia_gpus()
    if gpu_detail:
        print(f"GPU detection: {gpu_detail}")
    try:
        gpu_value, gpu_message = choose_gpu_value(
            gpus,
            requested_gpu=args.gpu,
            force_cpu=args.cpu,
            assume_yes=args.yes,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(gpu_message)

    if platform_key() == "windows" and not args.dry_run:
        for path in windows_cache_paths(os.environ).values():
            directory_writable(path, create=True)

    env_values = build_env_values(python_executable=python_path, gpu_value=gpu_value)
    write_env_file(env_values, ENV_FILE, dry_run=args.dry_run)
    if platform_key() == "windows":
        write_powershell_env_file(env_values, POWERSHELL_ENV_FILE, dry_run=args.dry_run)

    wb_ok, wb_message = ensure_workbench_build(
        project_root=PROJECT_ROOT,
        rebuild=args.rebuild_workbench,
        skip=args.skip_workbench,
        dry_run=args.dry_run,
    )
    if not wb_ok:
        print(wb_message, file=sys.stderr)
        return 2
    print(wb_message)

    download_sample_scene, sample_scene_message = choose_sample_scene_download(
        with_sample_scene=args.with_sample_scene,
        no_sample_scene=args.no_sample_scene,
        assume_yes=args.yes,
    )
    print(sample_scene_message)
    if download_sample_scene:
        try:
            install_sample_scene(dry_run=args.dry_run)
        except Exception as exc:
            print(f"Sample scene download failed: {exc}", file=sys.stderr)
            return 1

    if args.dry_run:
        print("Dry run complete; no virtual environment or local env file was changed.")
        return 0

    print("Running environment doctor...")
    results = collect_doctor_results(python_executable=python_path, create_windows_cache_dirs=True)
    print_doctor_report(results)
    print()
    print("Start OpenAirTwin with:")
    print(f"  {launch_command()}")
    return 1 if has_failures(results) else 0


def run_doctor() -> int:
    results = collect_doctor_results()
    print_doctor_report(results)
    return 1 if has_failures(results) else 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Install and diagnose OpenAirTwin runtime dependencies.")
    parser.add_argument("--doctor", action="store_true", help="Run environment checks without installing packages.")
    parser.add_argument("--yes", action="store_true", help="Use non-interactive defaults.")
    parser.add_argument("--recreate-venv", action="store_true", help="Remove and recreate .venv before installing.")
    parser.add_argument("--dry-run", action="store_true", help="Show actions without creating .venv or writing local config.")
    gpu_group = parser.add_mutually_exclusive_group()
    gpu_group.add_argument("--gpu", help="Pin CUDA_VISIBLE_DEVICES to a GPU index or UUID.")
    gpu_group.add_argument("--cpu", action="store_true", help="Force CPU mode by setting CUDA_VISIBLE_DEVICES to empty.")
    scene_group = parser.add_mutually_exclusive_group()
    scene_group.add_argument("--with-sample-scene", action="store_true", help="Download and install the 11_SW_7A-D sample scene.")
    scene_group.add_argument("--no-sample-scene", action="store_true", help="Skip the sample scene prompt and download.")
    workbench_group = parser.add_mutually_exclusive_group()
    workbench_group.add_argument(
        "--rebuild-workbench",
        action="store_true",
        help="Force a local rebuild of the frontend Workbench bundle.",
    )
    workbench_group.add_argument(
        "--skip-workbench",
        action="store_true",
        help="Skip local Workbench build during installation.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.doctor:
        return run_doctor()
    return run_install(args)


if __name__ == "__main__":
    raise SystemExit(main())
