"""Deterministic compensation calculation engine (ranges, employees, milestones, equity, envelopes)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from . import StopError
from .checks import run_checks
from .io import LoadedData, normalize_blank, parse_date, parse_decimal, parse_percent
from .payroll import build_payroll_draft
from .policies import CANONICAL_POLICIES, PolicyConfig
from .rules import ParsedRules

DECIMAL_ZERO = Decimal("0")
DECIMAL_ONE = Decimal("1")
MONEY_Q = Decimal("0.01")
YEAR_DAYS_GRANT = Decimal("365.25")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(MONEY_Q, rounding=ROUND_HALF_UP)


def _round_to_increment(val: Decimal, inc: Decimal) -> Decimal:
    return (val / inc).quantize(DECIMAL_ONE, rounding=ROUND_HALF_UP) * inc


def _build_salary_ranges(
    loaded: LoadedData,
    rules: ParsedRules,
    policies: PolicyConfig,
) -> list[dict[str, Any]]:
    p4 = policies.get("P4_range_guardrail")
    rows = loaded.sources["market"].tables["Market Reference"]
    ranges: list[dict[str, Any]] = []

    for idx, row in enumerate(rows, start=2):
        market = str(normalize_blank(row.get("Market")) or "")
        family = str(normalize_blank(row.get("Job Family")) or "")
        level = str(normalize_blank(row.get("Level")) or "")
        ccy = str(normalize_blank(row.get("Currency")) or "")
        sample_size, _ = parse_decimal(row.get("Sample Size"))
        confidence = str(normalize_blank(row.get("Data Confidence")) or "")
        eff_dt, _ = parse_date(row.get("Effective Date"))

        pcts: dict[str, Decimal | None] = {}
        for col in ("P25", "P50", "P60", "P75", "P90"):
            val, _ = parse_decimal(row.get(col))
            pcts[col] = val

        pct_order_ok = all(
            pcts[a] is not None and pcts[b] is not None and pcts[a] <= pcts[b]
            for a, b in (("P25", "P50"), ("P50", "P60"), ("P60", "P75"), ("P75", "P90"))
        )

        mid_pct_name = rules.midpoint_pct.get(family)
        factors = rules.range_factors.get(level)
        missing_family_rule = mid_pct_name is None
        missing_level_factor = factors is None

        if ccy and ccy not in rules.rounding_increment:
            raise StopError(
                f"STOP: no Rounding rule found for currency '{ccy}' in CEO Direction.",
                code="STOP_MISSING_RULE",
            )
        inc = rules.rounding_increment.get(ccy)

        raw_mid = pcts.get(mid_pct_name) if mid_pct_name else None
        mid = _round_to_increment(raw_mid, inc) if (raw_mid is not None and inc is not None) else None

        fmin = factors[0] if factors else None
        fmid = factors[1] if factors else None
        fmax = factors[2] if factors else None
        formula_min = (mid * fmin) if (mid is not None and fmin is not None) else None
        formula_max = (mid * fmax) if (mid is not None and fmax is not None) else None

        floor = pcts.get(rules.guardrail_min_pct)
        ceiling = pcts.get(rules.guardrail_max_pct)
        min_breached = bool(formula_min is not None and floor is not None and formula_min < floor)
        max_breached = bool(formula_max is not None and ceiling is not None and formula_max > ceiling)

        if p4 == "CLAMP":
            final_min = max(formula_min, floor) if (formula_min is not None and floor is not None) else formula_min
            final_max = min(formula_max, ceiling) if (formula_max is not None and ceiling is not None) else formula_max
        else:
            final_min = formula_min
            final_max = formula_max

        notes: list[str] = []
        if min_breached:
            notes.append(f"Min raised to {rules.guardrail_min_pct}" if p4 == "CLAMP" else f"Min below {rules.guardrail_min_pct} (flagged)")
        if max_breached:
            notes.append(f"Max capped at {rules.guardrail_max_pct}" if p4 == "CLAMP" else f"Max above {rules.guardrail_max_pct} (flagged)")

        spread = (
            (final_max - final_min) / final_min
            if (final_min is not None and final_max is not None and final_min > 0)
            else None
        )

        ranges.append(
            {
                "tab_row": idx,
                "source_row": row["_source_row"],
                "range_key": f"{market}|{family}|{level}",
                "market": market,
                "job_family": family,
                "level": level,
                "currency": ccy,
                "p25": pcts["P25"],
                "p50": pcts["P50"],
                "p60": pcts["P60"],
                "p75": pcts["P75"],
                "p90": pcts["P90"],
                "sample_size": int(sample_size) if sample_size is not None else None,
                "data_confidence": confidence,
                "effective_date": eff_dt,
                "midpoint_pct": mid_pct_name or "",
                "raw_midpoint": raw_mid,
                "rounding_increment": inc,
                "midpoint": mid,
                "min_factor": fmin,
                "mid_factor": fmid,
                "max_factor": fmax,
                "formula_min": formula_min,
                "formula_max": formula_max,
                "final_min": final_min,
                "final_max": final_max,
                "min_breached": min_breached,
                "max_breached": max_breached,
                "guardrail_note": "; ".join(notes),
                "spread": spread,
                "percentile_order_ok": pct_order_ok,
                "low_confidence": confidence == "Low",
                "missing_family_rule": missing_family_rule,
                "missing_level_factor": missing_level_factor,
            }
        )

    return ranges


def _compute_proration(
    hire_date: date | None,
    term_date: date | None,
    plan_start: date,
    plan_end: date,
    method: str,
) -> tuple[date | None, date | None, Decimal | None]:
    if hire_date is None:
        return None, None, None
    if term_date is not None and term_date < hire_date:
        return max(hire_date, plan_start), term_date, DECIMAL_ZERO
    elig_start = max(hire_date, plan_start)
    elig_end = min(term_date or plan_end, plan_end)
    if elig_end < elig_start:
        return elig_start, elig_end, DECIMAL_ZERO
    if method == "DAILY":
        elig_days = Decimal((elig_end - elig_start).days + 1)
        plan_days = Decimal((plan_end - plan_start).days + 1)
        return elig_start, elig_end, elig_days / plan_days
    if method == "MONTHLY":
        months = (elig_end.year - elig_start.year) * 12 + (elig_end.month - elig_start.month) + 1
        return elig_start, elig_end, Decimal(months) / Decimal("12")
    # NONE
    return elig_start, elig_end, DECIMAL_ONE


def _evaluate_equity(
    loaded: LoadedData,
    rules: ParsedRules,
    policies: PolicyConfig,
    roster_by_id: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    p6 = policies.get("P6_equity_annualization")
    raw_rows = loaded.sources["equity"].tables[""]
    seen_signatures: set[tuple[tuple[str, Any], ...]] = set()
    equity_rows: list[dict[str, Any]] = []

    # First pass: parse rows and collect grant-level last vesting dates for GRANT_VALUE_OVER_YEARS.
    grant_last_vest: dict[str, date] = {}
    parsed_temp: list[dict[str, Any]] = []

    for idx, row in enumerate(raw_rows, start=2):
        sig = tuple((k, row[k]) for k in sorted(row.keys()) if k != "_source_row")
        is_exact_dup = sig in seen_signatures
        seen_signatures.add(sig)

        emp_id = str(normalize_blank(row.get("Employee ID")) or "")
        grant_id = str(normalize_blank(row.get("Grant ID")) or "")
        gdate, gerr = parse_date(row.get("Grant Date"))
        vdate, verr = parse_date(row.get("Vesting Date"))
        units, uerr = parse_decimal(row.get("Units"))
        uval, uverr = parse_decimal(row.get("Fictional Unit Value"))
        status = str(normalize_blank(row.get("Vesting Status")) or "")
        cdate, cerr = parse_date(row.get("Cancellation Date"))
        rep_ccy = str(normalize_blank(row.get("Reporting Currency")) or "")

        if not is_exact_dup and grant_id and vdate is not None:
            if grant_id not in grant_last_vest or vdate > grant_last_vest[grant_id]:
                grant_last_vest[grant_id] = vdate

        parsed_temp.append(
            {
                "tab_row": idx,
                "source_row": row["_source_row"],
                "is_exact_duplicate": is_exact_dup,
                "employee_id": emp_id,
                "grant_id": grant_id,
                "grant_date": gdate,
                "grant_date_error": gerr,
                "vesting_date": vdate,
                "vesting_date_error": verr,
                "units": units,
                "units_error": uerr,
                "unit_value": uval,
                "unit_value_error": uverr,
                "vesting_status": status,
                "cancellation_date": cdate,
                "cancellation_date_error": cerr,
                "reporting_currency": rep_ccy,
                "value_usd": (units * uval) if (units is not None and uval is not None) else None,
            }
        )

    # Second pass: apply exact 11-rule first-match inclusion logic (§9.3).
    for item in parsed_temp:
        include = False
        reason = ""
        attributed_row_key: str | None = None
        matched_row_key: str | None = None
        hire_date: date | None = None
        grant_before_hire = False

        peers = roster_by_id.get(item["employee_id"], [])
        if len(peers) == 1:
            matched_row_key = peers[0]["row_key"]
            hire_date = peers[0]["hire_date"]
            if item["grant_date"] is not None and hire_date is not None and item["grant_date"] < hire_date:
                grant_before_hire = True

        # Rule 1: Exact duplicate
        if item["is_exact_duplicate"]:
            include, reason = False, "Exact duplicate"
        # Rule 2: Units or unit value missing or <= 0
        elif (
            item["units_error"]
            or item["unit_value_error"]
            or item["units"] is None
            or item["unit_value"] is None
            or item["units"] <= 0
            or item["unit_value"] <= 0
        ):
            include, reason = False, "Invalid units or value"
        # Rule 3: Reporting Currency != reporting currency
        elif item["reporting_currency"] != rules.reporting_currency:
            include, reason = False, "Currency mismatch"
        # Rule 4: Cancelled
        elif item["vesting_status"] == "Cancelled" or (
            item["cancellation_date"] is not None
            and item["vesting_date"] is not None
            and item["cancellation_date"] <= item["vesting_date"]
        ):
            include, reason = False, "Cancelled"
        # Rule 5: Unknown status
        elif item["vesting_status"] not in ("Scheduled", "Vested", "Cancelled"):
            include, reason = False, "Policy gap"
        # Rule 6: P6 = PLAN_YEAR_VESTING and vesting date outside plan year
        elif p6 == "PLAN_YEAR_VESTING" and (
            item["vesting_date"] is None
            or not (rules.plan_year_start <= item["vesting_date"] <= rules.plan_year_end)
        ):
            include, reason = False, "Outside plan year"
        # Rule 7: Employee ID not in roster
        elif len(peers) == 0:
            include, reason = False, "Not in roster"
        # Rule 8: Employee ID appears on more than one roster row -> unattributed
        elif len(peers) > 1:
            include, reason, attributed_row_key = True, "Ambiguous ID", None
        else:
            peer = peers[0]
            # Rule 9: Vesting before hire
            if item["vesting_date"] is not None and peer["hire_date"] is not None and item["vesting_date"] < peer["hire_date"]:
                include, reason = False, "Vesting before hire"
            # Rule 10: Vesting after termination
            elif item["vesting_date"] is not None and peer["term_date"] is not None and item["vesting_date"] > peer["term_date"]:
                include, reason = False, "Forfeited after termination"
            # Rule 11: Include & attribute
            else:
                include, reason, attributed_row_key = True, "Included", peer["row_key"]

        val_usd = item["value_usd"] or DECIMAL_ZERO
        if not include:
            annualized_usd = DECIMAL_ZERO
        elif p6 == "PLAN_YEAR_VESTING":
            annualized_usd = val_usd
        else:
            last_vd = grant_last_vest.get(item["grant_id"])
            if item["grant_date"] is not None and last_vd is not None and last_vd > item["grant_date"]:
                years = Decimal((last_vd - item["grant_date"]).days) / YEAR_DAYS_GRANT
                annualized_usd = val_usd / years
            else:
                annualized_usd = val_usd

        item["include"] = include
        item["reason"] = reason
        item["attributed_row_key"] = attributed_row_key
        item["matched_row_key"] = matched_row_key
        item["hire_date"] = hire_date
        item["grant_before_hire"] = grant_before_hire
        item["annualized_usd"] = annualized_usd
        equity_rows.append(item)

    return equity_rows


def run_engine(
    *,
    loaded: LoadedData,
    rules: ParsedRules,
    policies: PolicyConfig,
    controls: dict[str, Any],
    excluded_row_keys: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run the full deterministic compensation engine and return structured results."""
    salary_ranges = _build_salary_ranges(loaded, rules, policies)
    range_by_key = {sr["range_key"]: sr for sr in salary_ranges}

    market_lookup = {
        (m["country"], m["city"]): (m["market"], m["currency"])
        for m in controls["market_mapping"]
    }

    p1 = policies.get("P1_leaver_eligibility")
    p2 = policies.get("P2_proration_method")
    p3 = policies.get("P3_pending_in_forecast")

    # Parse roster rows (NEVER copy employee name into output dicts).
    roster_rows = loaded.sources["roster"].tables[""]
    employees: list[dict[str, Any]] = []
    roster_by_id: dict[str, list[dict[str, Any]]] = {}

    for idx, row in enumerate(roster_rows, start=2):
        src_row = row["_source_row"]
        rk = f"R{src_row}"
        emp_id = str(normalize_blank(row.get("Employee ID")) or "")
        country = str(normalize_blank(row.get("Country")) or "")
        city = str(normalize_blank(row.get("City")) or "")
        team = str(normalize_blank(row.get("Game Team")) or "")
        family = str(normalize_blank(row.get("Job Family")) or "")
        level = str(normalize_blank(row.get("Compensation Level")) or "")
        role_type = str(normalize_blank(row.get("Role Type")) or "")
        hire_dt, hire_err = parse_date(row.get("Hire Date"))
        term_dt, term_err = parse_date(row.get("Termination Date"))
        wstatus = str(normalize_blank(row.get("Worker Status")) or "")
        fte, fte_err = parse_decimal(row.get("FTE"))
        pay_freq = str(normalize_blank(row.get("Pay Frequency")) or "")
        base_pay, base_err = parse_decimal(row.get("Base Pay"))
        pay_ccy = str(normalize_blank(row.get("Currency")) or "")
        bonus_plan = str(normalize_blank(row.get("Bonus Plan")) or "")

        ovr_raw = row.get("Bonus Target Override")
        ovr_pct, ovr_err = parse_percent(ovr_raw)
        if ovr_err is None and ovr_pct is not None and (ovr_pct < DECIMAL_ZERO or ovr_pct > DECIMAL_ONE):
            ovr_err = f"Override {ovr_pct} outside [0, 1]"
            ovr_pct = None

        emp_stub = {
            "tab_row": idx,
            "source_row": src_row,
            "row_key": rk,
            "employee_id": emp_id,
            "country": country,
            "city": city,
            "game_team": team,
            "job_family": family,
            "level": level,
            "role_type": role_type,
            "hire_date": hire_dt,
            "hire_date_error": hire_err,
            "term_date": term_dt,
            "term_date_error": term_err,
            "worker_status": wstatus,
            "fte": fte,
            "fte_error": fte_err,
            "pay_frequency": pay_freq,
            "base_pay": base_pay,
            "base_pay_error": base_err,
            "pay_currency": pay_ccy,
            "bonus_plan": bonus_plan,
            "override_raw": ovr_raw,
            "override_pct": ovr_pct,
            "override_error": ovr_err,
        }
        employees.append(emp_stub)
        if emp_id:
            roster_by_id.setdefault(emp_id, []).append(emp_stub)

    # Evaluate equity (requires roster_by_id).
    equity_rows = _evaluate_equity(loaded, rules, policies, roster_by_id)
    equity_by_row: dict[str, Decimal] = {}
    unattributed_equity_usd = DECIMAL_ZERO
    for eq in equity_rows:
        if eq["include"]:
            if eq["attributed_row_key"]:
                equity_by_row[eq["attributed_row_key"]] = (
                    equity_by_row.get(eq["attributed_row_key"], DECIMAL_ZERO) + eq["annualized_usd"]
                )
            else:
                unattributed_equity_usd += eq["annualized_usd"]

    # Complete per-employee and per-milestone calculations.
    milestone_lines: list[dict[str, Any]] = []
    ms_detail_idx = 2

    comp_factor_row = rules.company_factor
    comp_factor = comp_factor_row["factor"]
    comp_approved = comp_factor_row["approval_status"] == rules.bonus_approval_status

    for emp in employees:
        rk = emp["row_key"]
        emp_id = emp["employee_id"]
        country = emp["country"]
        city = emp["city"]
        team = emp["game_team"]
        family = emp["job_family"]
        level = emp["level"]
        base_pay = emp["base_pay"]
        pay_ccy = emp["pay_currency"]

        mapped = market_lookup.get((country, city))
        market = mapped[0] if mapped else None
        market_ccy = mapped[1] if mapped else None
        range_key = f"{market}|{family}|{level}" if (market and family and level) else ""
        sr = range_by_key.get(range_key) if range_key else None

        if sr and market_ccy and pay_ccy == market_ccy and base_pay is not None and sr["midpoint"] is not None:
            compa = base_pay / sr["midpoint"]
            denom = (sr["final_max"] - sr["final_min"]) if (sr["final_max"] is not None and sr["final_min"] is not None) else None
            penetration = (base_pay - sr["final_min"]) / denom if (denom and denom > 0) else None
            if base_pay < sr["final_min"]:
                range_status = "Below"
            elif base_pay > sr["final_max"]:
                range_status = "Above"
            else:
                range_status = "Within"
        elif market_ccy and pay_ccy and pay_ccy != market_ccy:
            compa, penetration, range_status = None, None, "Not calculated (currency)"
        else:
            compa, penetration, range_status = None, None, "Not calculated"

        fx_rate = rules.fx_per_reporting.get(pay_ccy)
        base_usd = (base_pay / fx_rate) if (base_pay is not None and fx_rate is not None) else None

        # Determine leaver status (terminated before payment date / on or before plan end).
        is_leaver = bool(emp["term_date"] is not None and emp["term_date"] <= rules.plan_year_end)
        elig_start, elig_end, proration = _compute_proration(
            emp["hire_date"], emp["term_date"], rules.plan_year_start, rules.plan_year_end, p2
        )

        # Bonus target %
        if emp["override_error"]:
            bonus_target_pct = None
        elif emp["override_pct"] is not None:
            bonus_target_pct = emp["override_pct"]
        else:
            bonus_target_pct = rules.bonus_target_by_level.get(level) if level else None

        # Factors
        team_row = rules.team_factors.get(team)
        indiv_rows = rules.individual_factors.get(emp_id, [])
        indiv_row = indiv_rows[0] if len(indiv_rows) == 1 else None

        missing_team_factor = team_row is None or team_row["factor"] is None
        missing_indiv_factor = indiv_row is None or indiv_row["factor"] is None

        team_factor = team_row["factor"] if (team_row and team_row["factor"] is not None) else None
        indiv_factor = indiv_row["factor"] if (indiv_row and indiv_row["factor"] is not None) else None

        unapproved_reasons: list[str] = []
        if not comp_approved:
            unapproved_reasons.append(f"Company factor status '{comp_factor_row['approval_status']}'")
        if team_row and team_row["approval_status"] != rules.bonus_approval_status:
            unapproved_reasons.append(f"Team factor status '{team_row['approval_status']}'")
        if indiv_row and indiv_row["approval_status"] != rules.bonus_approval_status:
            unapproved_reasons.append(f"Individual factor status '{indiv_row['approval_status']}'")

        if comp_factor is not None and team_factor is not None and indiv_factor is not None:
            raw_pf = (
                rules.bonus_weight_company * comp_factor
                + rules.bonus_weight_team * team_factor
                + rules.bonus_weight_individual * indiv_factor
            )
            payout_factor = min(max(raw_pf, rules.bonus_min_factor), rules.bonus_max_factor)
        else:
            payout_factor = None

        # Level-missing / core blockers check for Target Total Cash
        core_blocked = (
            not emp_id
            or not level
            or level not in rules.valid_levels
            or base_pay is None
            or base_pay <= 0
            or fx_rate is None
            or emp["override_error"] is not None
            or proration is None
            or bonus_target_pct is None
            or payout_factor is None
        )

        # Milestones for this employee's team
        team_ms_rows = rules.milestones_by_team.get(team, [])
        missing_team_milestones = len(team_ms_rows) == 0
        ms_target_pct = rules.milestone_target_by_level.get(level) if level else None

        emp_target_ms_local = DECIMAL_ZERO
        emp_forecast_ms_local = DECIMAL_ZERO
        emp_provisional_ms_usd = DECIMAL_ZERO

        for m in team_ms_rows:
            mdate = m["measurement_date"]
            mult = m["multiplier"]
            capped = min(mult, rules.milestone_max_achievement) if mult is not None else None
            if emp["hire_date"] is not None and mdate is not None:
                svc_days = (mdate - emp["hire_date"]).days
                active_on_date = (emp["hire_date"] <= mdate) and (emp["term_date"] is None or emp["term_date"] >= mdate)
                eligible = (svc_days >= rules.milestone_service_days) and (active_on_date or not rules.milestone_active_required)
            else:
                svc_days = None
                active_on_date = False
                eligible = False

            is_approved = m["approval_status"] == rules.bonus_approval_status
            if is_approved:
                counted = 1
            elif m["approval_status"] == "Pending" and p3 == "INCLUDE_PROVISIONAL":
                counted = 1
            else:
                counted = 0
            provisional = (not is_approved) and (counted == 1)

            if eligible and not core_blocked and ms_target_pct is not None and base_pay is not None:
                t_line = base_pay * ms_target_pct * m["rule_weight"]
                if counted == 1 and capped is not None:
                    f_line = DECIMAL_ZERO if (is_leaver and p1 == "FORFEIT") else (t_line * capped)
                else:
                    f_line = DECIMAL_ZERO
            else:
                t_line = DECIMAL_ZERO
                f_line = DECIMAL_ZERO

            f_line_usd = (f_line / fx_rate) if (fx_rate is not None) else None
            t_line_usd = (t_line / fx_rate) if (fx_rate is not None) else None

            if not core_blocked:
                emp_target_ms_local += t_line
                emp_forecast_ms_local += f_line
                if provisional and f_line_usd is not None:
                    emp_provisional_ms_usd += f_line_usd

            not_gen_reason = ""
            if not eligible:
                not_gen_reason = "Not eligible (service or active employment requirement)"
            elif counted == 0:
                not_gen_reason = f"Not counted (status={m['approval_status']}, P3={p3})"
            elif is_leaver and p1 == "FORFEIT":
                not_gen_reason = "Forfeited under policy P1=FORFEIT"
            elif f_line == DECIMAL_ZERO:
                not_gen_reason = "Zero milestone amount"

            milestone_lines.append(
                {
                    "detail_row_index": ms_detail_idx,
                    "row_key": rk,
                    "employee_id": emp_id,
                    "game_team": team,
                    "milestone": m["milestone"],
                    "base_pay": base_pay,
                    "level": level,
                    "milestone_pct": ms_target_pct,
                    "weight": m["rule_weight"],
                    "measurement_date": mdate,
                    "multiplier": mult,
                    "capped_multiplier": capped,
                    "approval_status": m["approval_status"],
                    "is_approved": is_approved,
                    "service_days": svc_days,
                    "active_on_date": active_on_date,
                    "eligible": eligible,
                    "counted": counted,
                    "provisional": provisional,
                    "target_local": t_line,
                    "forecast_local": f_line,
                    "target_usd": t_line_usd,
                    "forecast_usd": f_line_usd,
                    "pay_currency": pay_ccy,
                    "source_row": m["source_row"],
                    "not_generated_reason": not_gen_reason,
                }
            )
            ms_detail_idx += 1

        if core_blocked:
            target_bonus_local = None
            forecast_bonus_local = None
            target_bonus_usd = None
            forecast_bonus_usd = None
            target_ms_local = None
            forecast_ms_local = None
            target_ms_usd = None
            forecast_ms_usd = None
            target_tc_local = None
            target_tc_usd = None
            forecast_tc_local = None
            forecast_tc_usd = None
            target_tdc_usd = None
            forecast_inc_usd = None
        else:
            assert base_pay is not None and bonus_target_pct is not None and proration is not None and payout_factor is not None and fx_rate is not None
            target_bonus_local = base_pay * bonus_target_pct * proration
            forecast_bonus_local = DECIMAL_ZERO if (is_leaver and p1 == "FORFEIT") else (target_bonus_local * payout_factor)
            target_bonus_usd = target_bonus_local / fx_rate
            forecast_bonus_usd = forecast_bonus_local / fx_rate
            target_ms_local = emp_target_ms_local
            forecast_ms_local = emp_forecast_ms_local
            target_ms_usd = target_ms_local / fx_rate
            forecast_ms_usd = forecast_ms_local / fx_rate
            target_tc_local = base_pay + target_bonus_local + target_ms_local
            target_tc_usd = target_tc_local / fx_rate
            forecast_tc_local = base_pay + forecast_bonus_local + forecast_ms_local
            forecast_tc_usd = forecast_tc_local / fx_rate
            ann_eq_usd = equity_by_row.get(rk, DECIMAL_ZERO)
            target_tdc_usd = target_tc_usd + ann_eq_usd
            forecast_inc_usd = forecast_bonus_usd + forecast_ms_usd

        ann_eq_val = equity_by_row.get(rk, DECIMAL_ZERO)

        emp.update(
            {
                "market": market,
                "market_currency": market_ccy,
                "range_key": range_key,
                "range_min": sr["final_min"] if sr else None,
                "range_mid": sr["midpoint"] if sr else None,
                "range_max": sr["final_max"] if sr else None,
                "compa_ratio": compa,
                "penetration": penetration,
                "range_status": range_status,
                "fx_rate": fx_rate,
                "base_usd": base_usd,
                "is_leaver": is_leaver,
                "elig_start": elig_start,
                "elig_end": elig_end,
                "proration": proration,
                "bonus_target_pct": bonus_target_pct,
                "company_factor": comp_factor,
                "team_factor": team_factor,
                "individual_factor": indiv_factor,
                "payout_factor": payout_factor,
                "bonus_factors_approved": len(unapproved_reasons) == 0,
                "bonus_unapproved_reason": "; ".join(unapproved_reasons),
                "missing_team_factor": missing_team_factor,
                "missing_individual_factor": missing_indiv_factor,
                "missing_team_milestones": missing_team_milestones,
                "target_bonus_local": target_bonus_local,
                "forecast_bonus_local": forecast_bonus_local,
                "target_bonus_usd": target_bonus_usd,
                "forecast_bonus_usd": forecast_bonus_usd,
                "target_milestone_local": target_ms_local,
                "forecast_milestone_local": forecast_ms_local,
                "target_milestone_usd": target_ms_usd,
                "forecast_milestone_usd": forecast_ms_usd,
                "annualized_equity_usd": ann_eq_val,
                "target_total_cash_local": target_tc_local,
                "target_total_cash_usd": target_tc_usd,
                "forecast_total_cash_local": forecast_tc_local,
                "forecast_total_cash_usd": forecast_tc_usd,
                "target_tdc_usd": target_tdc_usd,
                "forecast_incentive_usd": forecast_inc_usd,
                "provisional_milestone_usd": emp_provisional_ms_usd,
                "core_blocked": core_blocked,
                "calc_status": "Blocked" if core_blocked else "Calculated",
                "exception_ids": [],
            }
        )

    # Run all generic 9-family data-quality checks.
    exceptions = run_checks(
        loaded=loaded,
        rules=rules,
        policies=policies,
        controls=controls,
        salary_ranges=salary_ranges,
        employees=employees,
        milestone_lines=milestone_lines,
        equity_rows=equity_rows,
    )

    # Attach exception IDs & finalize Calc Status (Blocked / Provisional / Calculated).
    exs_by_row: dict[str, list[dict[str, Any]]] = {}
    for ex in exceptions:
        if ex.get("row_key"):
            exs_by_row.setdefault(ex["row_key"], []).append(ex)

    for emp in employees:
        row_exs = exs_by_row.get(emp["row_key"], [])
        emp["exception_ids"] = [e["exception_id"] for e in row_exs]
        if emp["core_blocked"]:
            emp["calc_status"] = "Blocked"
        else:
            has_blocking_payroll = any(
                e["severity"] == "Blocking" and e["blocks_payroll"] for e in row_exs
            )
            if has_blocking_payroll or (emp["is_leaver"] and p1 == "HOLD"):
                emp["calc_status"] = "Provisional"
            else:
                emp["calc_status"] = "Calculated"

    # Build payroll draft.
    payroll_result = build_payroll_draft(
        employees=employees,
        milestone_lines=milestone_lines,
        exceptions=exceptions,
        rules=rules,
        policies=policies,
        controls=controls,
        excluded_row_keys=excluded_row_keys,
    )

    # Totals & Envelopes
    totals = _compute_totals(employees, equity_rows, unattributed_equity_usd)
    envelopes = _compute_envelopes(employees, rules, controls)

    return {
        "salary_ranges": salary_ranges,
        "employees": employees,
        "milestone_lines": milestone_lines,
        "equity_rows": equity_rows,
        "exceptions": exceptions,
        "payroll": payroll_result,
        "totals": totals,
        "envelopes": envelopes,
    }


def _compute_totals(
    employees: list[dict[str, Any]],
    equity_rows: list[dict[str, Any]],
    unattributed_equity_usd: Decimal,
) -> dict[str, Any]:
    base_usd = sum((e["base_usd"] for e in employees if e["base_usd"] is not None), DECIMAL_ZERO)
    t_bonus = sum((e["target_bonus_usd"] for e in employees if e["target_bonus_usd"] is not None), DECIMAL_ZERO)
    f_bonus = sum((e["forecast_bonus_usd"] for e in employees if e["forecast_bonus_usd"] is not None), DECIMAL_ZERO)
    t_ms = sum((e["target_milestone_usd"] for e in employees if e["target_milestone_usd"] is not None), DECIMAL_ZERO)
    f_ms = sum((e["forecast_milestone_usd"] for e in employees if e["forecast_milestone_usd"] is not None), DECIMAL_ZERO)
    f_inc = sum((e["forecast_incentive_usd"] for e in employees if e["forecast_incentive_usd"] is not None), DECIMAL_ZERO)
    prov_inc = sum(
        (e["forecast_incentive_usd"] for e in employees if e["calc_status"] == "Provisional" and e["forecast_incentive_usd"] is not None),
        DECIMAL_ZERO,
    )
    ann_eq = sum((e["annualized_equity_usd"] for e in employees), DECIMAL_ZERO)
    t_tdc = sum((e["target_tdc_usd"] for e in employees if e["target_tdc_usd"] is not None), DECIMAL_ZERO)

    calc_counts = {"Calculated": 0, "Provisional": 0, "Blocked": 0}
    range_counts = {"Below": 0, "Within": 0, "Above": 0, "Not calculated": 0}
    for e in employees:
        calc_counts[e["calc_status"]] = calc_counts.get(e["calc_status"], 0) + 1
        rs = e["range_status"]
        if rs in ("Below", "Within", "Above"):
            range_counts[rs] += 1
        else:
            range_counts["Not calculated"] += 1

    eq_included_count = sum(1 for eq in equity_rows if eq["include"])
    eq_excluded_count = len(equity_rows) - eq_included_count
    eq_included_total = sum((eq["annualized_usd"] for eq in equity_rows if eq["include"]), DECIMAL_ZERO)

    return {
        "headcount": len(employees),
        "calculated": calc_counts["Calculated"],
        "provisional": calc_counts["Provisional"],
        "blocked": calc_counts["Blocked"],
        "base_pay_usd": _q2(base_usd),
        "target_bonus_usd": _q2(t_bonus),
        "forecast_bonus_usd": _q2(f_bonus),
        "target_milestone_usd": _q2(t_ms),
        "forecast_milestone_usd": _q2(f_ms),
        "forecast_incentive_usd": _q2(f_inc),
        "forecast_incentive_usd_raw": f_inc,
        "provisional_incentive_usd": _q2(prov_inc),
        "annualized_equity_usd": _q2(ann_eq),
        "annualized_equity_usd_raw": ann_eq,
        "unattributed_equity_usd": _q2(unattributed_equity_usd),
        "included_equity_total_usd": _q2(eq_included_total),
        "equity_included_rows": eq_included_count,
        "equity_excluded_rows": eq_excluded_count,
        "target_tdc_usd": _q2(t_tdc),
        "target_tdc_usd_raw": t_tdc,
        "range_status_counts": range_counts,
    }


def _compute_envelopes(
    employees: list[dict[str, Any]],
    rules: ParsedRules,
    controls: dict[str, Any],
) -> list[dict[str, Any]]:
    known_countries = {m["country"] for m in controls["market_mapping"]}
    cut = rules.scenario_cut
    results: list[dict[str, Any]] = []

    for scope, env_usd in rules.envelopes.items():
        if scope == "Global":
            fcst = sum((e["forecast_incentive_usd"] for e in employees if e["forecast_incentive_usd"] is not None), DECIMAL_ZERO)
            scope_kind = "Global"
        elif scope in known_countries:
            fcst = sum(
                (e["forecast_incentive_usd"] for e in employees if e["country"] == scope and e["forecast_incentive_usd"] is not None),
                DECIMAL_ZERO,
            )
            scope_kind = "Country"
        else:
            fcst = sum(
                (e["forecast_incentive_usd"] for e in employees if e["game_team"] == scope and e["forecast_incentive_usd"] is not None),
                DECIMAL_ZERO,
            )
            scope_kind = "Game Team"

        fcst_q = _q2(fcst)
        var_q = _q2(env_usd - fcst)
        pct_used = (fcst / env_usd) if env_usd > 0 else DECIMAL_ZERO
        scen = _q2(fcst * (DECIMAL_ONE - cut))
        scen_var = _q2(env_usd - (fcst * (DECIMAL_ONE - cut)))
        status = "Within" if fcst <= env_usd else "Over"
        results.append(
            {
                "scope": scope,
                "scope_kind": scope_kind,
                "envelope_usd": _q2(env_usd),
                "forecast_usd": fcst_q,
                "variance_usd": var_q,
                "pct_used": pct_used,
                "scenario_usd": scen,
                "scenario_variance_usd": scen_var,
                "status": status,
            }
        )

    return results


def compute_policy_impact(
    *,
    loaded: LoadedData,
    rules: ParsedRules,
    base_policies: PolicyConfig,
    controls: dict[str, Any],
    base_result: dict[str, Any],
    excluded_row_keys: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Evaluate every non-active policy option against the active baseline."""
    base_fcst_raw = base_result["totals"]["forecast_incentive_usd_raw"]
    base_eq_raw = base_result["totals"]["annualized_equity_usd_raw"]
    base_tdc_raw = base_result["totals"]["target_tdc_usd_raw"]
    base_ready = base_result["payroll"]["summary"]["ready"]
    base_hold = base_result["payroll"]["summary"]["hold"]
    rows: list[dict[str, Any]] = []

    for pol_key, allowed in CANONICAL_POLICIES.items():
        current_val = base_policies.get(pol_key)
        owner = base_policies.metadata[pol_key].get("owner", "")
        for alt_val in allowed:
            if alt_val == current_val:
                continue
            alt_vals = dict(base_policies.values)
            alt_vals[pol_key] = alt_val
            alt_cfg = PolicyConfig(
                policy_version=base_policies.policy_version,
                approved_by=base_policies.approved_by,
                values=alt_vals,
                metadata=base_policies.metadata,
            )
            alt_res = run_engine(
                loaded=loaded,
                rules=rules,
                policies=alt_cfg,
                controls=controls,
                excluded_row_keys=excluded_row_keys,
            )
            alt_fcst = alt_res["totals"]["forecast_incentive_usd"]
            alt_fcst_raw = alt_res["totals"]["forecast_incentive_usd_raw"]
            alt_eq = alt_res["totals"]["annualized_equity_usd"]
            alt_eq_raw = alt_res["totals"]["annualized_equity_usd_raw"]
            alt_tdc_raw = alt_res["totals"]["target_tdc_usd_raw"]
            alt_ready = alt_res["payroll"]["summary"]["ready"]
            alt_hold = alt_res["payroll"]["summary"]["hold"]
            rows.append(
                {
                    "policy": pol_key,
                    "current_value": current_val,
                    "alternative": alt_val,
                    "owner": owner,
                    "delta_forecast_incentive_usd": _q2(alt_fcst_raw - base_fcst_raw),
                    "alt_forecast_incentive_usd": alt_fcst,
                    "delta_equity_usd": _q2(alt_eq_raw - base_eq_raw),
                    "alt_equity_usd": alt_eq,
                    "delta_target_tdc_usd": _q2(alt_tdc_raw - base_tdc_raw),
                    "delta_ready_lines": alt_ready - base_ready,
                    "delta_hold_lines": alt_hold - base_hold,
                }
            )
    return rows
