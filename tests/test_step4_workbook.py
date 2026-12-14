"""Step 4 tests (T-WB): live formulas, defined names, tab order, zero employee names, anti-hardcoding."""

from __future__ import annotations

from pathlib import Path
import openpyxl

from starfall.engine import compute_policy_impact, run_engine
from starfall.io import discover_sources, load_sources, verify_input_hashes
from starfall.policies import load_controls, load_policies
from starfall.reconcile import run_reconciliations
from starfall.rules import parse_rules
from starfall.workbook import build_workbook


def test_t_wb_live_formulas_defined_names_and_no_names(repo_root: Path, originals_dir: Path, tmp_path: Path) -> None:
    """T-WB: Required tabs, live formulas in every calculated column, defined names, zero employee names."""
    loaded = load_sources(discover_sources(originals_dir))
    policies = load_policies(repo_root / "config" / "policies.yaml")
    controls = load_controls(repo_root / "config" / "controls.yaml")
    rules = parse_rules(loaded)
    res = run_engine(loaded=loaded, rules=rules, policies=policies, controls=controls)
    hashes_ok, _ = verify_input_hashes(loaded)
    rec = run_reconciliations(loaded=loaded, rules=rules, controls=controls, engine_result=res, hashes_ok=hashes_ok)
    pi = compute_policy_impact(loaded=loaded, rules=rules, base_policies=policies, controls=controls, base_result=res)

    out_xlsx = tmp_path / "Starfall_Comp_Model.xlsx"
    recalc = build_workbook(
        output_path=out_xlsx,
        run_id="test_wb_run",
        loaded=loaded,
        rules=rules,
        policies=policies,
        controls=controls,
        engine_result=res,
        reconciliation=rec,
        policy_impact=pi,
        integrity_info={"status": "NO_MANIFEST"},
        paths_dict={"data": str(originals_dir), "results": str(tmp_path), "memory": str(tmp_path)},
    )
    assert out_xlsx.is_file()

    wb = openpyxl.load_workbook(out_xlsx, data_only=False)
    expected_prefix = [
        "Start Here",
        "Executive Summary",
        "Assumptions",
        "Data Flow",
        "Salary Ranges",
        "Employee Calc",
        "Milestone Detail",
        "Equity Detail",
        "Payroll Draft",
        "Exceptions",
        "Reconciliation",
        "Cross-Check",
        "Policy Impact",
        "Run Log",
    ]
    assert wb.sheetnames[: len(expected_prefix)] == expected_prefix

    # Verify Defined Names exist
    for dn in (
        "PLAN_START", "PLAN_END", "W_COMPANY", "W_TEAM", "W_INDIVIDUAL",
        "FACTOR_MIN", "FACTOR_MAX", "MS_CAP", "MS_SERVICE_DAYS",
        "APPROVED_STATUS", "SCENARIO_CUT", "TOLERANCE_USD",
        "POLICY_P1", "POLICY_P2", "POLICY_P3", "POLICY_P4", "POLICY_P6", "FX_MXN",
    ):
        assert dn in wb.defined_names, f"Missing defined name {dn}"

    # Verify live formulas (must start with '=') in Employee Calc, Salary Ranges, Milestone Detail, Payroll Draft
    ws_emp = wb["Employee Calc"]
    emp_hdr = {ws_emp.cell(1, c).value: c for c in range(1, ws_emp.max_column + 1)}
    for col_name in (
        "Compa-ratio", "Penetration", "Range Status", "Base Pay (USD)", "Proration",
        "Payout Factor", "Target Bonus (Local)", "Forecast Bonus (Local)",
        "Target Milestone (Local)", "Forecast Milestone (Local)",
        "Annualized Equity (USD)", "Target Total Cash (USD)", "Target TDC (USD)", "Forecast Incentive (USD)",
    ):
        val = ws_emp.cell(2, emp_hdr[col_name]).value
        assert isinstance(val, str) and val.startswith("="), f"Expected live formula in Employee Calc › {col_name}, got {val!r}"

    ws_sr = wb["Salary Ranges"]
    sr_hdr = {ws_sr.cell(1, c).value: c for c in range(1, ws_sr.max_column + 1)}
    for col_name in ("Midpoint", "Formula Min", "Formula Max", "Final Min", "Final Max", "Spread", "Percentile Order OK"):
        val = ws_sr.cell(2, sr_hdr[col_name]).value
        assert isinstance(val, str) and val.startswith("="), f"Expected live formula in Salary Ranges › {col_name}"

    ws_pay = wb["Payroll Draft"]
    pay_hdr = {ws_pay.cell(1, c).value: c for c in range(1, ws_pay.max_column + 1)}
    assert str(ws_pay.cell(2, pay_hdr["Amount (Local)"]).value).startswith("=")
    assert str(ws_pay.cell(2, pay_hdr["Amount (USD)"]).value).startswith("=")

    # Verify NO unsupported functions (XLOOKUP, FILTER, UNIQUE, LET, LAMBDA)
    forbidden_funcs = ("XLOOKUP(", "FILTER(", "UNIQUE(", "LET(", "LAMBDA(")
    # Verify NO employee names anywhere in any sheet
    roster_names = [
        str(r["Fictional Employee Name"]).strip()
        for r in loaded.sources["roster"].tables[""]
        if r.get("Fictional Employee Name")
    ]
    for sname in wb.sheetnames:
        ws = wb[sname]
        for row in ws.iter_rows(values_only=True):
            for cell_val in row:
                if cell_val is None:
                    continue
                txt = str(cell_val)
                for fn in forbidden_funcs:
                    assert fn not in txt, f"Unsupported Excel/Sheets function {fn} in {sname}: {txt}"
                for emp_name in roster_names:
                    assert emp_name not in txt, f"Employee name '{emp_name}' leaked into workbook sheet '{sname}'"

    if recalc["status"] == "RECALCULATED":
        assert recalc["crosscheck_fails"] == 0
    wb.close()
