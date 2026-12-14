"""Backend CLI entry point for the Starfall Compensation Review Agent."""

from __future__ import annotations

import argparse
from datetime import datetime
import importlib
import json
from pathlib import Path
import shutil
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from starfall import MODEL_VERSION, StopError
from starfall.io import discover_sources, load_sources, verify_input_hashes
from starfall.paths import ResolvedPaths, get_repo_root, load_paths
from starfall.policies import load_controls, load_policies

REQUIRED_PACKAGES = ("pandas", "openpyxl", "yaml")


def _find_libreoffice() -> str | None:
    for candidate in ("soffice", "libreoffice"):
        found = shutil.which(candidate)
        if found:
            return found
    default_paths = [
        Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
        Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
        Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"),
    ]
    for path in default_paths:
        if path.is_file():
            return str(path)
    return None


def _check_environment() -> tuple[bool, list[str], dict[str, str]]:
    missing: list[str] = []
    versions: dict[str, str] = {"python": sys.version.split()[0]}
    if sys.version_info < (3, 10):
        missing.append(f"python>=3.10 (found {versions['python']})")
    for pkg in REQUIRED_PACKAGES:
        try:
            mod = importlib.import_module(pkg)
            versions[pkg] = getattr(mod, "__version__", "installed")
        except ImportError:
            missing.append(pkg)
    lo = _find_libreoffice()
    versions["libreoffice"] = lo if lo else "NOT_AVAILABLE"
    return len(missing) == 0, missing, versions


def _make_run_id() -> str:
    return datetime.now().strftime("%Y-%m-%d_%H%M%S")


def _write_stop_file(results_folder: Path, run_id: str, err: StopError) -> Path:
    run_folder = results_folder / run_id
    run_folder.mkdir(parents=True, exist_ok=True)
    stop_path = run_folder / "STOP.md"
    lines = [
        f"# STOP — Run {run_id}",
        "",
        f"**Code:** `{err.code}`",
        "",
        f"**Reason:** {err.message}",
        "",
        "No workbook, payroll draft, or review report was produced for this run. "
        "The last valid run remains untouched.",
        "",
    ]
    if err.details:
        lines.append("## Details")
        lines.append("```json")
        lines.append(json.dumps(err.details, indent=2, default=str))
        lines.append("```")
        lines.append("")
    stop_path.write_text("\n".join(lines), encoding="utf-8")
    return run_folder


def _run_check(args: argparse.Namespace) -> int:
    ok_env, missing_pkgs, versions = _check_environment()
    print(f"Starfall Compensation Model v{MODEL_VERSION} — Environment Check")
    print(f"Python: {versions['python']}")
    if not ok_env:
        print(f"MISSING PACKAGES: {', '.join(missing_pkgs)}")
        print("Install with: pip install -r requirements.txt")
        return 1

    print(
        f"Packages: pandas={versions['pandas']}, openpyxl={versions['openpyxl']}, "
        f"pyyaml={versions['yaml']}"
    )
    print(f"LibreOffice: {versions['libreoffice']}")

    repo_root = get_repo_root()
    try:
        paths = load_paths(args.paths, repo_root=repo_root)
        policies_path = Path(args.policies) if args.policies else paths.config_folder / "policies.yaml"
        controls_path = Path(args.controls) if args.controls else paths.config_folder / "controls.yaml"
        policies = load_policies(policies_path)
        controls = load_controls(controls_path)
        discovery = discover_sources(paths.data_folder)
    except StopError as err:
        print(err.message)
        return 2

    print("Resolved folders:")
    print(f"  data_folder:    {paths.data_folder}")
    print(f"  results_folder: {paths.results_folder}")
    print(f"  memory_folder:  {paths.memory_folder}")
    print(
        f"Configs OK: policies v{policies.policy_version}, "
        f"controls v{controls['controls_version']}"
    )
    print("Discovered sources (6/6):")
    for key, src in discovery.sources.items():
        print(f"  {key:<12} -> {src.path.name}")
    if discovery.unmatched_files:
        print(f"Ignored unmatched files: {', '.join(discovery.unmatched_files)}")
    if discovery.extra_column_warnings:
        print(f"Extra column warnings (SCH-EXTRA): {len(discovery.extra_column_warnings)}")
    print("CHECK OK")
    return 0


def _run_pipeline(args: argparse.Namespace) -> int:
    run_id = _make_run_id()
    repo_root = get_repo_root()
    paths: ResolvedPaths | None = None

    try:
        paths = load_paths(args.paths, repo_root=repo_root)
        policies_path = Path(args.policies) if args.policies else paths.config_folder / "policies.yaml"
        controls_path = Path(args.controls) if args.controls else paths.config_folder / "controls.yaml"
        policies = load_policies(policies_path)
        controls = load_controls(controls_path)
        discovery = discover_sources(paths.data_folder)
        loaded = load_sources(discovery)
        hashes_ok, mismatches = verify_input_hashes(loaded)
        if not hashes_ok:
            raise StopError(
                f"STOP: input file hash changed during read: {mismatches}",
                code="STOP_INPUT_MUTATED",
                details={"mismatches": mismatches},
            )
    except StopError as err:
        run_folder_str = ""
        if paths is not None:
            run_folder = _write_stop_file(paths.results_folder, run_id, err)
            run_folder_str = str(run_folder)
        print(err.message)
        print(
            json.dumps(
                {
                    "status": "STOP",
                    "run_id": run_id,
                    "run_folder": run_folder_str,
                    "code": err.code,
                    "message": err.message,
                }
            )
        )
        return 2
    except Exception as exc:
        print(f"ERROR: {exc}")
        print(json.dumps({"status": "ERROR", "run_id": run_id, "run_folder": "", "message": str(exc)}))
        return 1

    print(f"Resolved folders: data={paths.data_folder} | results={paths.results_folder} | memory={paths.memory_folder}")
    print(f"Loaded 6/6 sources (policies v{policies.policy_version}, controls v{controls['controls_version']}).")
    print(
        json.dumps(
            {
                "status": "OK",
                "run_id": run_id,
                "run_folder": str(paths.results_folder / run_id),
                "sources_loaded": len(loaded.sources),
            }
        )
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Starfall compensation model.")
    parser.add_argument("--check", action="store_true", help="Check environment, folders, configs, and input discovery.")
    parser.add_argument("--paths", default=None, help="Path to paths.yaml override.")
    parser.add_argument("--policies", default=None, help="Path to policies.yaml override.")
    parser.add_argument("--controls", default=None, help="Path to controls.yaml override.")
    args = parser.parse_args(argv)

    if args.check:
        return _run_check(args)
    return _run_pipeline(args)


if __name__ == "__main__":
    raise SystemExit(main())
