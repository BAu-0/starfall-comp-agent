"""Backend CLI entry point for the Starfall Compensation Review Agent."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib
import json
from pathlib import Path
import shutil
import sys
import time

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path = [p for p in sys.path if Path(p).resolve() != SCRIPT_DIR]
sys.path.append(str(SCRIPT_DIR))

from starfall import MODEL_VERSION, StopError
from starfall.brief import build_agent_brief
from starfall.checks import write_exceptions_csv
from starfall.compare import build_change_report
from starfall.decisions import (
    OPERATOR_DISCLAIMER,
    apply_active_decisions,
    clear_session_operator,
    export_working_copies,
    get_session_operator,
    set_session_operator,
)
from starfall.engine import compute_policy_impact, run_engine
from starfall.integrity import check_integrity, read_agent_version
from starfall.io import discover_sources, load_sources, verify_input_hashes
from starfall.paths import ResolvedPaths, get_repo_root, load_paths
from starfall.payroll import write_payroll_csv
from starfall.policies import load_controls, load_policies
from starfall.reconcile import run_reconciliations
from starfall.rules import parse_rules
from starfall.runlog import (
    append_run_history,
    build_engine_state,
    combined_inputs_hash,
    write_json,
)
from starfall.workbook import build_workbook

REQUIRED_PACKAGES = ("pandas", "openpyxl", "yaml")


def _find_libreoffice() -> str | None:
    for candidate in ("soffice", "libreoffice"):
        found = shutil.which(candidate)
        if found:
            return found
    for path in (
        Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
        Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
        Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"),
    ):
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


def _make_run_id(results_folder: Path | None = None) -> str:
    base = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    if results_folder is None or not (results_folder / base).exists():
        return base
    suffix = 1
    while (results_folder / f"{base}_{suffix:02d}").exists():
        suffix += 1
    return f"{base}_{suffix:02d}"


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
    if args.reset_operator:
        clear_session_operator(paths.memory_folder)
        print("Session reviewer: RESET (new conversation)")
    if args.operator:
        op = set_session_operator(paths.memory_folder, args.operator)
        print(f"Session reviewer registered: {op['operator']}")
        print(f"Disclaimer: {OPERATOR_DISCLAIMER}")
    else:
        active_op = get_session_operator(paths.memory_folder)
        print(f"Session reviewer: {active_op or 'NOT SET'}")
    print(f"Configs OK: policies v{policies.policy_version}, controls v{controls['controls_version']}")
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
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    t0 = time.perf_counter()
    timings: dict[str, float] = {}
    repo_root = get_repo_root()
    paths: ResolvedPaths | None = None
    run_id = args.run_id or _make_run_id()

    try:
        paths = load_paths(args.paths, repo_root=repo_root)
        if args.reset_operator:
            clear_session_operator(paths.memory_folder)
        if args.operator:
            set_session_operator(paths.memory_folder, args.operator)
        active_operator = get_session_operator(paths.memory_folder)
        if not args.run_id:
            run_id = _make_run_id(paths.results_folder)

        t_stage = time.perf_counter()
        policies_path = Path(args.policies) if args.policies else paths.config_folder / "policies.yaml"
        controls_path = Path(args.controls) if args.controls else paths.config_folder / "controls.yaml"
        policies = load_policies(policies_path)
        controls = load_controls(controls_path)
        discovery = discover_sources(paths.data_folder)
        loaded_raw = load_sources(discovery)
        timings["intake_s"] = round(time.perf_counter() - t_stage, 3)

        # Apply active human decisions as an in-memory corrections layer (never mutating input files).
        t_stage = time.perf_counter()
        loaded_working, decisions_applied, excluded_row_keys = apply_active_decisions(
            loaded=loaded_raw,
            memory_folder=paths.memory_folder,
            run_id=run_id,
        )
        rules = parse_rules(loaded_working)
        timings["rules_s"] = round(time.perf_counter() - t_stage, 3)

        t_stage = time.perf_counter()
        engine_result = run_engine(
            loaded=loaded_working,
            rules=rules,
            policies=policies,
            controls=controls,
            excluded_row_keys=excluded_row_keys,
        )
        policy_impact = compute_policy_impact(
            loaded=loaded_working,
            rules=rules,
            base_policies=policies,
            controls=controls,
            base_result=engine_result,
            excluded_row_keys=excluded_row_keys,
        )
        timings["engine_s"] = round(time.perf_counter() - t_stage, 3)

        hashes_ok, hash_mismatches = verify_input_hashes(loaded_raw)
        for skey, src in loaded_raw.sources.items():
            loaded_working.sources[skey].sha256_after = src.sha256_after

        integrity_info = check_integrity(repo_root)
        agent_version = read_agent_version(repo_root)

        # Pre-workbook reconciliations (RC-15 updated after recalc)
        reconciliation = run_reconciliations(
            loaded=loaded_working,
            rules=rules,
            controls=controls,
            engine_result=engine_result,
            hashes_ok=hashes_ok,
            workbook_crosscheck_fails=None,
        )

        run_folder = paths.results_folder / run_id
        run_folder.mkdir(parents=True, exist_ok=True)

        t_stage = time.perf_counter()
        write_payroll_csv(engine_result["payroll"]["lines"], run_folder / "payroll_draft.csv")
        write_exceptions_csv(engine_result["exceptions"], run_folder / "exceptions.csv")
        working_copies = export_working_copies(
            loaded_working=loaded_working,
            decisions_applied=decisions_applied,
            run_folder=run_folder,
        )

        rec_md_path = repo_root / "docs" / "recommendations.md"
        recalc_info = build_workbook(
            output_path=run_folder / "Starfall_Comp_Model.xlsx",
            run_id=run_id,
            loaded=loaded_working,
            rules=rules,
            policies=policies,
            controls=controls,
            engine_result=engine_result,
            reconciliation=reconciliation,
            policy_impact=policy_impact,
            integrity_info=integrity_info,
            paths_dict=paths.as_dict(),
            agent_version=agent_version,
            recommendations_path=rec_md_path,
        )
        timings["workbook_s"] = round(time.perf_counter() - t_stage, 3)

        if recalc_info.get("crosscheck_fails") is not None:
            reconciliation = run_reconciliations(
                loaded=loaded_working,
                rules=rules,
                controls=controls,
                engine_result=engine_result,
                hashes_ok=hashes_ok,
                workbook_crosscheck_fails=recalc_info["crosscheck_fails"],
            )

        engine_state = build_engine_state(
            run_id=run_id,
            loaded=loaded_working,
            rules=rules,
            policies=policies,
            controls=controls,
            engine_result=engine_result,
            reconciliation=reconciliation,
            integrity_info=integrity_info,
            paths_dict=paths.as_dict(),
            decisions_applied=decisions_applied,
        )

        changes, change_md = build_change_report(
            memory_folder=paths.memory_folder,
            current_run_id=run_id,
            current_state=engine_state,
        )
        engine_state["changes"] = changes

        brief = build_agent_brief(
            engine_state=engine_state,
            changes=changes,
            controls=controls,
        )

        write_json(run_folder / "engine_state.json", engine_state)
        write_json(run_folder / "agent_brief.json", brief)
        (run_folder / "change_report.md").write_text(change_md, encoding="utf-8")

        finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        timings["total_s"] = round(time.perf_counter() - t0, 3)

        exs = engine_result["exceptions"]
        ex_counts = {
            "blocking": sum(1 for e in exs if e["severity"] == "Blocking"),
            "warning": sum(1 for e in exs if e["severity"] == "Warning"),
            "info": sum(1 for e in exs if e["severity"] == "Info"),
        }
        ps = engine_result["payroll"]["summary"]

        run_log = {
            "run_id": run_id,
            "started_at": started_at,
            "finished_at": finished_at,
            "durations_by_stage": timings,
            "status": "OK",
            "model_version": MODEL_VERSION,
            "agent_version": agent_version,
            "policy_version": policies.policy_version,
            "controls_version": controls["controls_version"],
            "integrity": integrity_info,
            "folders": paths.as_dict(),
            "inputs": list(engine_state["inputs"].values()),
            "unmatched_files": loaded_raw.unmatched_files,
            "hash_mismatches": hash_mismatches,
            "rules_read": rules.to_log_list(),
            "policies": policies.values,
            "corrections_applied": decisions_applied,
            "exceptions_count": ex_counts,
            "reconciliation": {
                "banner": reconciliation["banner"],
                "results": reconciliation["checks"],
            },
            "recalc": recalc_info,
            "payroll": {
                "ready": ps["ready"],
                "hold": ps["hold"],
                "rejected": ps["rejected"],
                "ready_usd": str(ps["ready_usd"]),
                "hold_usd": str(ps["hold_usd"]),
            },
            "agent": {
                "author_tool": None,
                "notes_total": 0,
                "accepted": 0,
                "rejected": 0,
                "pending": ex_counts["blocking"] + ex_counts["warning"],
                "failed_checks_summary": {},
            },
            "decisions_applied": decisions_applied,
            "session_operator": active_operator,
            "working_copies": working_copies,
        }
        write_json(run_folder / "run_log.json", run_log)

        append_run_history(
            paths.memory_folder,
            {
                "run_id": run_id,
                "finished_at": finished_at,
                "status": "OK",
                "inputs_hash": combined_inputs_hash(loaded_raw),
                "forecast_incentive_usd": str(engine_result["totals"]["forecast_incentive_usd"]),
                "ready": ps["ready"],
                "hold": ps["hold"],
                "rejected": ps["rejected"],
                "blocking": ex_counts["blocking"],
                "warning": ex_counts["warning"],
                "info": ex_counts["info"],
                "banner": reconciliation["banner"],
                "integrity": integrity_info["status"],
                "notes_accepted": 0,
                "notes_pending": ex_counts["blocking"] + ex_counts["warning"],
                "run_folder": str(run_folder),
            },
        )

    except StopError as err:
        run_folder_str = ""
        if paths is not None:
            run_folder = _write_stop_file(paths.results_folder, run_id, err)
            run_folder_str = str(run_folder)
            append_run_history(
                paths.memory_folder,
                {
                    "run_id": run_id,
                    "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "status": "STOP",
                    "banner": err.code,
                    "run_folder": run_folder_str,
                },
            )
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

    print(
        f"Resolved folders: data={paths.data_folder} | "
        f"results={paths.results_folder} | memory={paths.memory_folder}"
    )
    print(
        f"Run {run_id} complete: {reconciliation['banner']} | Code={integrity_info['status']} | "
        f"Forecast USD {engine_result['totals']['forecast_incentive_usd']} | "
        f"Payroll {ps['ready']} Ready / {ps['hold']} Hold / {ps['rejected']} Rejected | "
        f"Recalc={recalc_info['status']}"
    )
    print(
        json.dumps(
            {
                "status": "OK",
                "run_id": run_id,
                "run_folder": str(run_folder),
                "banner": reconciliation["banner"],
                "integrity": integrity_info["status"],
                "recalc": recalc_info["status"],
                "session_operator": active_operator,
                "working_copies": working_copies,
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
    parser.add_argument("--run-id", default=None, help="Optional explicit run ID (e.g. sample_run).")
    parser.add_argument("--operator", default=None, help="Register authorized reviewer name for this session (illustrative demo control).")
    parser.add_argument("--reset-operator", action="store_true", help="Clear any prior session reviewer (start of a new conversation).")
    args = parser.parse_args(argv)

    if args.check:
        return _run_check(args)
    return _run_pipeline(args)


if __name__ == "__main__":
    raise SystemExit(main())
