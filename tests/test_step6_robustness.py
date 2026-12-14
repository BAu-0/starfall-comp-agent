"""Step 6 tests: T-NEW-1..3, T-APPROVE, T-RULES engine propagation, and n=5 seeded-defect measurement."""

from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

from fixtures.make_variants import generate_all_variants
from starfall.engine import run_engine
from starfall.io import discover_sources, load_sources
from starfall.policies import load_controls, load_policies
from starfall.rules import parse_rules


def _run_cli(repo_root: Path, script_name: str, *args: str) -> subprocess.CompletedProcess[str]:
    script = repo_root / "skills" / "starfall-review" / "scripts" / script_name
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )


def _run_model(repo_root: Path, paths_yaml: Path, run_id: str) -> dict:
    proc = _run_cli(repo_root, "run_model.py", "--paths", str(paths_yaml), "--run-id", run_id)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["status"] == "OK"
    return json.loads((Path(payload["run_folder"]) / "engine_state.json").read_text(encoding="utf-8"))


def test_t_new_1_seattle_unmapped_market(repo_root: Path, temp_workspace: dict) -> None:
    """T-NEW-1: New employee in Seattle -> Blocking unmapped market, lines on Hold, others unchanged."""
    variants = generate_all_variants(repo_root)
    base_state = _run_model(repo_root, temp_workspace["paths_yaml"], "new1_base")

    shutil.copy2(variants["roster_new_employee_seattle.csv"], temp_workspace["data"] / "01_Starfall_Workday_Roster.csv")
    new_state = _run_model(repo_root, temp_workspace["paths_yaml"], "new1_seattle")

    assert any(e["code"] == "REF-MARKET" and e["severity"] == "Blocking" and "STF090" in e["record"] for e in new_state["exceptions"])
    seattle_lines = [l for l in new_state["payroll_lines"] if l["employee_id"] == "STF090"]
    assert all(l["status"] == "Hold" for l in seattle_lines)
    # Existing employee STF001 unchanged
    s1_base = next(e for e in base_state["employees"] if e["employee_id"] == "STF001")
    s1_new = next(e for e in new_state["employees"] if e["employee_id"] == "STF001")
    assert s1_base["forecast_incentive_usd"] == s1_new["forecast_incentive_usd"]


def test_t_new_2_valid_employee_hand_verified(repo_root: Path, temp_workspace: dict) -> None:
    """T-NEW-2: New valid employee (Austin, Engineering, P3, 2024 hire, USD 130,000) matches hand calculation."""
    variants = generate_all_variants(repo_root)
    shutil.copy2(variants["roster_new_valid_employee.csv"], temp_workspace["data"] / "01_Starfall_Workday_Roster.csv")
    shutil.copy2(variants["incentives_new_valid_employee.xlsx"], temp_workspace["data"] / "03_Starfall_Incentive_Inputs.xlsx")

    state = _run_model(repo_root, temp_workspace["paths_yaml"], "new2_valid")
    emp = next(e for e in state["employees"] if e["employee_id"] == "STF091")

    # Hand calculation for STF091:
    # Market = United States Zone 1, Engineering P3 range = 104,000 / 130,000 / 156,000
    # Base = 130,000 USD -> compa = 130,000 / 130,000 = 1.000, penetration = 0.500, status = Within
    # Payout factor = 0.5*1.10 + 0.3*1.20 + 0.2*1.05 = 0.55 + 0.36 + 0.21 = 1.120
    # Target bonus = 130,000 * 0.12 * 1.0 = 15,600.00; Forecast bonus = 15,600 * 1.12 = 17,472.00
    # Milestones (Neon Siege, P3 milestone target 6%):
    #   Launch (0.3, mult 1.25): 130,000 * 0.06 * 0.3 * 1.25 = 2,925.00
    #   30-Day (0.3, mult 1.10): 130,000 * 0.06 * 0.3 * 1.10 = 2,574.00
    #   90-Day (0.4, mult 1.30): 130,000 * 0.06 * 0.4 * 1.30 = 4,056.00
    #   Total forecast milestone = 9,555.00
    # Total forecast incentive = 17,472.00 + 9,555.00 = 27,027.00 USD
    assert emp["calc_status"] == "Calculated"
    assert f"{float(emp['compa_ratio']):.3f}" == "1.000"
    assert f"{float(emp['penetration']):.3f}" == "0.500"
    assert emp["range_status"] == "Within"
    assert f"{float(emp['payout_factor']):.3f}" == "1.120"
    assert f"{float(emp['forecast_bonus_usd']):.2f}" == "17472.00"
    assert f"{float(emp['forecast_milestone_usd']):.2f}" == "9555.00"
    assert f"{float(emp['forecast_incentive_usd']):.2f}" == "27027.00"


def test_t_new_3_removed_and_changed_employee(repo_root: Path, temp_workspace: dict) -> None:
    """T-NEW-3: STF013 removed and STF002 base raised +10,000 -> Change Report explains both and totals match."""
    variants = generate_all_variants(repo_root)
    base_state = _run_model(repo_root, temp_workspace["paths_yaml"], "new3_base")

    shutil.copy2(variants["roster_removed_and_changed.csv"], temp_workspace["data"] / "01_Starfall_Workday_Roster.csv")
    new_state = _run_model(repo_root, temp_workspace["paths_yaml"], "new3_mod")

    changes = new_state["changes"]
    assert "STF013#1" in changes["employees_removed"]
    assert any(c["employee_id"] == "STF002" for c in changes["employee_changes"])

    # Expected delta:
    # - Remove STF013: -2,739.20 USD
    # + STF002 base +10,000 USD:
    #     bonus delta = 10,000 * 0.15 * 1.14 = +1,710.00
    #     milestone delta = 10,000 * 0.08 * (0.3*1.25 + 0.3*1.1 + 0.4*1.3) = 800 * 1.225 = +980.00
    #     total STF002 delta = +2,690.00
    # Net forecast incentive delta = +2,690.00 - 2,739.20 = -49.20 USD
    base_fcst = Decimal(base_state["totals"]["forecast_incentive_usd"])
    new_fcst = Decimal(new_state["totals"]["forecast_incentive_usd"])
    assert (new_fcst - base_fcst) == Decimal("-49.20")


def test_t_approve_moonbound_90_day(repo_root: Path, temp_workspace: dict) -> None:
    """T-APPROVE: Moonbound 90-Day set to Approved -> 4 lines Hold -> Ready; STF011 stays Hold; forecast unchanged."""
    variants = generate_all_variants(repo_root)
    base_state = _run_model(repo_root, temp_workspace["paths_yaml"], "app_base")

    shutil.copy2(variants["incentives_moonbound_approved.xlsx"], temp_workspace["data"] / "03_Starfall_Incentive_Inputs.xlsx")
    new_state = _run_model(repo_root, temp_workspace["paths_yaml"], "app_after")

    assert new_state["totals"]["forecast_incentive_usd"] == base_state["totals"]["forecast_incentive_usd"]
    assert new_state["payroll_summary"]["ready"] == 45
    assert new_state["payroll_summary"]["hold"] == 15

    moved = {
        c["employee_id"]
        for c in new_state["changes"]["payroll_status_changes"]
        if c["before"] == "Hold" and c["after"] == "Ready"
    }
    assert moved == {"STF003", "STF004", "STF008", "STF017"}

    stf011_lines = [l for l in new_state["payroll_lines"] if l["employee_id"] == "STF011"]
    assert all(l["status"] == "Hold" for l in stf011_lines)


def test_t_rules_fx18_and_prod_p60_in_engine(repo_root: Path, temp_workspace: dict) -> None:
    """T-RULES engine propagation: FX=18 changes USD for MXN employees only; Production P60 updates Production ranges."""
    variants = generate_all_variants(repo_root)
    base_state = _run_model(repo_root, temp_workspace["paths_yaml"], "rules_base")

    # FX 18
    shutil.copy2(variants["controls_fx_18.xlsx"], temp_workspace["data"] / "06_Starfall_CEO_Finance_and_AI_Controls.xlsx")
    fx18_state = _run_model(repo_root, temp_workspace["paths_yaml"], "rules_fx18")
    b1 = next(e for e in base_state["employees"] if e["employee_id"] == "STF001")
    f1 = next(e for e in fx18_state["employees"] if e["employee_id"] == "STF001")
    assert b1["forecast_bonus_local"] == f1["forecast_bonus_local"]
    assert Decimal(f1["forecast_bonus_usd"]) < Decimal(b1["forecast_bonus_usd"])
    b2 = next(e for e in base_state["employees"] if e["employee_id"] == "STF002")
    f2 = next(e for e in fx18_state["employees"] if e["employee_id"] == "STF002")
    assert Decimal(b2["forecast_bonus_usd"]) == Decimal(f2["forecast_bonus_usd"])

    # Production P60
    shutil.copy2(variants["controls_production_p60.xlsx"], temp_workspace["data"] / "06_Starfall_CEO_Finance_and_AI_Controls.xlsx")
    p60_state = _run_model(repo_root, temp_workspace["paths_yaml"], "rules_p60")
    b_prod = next(r for r in base_state["salary_ranges"] if r["range_key"] == "United States Zone 1|Production|P3")
    n_prod = next(r for r in p60_state["salary_ranges"] if r["range_key"] == "United States Zone 1|Production|P3")
    assert b_prod["midpoint_pct"] == "P50" and n_prod["midpoint_pct"] == "P60"
    assert Decimal(n_prod["midpoint"]) > Decimal(b_prod["midpoint"])


def test_seeded_defect_measurement_n5(repo_root: Path, originals_dir: Path) -> None:
    """§20.3 Measurement: run all 5 planted defects, verify 100% recall/precision, write tests/ci_output/measurement.json."""
    variants = generate_all_variants(repo_root)
    policies = load_policies(repo_root / "config" / "policies.yaml")
    controls = load_controls(repo_root / "config" / "controls.yaml")

    base_loaded = load_sources(discover_sources(originals_dir))
    base_rules = parse_rules(base_loaded)
    base_res = run_engine(loaded=base_loaded, rules=base_rules, policies=policies, controls=controls)
    base_keys = {(e["code"], e["record"], e["severity"]) for e in base_res["exceptions"]}

    cases = [
        ("SD-01", "Duplicate Employee ID (distinct person)", "01_Starfall_Workday_Roster.csv", "defect_01_duplicate_id.csv", "UNQ-EMP-ID", "Blocking", "STF001"),
        ("SD-02", "Blank Compensation Level", "01_Starfall_Workday_Roster.csv", "defect_02_blank_level.csv", "REQ-LEVEL", "Blocking", "STF002"),
        ("SD-03", "Currency switched to other market", "01_Starfall_Workday_Roster.csv", "defect_03_currency_switch.csv", "XFD-CURRENCY", "Blocking", "STF003"),
        ("SD-04", "Termination date before hire date", "01_Starfall_Workday_Roster.csv", "defect_04_term_before_hire.csv", "XFD-TERM-BEFORE-HIRE", "Blocking", "STF004"),
        ("SD-05", "Milestone achievement multiplier 3.0", "03_Starfall_Incentive_Inputs.xlsx", "defect_05_milestone_mult_3x.xlsx", "APP-CAP", "Info", "Neon Siege|Launch"),
    ]

    tp = 0
    fn = 0
    fp = 0
    details = []
    t_start = time.perf_counter()

    for cid, desc, target_name, var_name, exp_code, exp_sev, exp_rec_substr in cases:
        t0 = time.perf_counter()
        tmp_dir = repo_root / "tests" / "ci_output" / f"tmp_{cid}"
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir)
        tmp_dir.mkdir(parents=True, exist_ok=True)
        for src in originals_dir.iterdir():
            if src.is_file():
                shutil.copy2(src, tmp_dir / src.name)
        shutil.copy2(variants[var_name], tmp_dir / target_name)

        loaded = load_sources(discover_sources(tmp_dir))
        rules = parse_rules(loaded)
        res = run_engine(loaded=loaded, rules=rules, policies=policies, controls=controls)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

        new_keys = {(e["code"], e["record"], e["severity"]) for e in res["exceptions"]} - base_keys
        detected = any(c == exp_code and s == exp_sev and exp_rec_substr in r for c, r, s in new_keys)
        # Check for unrelated false positives on unaffected records
        unexpected_fp = [
            (c, r, s) for c, r, s in new_keys
            if exp_rec_substr not in r and not (cid == "SD-01" and "SF-G001" in r) and not (cid == "SD-04" and "SF-G004" in r) and not (cid == "SD-04" and c in ("POL-LEAVER", "APP-ELG"))
        ]
        if detected:
            tp += 1
        else:
            fn += 1
        fp += len(unexpected_fp)

        details.append(
            {
                "case_id": cid,
                "defect": desc,
                "variant_file": var_name,
                "expected_code": exp_code,
                "expected_severity": exp_sev,
                "detected": detected,
                "unexpected_false_positives": [list(x) for x in unexpected_fp],
                "cycle_time_ms": elapsed_ms,
            }
        )
        shutil.rmtree(tmp_dir, ignore_errors=True)

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    accuracy = tp / len(cases)

    summary = {
        "sample_size_n": len(cases),
        "true_positives": tp,
        "false_negatives": fn,
        "false_positives": fp,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "accuracy": round(accuracy, 4),
        "total_cycle_time_s": round(time.perf_counter() - t_start, 3),
        "limitations": (
            "Small synthetic sample (n=5); single planted defect per file; "
            "tests deterministic check detection without live LLM non-determinism."
        ),
        "cases": details,
    }
    out_path = repo_root / "tests" / "ci_output" / "measurement.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    assert tp == 5 and fn == 0 and fp == 0, f"Measurement failed: {summary}"
