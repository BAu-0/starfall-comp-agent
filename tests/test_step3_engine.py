"""Step 3 tests: T-BASE, T-TRACE, T-COVER, reconciliations, and Policy Impact (Appendix A)."""

from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path

from starfall.engine import compute_policy_impact, run_engine
from starfall.io import discover_sources, load_sources, verify_input_hashes
from starfall.policies import load_controls, load_policies
from starfall.reconcile import run_reconciliations
from starfall.rules import parse_rules


def _run_baseline(repo_root: Path, originals_dir: Path):
    disc = discover_sources(originals_dir)
    loaded = load_sources(disc)
    policies = load_policies(repo_root / "config" / "policies.yaml")
    controls = load_controls(repo_root / "config" / "controls.yaml")
    rules = parse_rules(loaded)
    res = run_engine(loaded=loaded, rules=rules, policies=policies, controls=controls)
    hashes_ok, _ = verify_input_hashes(loaded)
    rec = run_reconciliations(
        loaded=loaded,
        rules=rules,
        controls=controls,
        engine_result=res,
        hashes_ok=hashes_ok,
        workbook_crosscheck_fails=None,
    )
    return loaded, rules, policies, controls, res, rec


def test_t_base_matches_appendix_a(repo_root: Path, originals_dir: Path) -> None:
    """T-BASE: Totals, envelopes, guardrails, payroll, and reconciliations match Appendix A."""
    ref = json.loads((repo_root / "tests" / "expected" / "reference_values.json").read_text(encoding="utf-8"))
    _loaded, _rules, _policies, _controls, res, rec = _run_baseline(repo_root, originals_dir)

    totals = res["totals"]
    for key, exp_str in ref["totals"].items():
        assert totals[key] == Decimal(exp_str), f"Total mismatch for {key}: got {totals[key]}, expected {exp_str}"

    env_map = {e["scope"]: e for e in res["envelopes"]}
    for scope, exp_e in ref["envelopes"].items():
        got = env_map[scope]
        assert got["envelope_usd"] == Decimal(exp_e["envelope"])
        assert got["forecast_usd"] == Decimal(exp_e["forecast"]), f"Envelope {scope}: {got['forecast_usd']}"
        assert got["variance_usd"] == Decimal(exp_e["variance"])
        assert got["scenario_usd"] == Decimal(exp_e["scenario"])

    ps = res["payroll"]["summary"]
    assert ps["ready"] == ref["payroll"]["ready"]
    assert ps["hold"] == ref["payroll"]["hold"]
    assert ps["rejected"] == ref["payroll"]["rejected"]
    assert ps["ready_usd"] == Decimal(ref["payroll"]["ready_usd"])
    assert ps["hold_usd"] == Decimal(ref["payroll"]["hold_usd"])

    min_clamps = sum(1 for sr in res["salary_ranges"] if sr["min_breached"])
    max_clamps = sum(1 for sr in res["salary_ranges"] if sr["max_breached"])
    assert min_clamps == ref["guardrails"]["min_clamped_count"]
    assert max_clamps == ref["guardrails"]["max_clamped_count"]

    assert rec["banner"] == "ALL CHECKS PASS"
    assert rec["failed_checks"] == []
    assert rec["not_run_checks"] == ["RC-15"]
    assert rec["passed_count"] == 15


def test_t_trace_stf001(repo_root: Path, originals_dir: Path) -> None:
    """T-TRACE: STF001 payout factor, bonus, milestone, and USD incentive."""
    ref = json.loads((repo_root / "tests" / "expected" / "reference_values.json").read_text(encoding="utf-8"))["stf001_trace"]
    _, _, _, _, res, _ = _run_baseline(repo_root, originals_dir)
    stf001 = next(e for e in res["employees"] if e["employee_id"] == "STF001")
    assert f"{stf001['payout_factor']:.3f}" == ref["payout_factor"]
    assert f"{stf001['forecast_bonus_local']:.2f}" == ref["forecast_bonus_local"]
    assert f"{stf001['forecast_milestone_local']:.2f}" == ref["forecast_milestone_local"]
    assert f"{stf001['forecast_incentive_usd']:.2f}" == ref["forecast_incentive_usd"]


def test_t_cover_all_appendix_a5_findings(repo_root: Path, originals_dir: Path) -> None:
    """T-COVER: Every Appendix A.5 finding detected with exact severity and zero OUT false positives."""
    _, _, _, _, res, _ = _run_baseline(repo_root, originals_dir)
    exs = res["exceptions"]

    def find(code: str, severity: str, contains: str = ""):
        return [
            e
            for e in exs
            if e["code"] == code
            and e["severity"] == severity
            and (contains == "" or contains in e["record"] or contains in e["detail"])
        ]

    # 1. STF007 duplicate Blocking x2
    assert len(find("UNQ-EMP-ID", "Blocking", "STF007")) == 2
    # 2. STF014 missing level Blocking
    assert len(find("REQ-LEVEL", "Blocking", "STF014")) == 1
    # 3. STF011 USD in MXN market Blocking
    assert len(find("XFD-CURRENCY", "Blocking", "STF011")) == 1
    # 4. Equity SF-G007 unattributed Blocking
    assert len(find("REF-EQ-AMBIGUOUS", "Blocking", "SF-G007")) == 1
    # 5. Equity SF-G015 vests before hire Blocking
    assert len(find("XFD-VEST-HIRE", "Blocking", "SF-G015")) == 1
    # 6. STF016 leaver Warning
    assert len(find("POL-LEAVER", "Warning", "STF016")) == 1
    # 7. Mexico City / Game Design / P4 percentiles not ascending Warning
    assert len(find("STR-PCT-ORDER", "Warning", "Mexico City|Game Design|P4")) == 1
    # 8. Guardrails Warning x4
    assert len(find("APP-GRD", "Warning")) == 4
    # 9. Moonbound 90-Day Pending Warning
    assert len(find("POL-MS-PENDING", "Warning", "Moonbound")) == 1
    # 10. Equity exact duplicate Warning
    assert len(find("UNQ-EQ-DUP", "Warning", "37")) == 1
    # 11. Grants before hire Warning x5
    assert len(find("XFD-GRANT-HIRE", "Warning")) == 5
    # 12. STF015 proration Info
    assert len(find("APP-PRO", "Info", "STF015")) == 1
    # 13. Overrides STF009 & STF012 Info x2
    assert len(find("APP-OVR", "Info")) == 2
    # 14. Low market confidence Info x6
    assert len(find("DOM-LOW-CONF", "Info")) == 6
    # 15. Milestone ineligibility Info x2
    assert len(find("APP-ELG", "Info")) == 2
    # 16. Mythic Harbor multiplier cap Info
    assert len(find("APP-CAP", "Info", "Mythic Harbor")) == 1
    # 17. STF006 cancelled Info
    assert len(find("APP-EXC", "Info", "SF-G-CXL")) == 1
    # 18. STF016 forfeited Info
    assert len(find("APP-EXC", "Info", "SF-G016")) == 1

    # Zero OUT false positives on baseline
    assert not [e for e in exs if e["family"] == "OUT"]


def test_policy_impact_matches_appendix_a6(repo_root: Path, originals_dir: Path) -> None:
    """Verify Policy Impact alternatives match Appendix A.6."""
    ref = json.loads((repo_root / "tests" / "expected" / "reference_values.json").read_text(encoding="utf-8"))["policy_impact"]
    loaded, rules, policies, controls, res, _ = _run_baseline(repo_root, originals_dir)
    impacts = compute_policy_impact(
        loaded=loaded,
        rules=rules,
        base_policies=policies,
        controls=controls,
        base_result=res,
    )
    by_pair = {f"{r['policy']}:{r['alternative']}": r for r in impacts}
    for key, exp in ref.items():
        got = by_pair[key]
        if "delta_forecast" in exp:
            assert abs(got["delta_forecast_incentive_usd"] - Decimal(exp["delta_forecast"])) <= Decimal("0.01"), f"{key}: {got}"
        if "delta_ready" in exp:
            assert got["delta_ready_lines"] == exp["delta_ready"]
        if "delta_hold" in exp:
            assert got["delta_hold_lines"] == exp["delta_hold"]
        if "alt_equity" in exp:
            assert abs(got["alt_equity_usd"] - Decimal(exp["alt_equity"])) <= Decimal("0.01"), f"{key}: {got}"
        if "delta_tdc" in exp:
            assert abs(got["delta_target_tdc_usd"] - Decimal(exp["delta_tdc"])) <= Decimal("0.01"), f"{key}: {got}"
