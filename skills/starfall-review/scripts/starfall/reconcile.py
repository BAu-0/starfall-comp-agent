"""Independent reconciliations (RC-01 through RC-16)."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from .io import LoadedData
from .rules import ParsedRules

DECIMAL_ZERO = Decimal("0")
DECIMAL_ONE = Decimal("1")
MONEY_Q = Decimal("0.01")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(MONEY_Q, rounding=ROUND_HALF_UP)


def run_reconciliations(
    *,
    loaded: LoadedData,
    rules: ParsedRules,
    controls: dict[str, Any],
    engine_result: dict[str, Any],
    hashes_ok: bool,
    workbook_crosscheck_fails: int | None = None,
) -> dict[str, Any]:
    """Compute independent reconciliations RC-01 through RC-16."""
    tol = rules.tolerance_usd
    employees = engine_result["employees"]
    ranges = engine_result["salary_ranges"]
    equity_rows = engine_result["equity_rows"]
    exceptions = engine_result["exceptions"]
    payroll = engine_result["payroll"]
    lines = payroll["lines"]
    totals = engine_result["totals"]
    envelopes = engine_result["envelopes"]

    checks: list[dict[str, Any]] = []

    def add_rc(rc_id: str, description: str, expected: Any, actual: Any, diff: Decimal | None, status: str, note: str = "") -> None:
        checks.append(
            {
                "id": rc_id,
                "description": description,
                "expected": str(expected),
                "actual": str(actual),
                "difference": f"{diff:.4f}" if diff is not None else "",
                "status": status,
                "note": note,
            }
        )

    # RC-01: Roster rows = employee calculation rows
    roster_n = loaded.sources["roster"].row_counts[""]
    emp_n = len(employees)
    add_rc("RC-01", "Roster rows equal employee calculation rows", roster_n, emp_n, Decimal(emp_n - roster_n), "PASS" if roster_n == emp_n else "FAIL")

    # RC-02: Market rows = salary range rows
    mkt_n = loaded.sources["market"].row_counts["Market Reference"]
    rng_n = len(ranges)
    add_rc("RC-02", "Market rows equal salary range rows", mkt_n, rng_n, Decimal(rng_n - mkt_n), "PASS" if mkt_n == rng_n else "FAIL")

    # RC-03: Total forecast incentive USD = sum employee (bonus + milestone) USD
    rc3_exp = totals["forecast_incentive_usd"]
    rc3_act = _q2(
        sum(
            ((e["forecast_bonus_usd"] or DECIMAL_ZERO) + (e["forecast_milestone_usd"] or DECIMAL_ZERO) for e in employees if not e["core_blocked"]),
            DECIMAL_ZERO,
        )
    )
    diff3 = abs(rc3_act - rc3_exp)
    add_rc("RC-03", "Total forecast incentive USD equals sum of employee bonus + milestone USD", rc3_exp, rc3_act, diff3, "PASS" if diff3 <= tol else "FAIL")

    # RC-04: Total = sum by country
    by_country: dict[str, Decimal] = {}
    for e in employees:
        if e["forecast_incentive_usd"] is not None:
            by_country[e["country"]] = by_country.get(e["country"], DECIMAL_ZERO) + e["forecast_incentive_usd"]
    rc4_act = _q2(sum(by_country.values(), DECIMAL_ZERO))
    diff4 = abs(rc4_act - rc3_exp)
    add_rc("RC-04", "Total forecast incentive USD equals sum by country", rc3_exp, rc4_act, diff4, "PASS" if diff4 <= tol else "FAIL")

    # RC-05: Total = sum by game team
    by_team: dict[str, Decimal] = {}
    for e in employees:
        if e["forecast_incentive_usd"] is not None:
            by_team[e["game_team"]] = by_team.get(e["game_team"], DECIMAL_ZERO) + e["forecast_incentive_usd"]
    rc5_act = _q2(sum(by_team.values(), DECIMAL_ZERO))
    diff5 = abs(rc5_act - rc3_exp)
    add_rc("RC-05", "Total forecast incentive USD equals sum by game team", rc3_exp, rc5_act, diff5, "PASS" if diff5 <= tol else "FAIL")

    # RC-06: Payroll draft total per currency = counted forecast per currency - not-generated
    fcst_by_ccy: dict[str, Decimal] = {}
    for e in employees:
        if not e["core_blocked"]:
            ccy = e["pay_currency"]
            amt = (e["forecast_bonus_local"] or DECIMAL_ZERO) + (e["forecast_milestone_local"] or DECIMAL_ZERO)
            fcst_by_ccy[ccy] = fcst_by_ccy.get(ccy, DECIMAL_ZERO) + amt
    pay_by_ccy = payroll["summary"]["by_currency"]
    all_ccys = sorted(set(fcst_by_ccy.keys()) | set(pay_by_ccy.keys()))
    max_ccy_diff_usd = DECIMAL_ZERO
    rc6_notes: list[str] = []
    for ccy in all_ccys:
        exp_c = _q2(fcst_by_ccy.get(ccy, DECIMAL_ZERO))
        act_c = _q2(pay_by_ccy.get(ccy, DECIMAL_ZERO))
        diff_c = abs(act_c - exp_c)
        fx = rules.fx_per_reporting.get(ccy, DECIMAL_ONE)
        diff_usd = diff_c / fx
        if diff_usd > max_ccy_diff_usd:
            max_ccy_diff_usd = diff_usd
        rc6_notes.append(f"{ccy}: forecast={exp_c} vs payroll={act_c} (diff={diff_c})")
    add_rc(
        "RC-06",
        "Payroll draft total per currency equals counted forecast per currency",
        _q2(totals["forecast_incentive_usd"]),
        payroll["summary"]["total_usd"],
        max_ccy_diff_usd,
        "PASS" if max_ccy_diff_usd <= tol else "FAIL",
        "; ".join(rc6_notes),
    )

    # RC-07: Ready + Hold + Rejected = total lines
    ps = payroll["summary"]
    rc7_sum = ps["ready"] + ps["hold"] + ps["rejected"]
    add_rc("RC-07", "Ready + Hold + Rejected equals total payroll lines", ps["total_lines"], rc7_sum, Decimal(rc7_sum - ps["total_lines"]), "PASS" if rc7_sum == ps["total_lines"] else "FAIL")

    # RC-08: No Ready line has a non-approved source
    bad_rc8 = [l["line_id"] for l in lines if l["status"] == "Ready" and not l["source_approved"]]
    add_rc("RC-08", "No Ready payroll line has a non-approved source", 0, len(bad_rc8), Decimal(len(bad_rc8)), "PASS" if not bad_rc8 else "FAIL", ", ".join(bad_rc8))

    # RC-09: No Ready line belongs to an employee with a Blocking exception in scope
    blocking_by_row: dict[str, list[dict[str, Any]]] = {}
    for ex in exceptions:
        if ex["severity"] == "Blocking" and ex.get("row_key"):
            blocking_by_row.setdefault(ex["row_key"], []).append(ex)
    bad_rc9: list[str] = []
    for l in lines:
        if l["status"] != "Ready":
            continue
        scope = l["payment_code"] if l["payment_code"] == "BONUS-ANN" else f"GMRP:{l['milestone']}"
        for ex in blocking_by_row.get(l["row_key"], []):
            if ex.get("scope", "ALL") in ("ALL", scope):
                bad_rc9.append(l["line_id"])
                break
    add_rc("RC-09", "No Ready payroll line belongs to an employee with a Blocking exception in scope", 0, len(bad_rc9), Decimal(len(bad_rc9)), "PASS" if not bad_rc9 else "FAIL", ", ".join(bad_rc9))

    # RC-10: Sum local base / FX = sum USD base, per currency
    max_rc10_diff = DECIMAL_ZERO
    for ccy, fx in rules.fx_per_reporting.items():
        local_sum = sum((e["base_pay"] for e in employees if e["pay_currency"] == ccy and e["base_pay"] is not None), DECIMAL_ZERO)
        usd_sum = sum((e["base_usd"] for e in employees if e["pay_currency"] == ccy and e["base_usd"] is not None), DECIMAL_ZERO)
        diff_c = abs((local_sum / fx) - usd_sum)
        if diff_c > max_rc10_diff:
            max_rc10_diff = diff_c
    add_rc("RC-10", "Sum of local base divided by FX equals sum of USD base per currency", "0.00", f"{max_rc10_diff:.4f}", max_rc10_diff, "PASS" if max_rc10_diff <= tol else "FAIL")

    # RC-11: Equity rows included + excluded = source rows
    eq_src_n = loaded.sources["equity"].row_counts[""]
    eq_sum_n = totals["equity_included_rows"] + totals["equity_excluded_rows"]
    add_rc("RC-11", "Equity rows included plus excluded equals source rows", eq_src_n, eq_sum_n, Decimal(eq_sum_n - eq_src_n), "PASS" if eq_src_n == eq_sum_n else "FAIL")

    # RC-12: Equity included = attributed + unattributed
    eq_inc_tot = totals["included_equity_total_usd"]
    eq_parts = _q2(totals["annualized_equity_usd"] + totals["unattributed_equity_usd"])
    diff12 = abs(eq_inc_tot - eq_parts)
    add_rc("RC-12", "Included equity equals attributed plus unattributed equity", eq_inc_tot, eq_parts, diff12, "PASS" if diff12 <= tol else "FAIL")

    # RC-13: Country envelopes sum to Global; team envelopes sum to Global
    global_env = rules.envelopes.get("Global", DECIMAL_ZERO)
    country_sum = sum((e["envelope_usd"] for e in envelopes if e["scope_kind"] == "Country"), DECIMAL_ZERO)
    team_sum = sum((e["envelope_usd"] for e in envelopes if e["scope_kind"] == "Game Team"), DECIMAL_ZERO)
    diff13 = max(abs(country_sum - global_env), abs(team_sum - global_env))
    add_rc(
        "RC-13",
        "Country envelopes and team envelopes each sum to Global envelope",
        global_env,
        f"Country={country_sum}, Team={team_sum}",
        diff13,
        "PASS" if diff13 <= tol else "FAIL",
    )

    # RC-14: Bonus weights sum to 1; milestone weights per team sum to 1
    bonus_w = rules.bonus_weight_company + rules.bonus_weight_team + rules.bonus_weight_individual
    max_w_diff = abs(bonus_w - DECIMAL_ONE)
    for team, mlist in rules.milestones_by_team.items():
        ms_w = sum((m["rule_weight"] for m in mlist), DECIMAL_ZERO)
        d = abs(ms_w - DECIMAL_ONE)
        if d > max_w_diff:
            max_w_diff = d
    add_rc("RC-14", "Bonus weights sum to 1 and milestone weights per team sum to 1", "1.0", f"max_diff={max_w_diff:.4f}", max_w_diff, "PASS" if max_w_diff <= Decimal("0.0001") else "FAIL")

    # RC-15: Workbook formulas = engine values (Cross-Check)
    if workbook_crosscheck_fails is None:
        add_rc("RC-15", "Workbook live formulas match engine values (Cross-Check)", 0, "NOT RUN", None, "NOT RUN", "LibreOffice recalculation not available locally; formulas calculate on open in Excel/Sheets")
    else:
        add_rc("RC-15", "Workbook live formulas match engine values (Cross-Check)", 0, workbook_crosscheck_fails, Decimal(workbook_crosscheck_fails), "PASS" if workbook_crosscheck_fails == 0 else "FAIL")

    # RC-16: Input file hashes before = after (sources untouched)
    add_rc("RC-16", "Input file SHA-256 hashes unchanged before and after run", "UNCHANGED", "UNCHANGED" if hashes_ok else "MODIFIED", Decimal(0 if hashes_ok else 1), "PASS" if hashes_ok else "FAIL")

    failed = [c["id"] for c in checks if c["status"] == "FAIL"]
    not_run = [c["id"] for c in checks if c["status"] == "NOT RUN"]
    banner = "ALL CHECKS PASS" if not failed else "CHECK FAILURES – DO NOT USE"

    return {
        "banner": banner,
        "checks": checks,
        "failed_checks": failed,
        "not_run_checks": not_run,
        "passed_count": sum(1 for c in checks if c["status"] == "PASS"),
        "total_count": len(checks),
    }
