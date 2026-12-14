"""Step 1 tests: discovery, paths, policies, controls, STOP cases (T-STOP-1..4), and T-NAN."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import pytest

from starfall import StopError
from starfall.io import (
    discover_sources,
    load_sources,
    normalize_blank,
    parse_date,
    parse_decimal,
    parse_percent,
    verify_input_hashes,
)
from starfall.paths import load_paths
from starfall.policies import load_controls, load_policies


def _run_cli(repo_root: Path, *extra_args: str) -> subprocess.CompletedProcess[str]:
    script = repo_root / "skills" / "starfall-review" / "scripts" / "run_model.py"
    return subprocess.run(
        [sys.executable, str(script), *extra_args],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )


def test_check_cli_default(repo_root: Path) -> None:
    proc = _run_cli(repo_root, "--check")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Resolved folders:" in proc.stdout
    assert "data_folder:" in proc.stdout
    assert "results_folder:" in proc.stdout
    assert "memory_folder:" in proc.stdout
    assert "Discovered sources (6/6):" in proc.stdout
    assert "CHECK OK" in proc.stdout


def test_discovery_ignores_filenames(temp_workspace: dict) -> None:
    data_dir: Path = temp_workspace["data"]
    # Rename all six files to arbitrary names while preserving extensions.
    for idx, fpath in enumerate(sorted(data_dir.iterdir()), start=1):
        fpath.rename(data_dir / f"renamed_source_{idx}{fpath.suffix}")

    disc = discover_sources(data_dir)
    assert set(disc.sources.keys()) == {"roster", "market", "incentives", "equity", "payroll", "controls"}
    assert disc.unmatched_files == []

    loaded = load_sources(disc)
    ok, mismatches = verify_input_hashes(loaded)
    assert ok and mismatches == []
    assert loaded.sources["roster"].row_counts[""] == 18
    assert loaded.sources["market"].row_counts["Market Reference"] == 48


def test_t_nan_blank_normalization(originals_dir: Path) -> None:
    """T-NAN: blank cells normalize cleanly to None without raising errors."""
    for blank in (None, "", "   ", "\t", float("nan"), math.nan):
        assert normalize_blank(blank) is None
        assert parse_date(blank) == (None, None)
        assert parse_decimal(blank) == (None, None)
        assert parse_percent(blank) == (None, None)

    disc = discover_sources(originals_dir)
    loaded = load_sources(disc)
    roster_rows = loaded.sources["roster"].tables[""]
    # Blank Termination Date and blank Bonus Target Override must be None (not NaN or '').
    blank_terms = [r for r in roster_rows if r["Termination Date"] is None]
    blank_ovrs = [r for r in roster_rows if r["Bonus Target Override"] is None]
    assert len(blank_terms) >= 15
    assert len(blank_ovrs) >= 15
    for row in roster_rows:
        d, derr = parse_date(row["Termination Date"])
        assert derr is None
        if row["Termination Date"] is None:
            assert d is None
        o, oerr = parse_percent(row["Bonus Target Override"])
        assert oerr is None
        if row["Bonus Target Override"] is None:
            assert o is None


def test_t_stop_1_missing_currency_column(repo_root: Path, temp_workspace: dict) -> None:
    """T-STOP-1: Roster without Currency column -> STOP naming Currency, STOP.md written, no workbook."""
    data_dir: Path = temp_workspace["data"]
    roster_path = data_dir / "01_Starfall_Workday_Roster.csv"
    with roster_path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
        fieldnames = [c for c in rows[0].keys() if c != "Currency"]
    with roster_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            row.pop("Currency", None)
            writer.writerow(row)

    proc = _run_cli(repo_root, "--paths", str(temp_workspace["paths_yaml"]))
    assert proc.returncode == 2
    assert "Currency" in proc.stdout
    last_json = json.loads(proc.stdout.strip().splitlines()[-1])
    assert last_json["status"] == "STOP"
    run_folder = Path(last_json["run_folder"])
    assert (run_folder / "STOP.md").is_file()
    assert "Currency" in (run_folder / "STOP.md").read_text(encoding="utf-8")
    assert not (run_folder / "Starfall_Comp_Model.xlsx").exists()


def test_t_stop_2_two_candidates_for_controls(repo_root: Path, temp_workspace: dict) -> None:
    """T-STOP-2: Two files for controls (.xlsx + .xlsm) -> STOP naming both."""
    data_dir: Path = temp_workspace["data"]
    orig_controls = data_dir / "06_Starfall_CEO_Finance_and_AI_Controls.xlsx"
    dup_controls = data_dir / "06_Starfall_CEO_Finance_and_AI_Controls_copy.xlsm"
    shutil.copy2(orig_controls, dup_controls)

    with pytest.raises(StopError) as excinfo:
        discover_sources(data_dir)
    msg = excinfo.value.message
    assert "two candidate files" in msg
    assert orig_controls.name in msg
    assert dup_controls.name in msg

    proc = _run_cli(repo_root, "--paths", str(temp_workspace["paths_yaml"]))
    assert proc.returncode == 2
    assert orig_controls.name in proc.stdout
    assert dup_controls.name in proc.stdout


def test_t_stop_3_missing_folder(repo_root: Path, tmp_path: Path) -> None:
    """T-STOP-3: paths.yaml points to a missing folder -> STOP naming the folder."""
    missing_dir = tmp_path / "does_not_exist_folder"
    out_dir = tmp_path / "out"
    mem_dir = tmp_path / "mem"
    out_dir.mkdir()
    mem_dir.mkdir()
    bad_paths = tmp_path / "bad_paths.yaml"
    bad_paths.write_text(
        f"data_folder: \"{missing_dir.as_posix()}\"\n"
        f"results_folder: \"{out_dir.as_posix()}\"\n"
        f"memory_folder: \"{mem_dir.as_posix()}\"\n",
        encoding="utf-8",
    )

    with pytest.raises(StopError) as excinfo:
        load_paths(bad_paths, repo_root=repo_root)
    assert "folder not found" in excinfo.value.message
    assert "does_not_exist_folder" in excinfo.value.message

    proc = _run_cli(repo_root, "--paths", str(bad_paths))
    assert proc.returncode == 2
    assert "does_not_exist_folder" in proc.stdout


def test_t_stop_4_invalid_policy(repo_root: Path, tmp_path: Path, temp_workspace: dict) -> None:
    """T-STOP-4: policies.yaml with unknown key or invalid value -> STOP 'safety controls are not configurable'."""
    bad_unknown = tmp_path / "policies_unknown.yaml"
    bad_unknown.write_text(
        'policy_version: "1.0.0"\n'
        'approved_by: "PENDING"\n'
        "policies:\n"
        "  P1_leaver_eligibility: {value: HOLD, allowed: [HOLD, PAY_PRORATED, FORFEIT], owner: PEOPLE_FINANCE}\n"
        "  P2_proration_method: {value: DAILY, allowed: [DAILY, MONTHLY, NONE], owner: PEOPLE_FINANCE}\n"
        "  P3_pending_in_forecast: {value: INCLUDE_PROVISIONAL, allowed: [INCLUDE_PROVISIONAL, EXCLUDE], owner: FINANCE}\n"
        "  P4_range_guardrail: {value: CLAMP, allowed: [CLAMP, FLAG_ONLY], owner: COMP}\n"
        "  P6_equity_annualization: {value: PLAN_YEAR_VESTING, allowed: [PLAN_YEAR_VESTING, GRANT_VALUE_OVER_YEARS], owner: COMP}\n"
        "  DISABLE_VALIDATOR: {value: true}\n",
        encoding="utf-8",
    )
    with pytest.raises(StopError) as excinfo:
        load_policies(bad_unknown)
    assert "safety controls are not configurable" in excinfo.value.message

    bad_value = tmp_path / "policies_badval.yaml"
    bad_value.write_text(
        'policy_version: "1.0.0"\n'
        'approved_by: "PENDING"\n'
        "policies:\n"
        "  P1_leaver_eligibility: {value: AUTO_PAY, allowed: [HOLD, PAY_PRORATED, FORFEIT], owner: PEOPLE_FINANCE}\n"
        "  P2_proration_method: {value: DAILY, allowed: [DAILY, MONTHLY, NONE], owner: PEOPLE_FINANCE}\n"
        "  P3_pending_in_forecast: {value: INCLUDE_PROVISIONAL, allowed: [INCLUDE_PROVISIONAL, EXCLUDE], owner: FINANCE}\n"
        "  P4_range_guardrail: {value: CLAMP, allowed: [CLAMP, FLAG_ONLY], owner: COMP}\n"
        "  P6_equity_annualization: {value: PLAN_YEAR_VESTING, allowed: [PLAN_YEAR_VESTING, GRANT_VALUE_OVER_YEARS], owner: COMP}\n",
        encoding="utf-8",
    )
    with pytest.raises(StopError) as excinfo2:
        load_policies(bad_value)
    assert "safety controls are not configurable" in excinfo2.value.message

    proc = _run_cli(repo_root, "--paths", str(temp_workspace["paths_yaml"]), "--policies", str(bad_value))
    assert proc.returncode == 2
    assert "safety controls are not configurable" in proc.stdout


def test_unknown_control_key_stops(tmp_path: Path, repo_root: Path) -> None:
    raw = (repo_root / "config" / "controls.yaml").read_text(encoding="utf-8")
    bad_ctrl = tmp_path / "bad_controls.yaml"
    bad_ctrl.write_text(raw + "\nextra_unknown_section: 123\n", encoding="utf-8")
    with pytest.raises(StopError) as excinfo:
        load_controls(bad_ctrl)
    assert "Unknown control key" in excinfo.value.message


def test_extra_column_and_unmatched_file_warnings(temp_workspace: dict) -> None:
    data_dir: Path = temp_workspace["data"]
    # Add an extra column to roster.
    roster_path = data_dir / "01_Starfall_Workday_Roster.csv"
    with roster_path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
        fieldnames = list(rows[0].keys()) + ["Extra_Audit_Note"]
    with roster_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            row["Extra_Audit_Note"] = "note"
            writer.writerow(row)
    # Add an unrelated CSV.
    (data_dir / "random_notes.csv").write_text("ColA,ColB\n1,2\n", encoding="utf-8")

    disc = discover_sources(data_dir)
    assert "random_notes.csv" in disc.unmatched_files
    assert any(w["code"] == "SCH-EXTRA" and "Extra_Audit_Note" in w["columns"] for w in disc.extra_column_warnings)
