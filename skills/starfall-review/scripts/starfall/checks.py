"""Generic 9-family data-quality checks and exception consolidation."""

from __future__ import annotations

import csv
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from statistics import median
from typing import Any

from .io import LoadedData
from .policies import PolicyConfig
from .rules import ParsedRules

SEVERITY_RANK = {"Blocking": 0, "Warning": 1, "Info": 2}
ALLOWED_WORKER_STATUSES = {"Active", "Terminated", "On Leave", "Leave"}
ALLOWED_EQUITY_STATUSES = {"Scheduled", "Vested", "Cancelled"}
MONEY_Q = Decimal("0.01")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(MONEY_Q, rounding=ROUND_HALF_UP)


def run_checks(
    *,
    loaded: LoadedData,
    rules: ParsedRules,
    policies: PolicyConfig,
    controls: dict[str, Any],
    salary_ranges: list[dict[str, Any]],
    employees: list[dict[str, Any]],
    milestone_lines: list[dict[str, Any]],
    equity_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Run all generic 9-family data-quality checks and return sorted, numbered exceptions."""
    raw_exceptions: list[dict[str, Any]] = []

    def add_ex(
        *,
        family: str,
        code: str,
        severity: str,
        category: str,
        source_file: str,
        source_sheet: str,
        source_rows: list[int],
        record: str,
        field: str,
        detail: str,
        rule_ref: str,
        treatment: str,
        owner: str,
        blocks_payroll: bool,
        scope: str = "ALL",
        row_key: str | None = None,
        evidence_amounts: dict[str, Any] | None = None,
        workbook_ref: str = "",
        key_override: str | None = None,
    ) -> None:
        key = key_override or f"{family}|{source_file}|{record}|{field}"
        raw_exceptions.append(
            {
                "exception_id": "",
                "key": key,
                "family": family,
                "code": code,
                "severity": severity,
                "category": category,
                "source_file": source_file,
                "source_sheet": source_sheet,
                "source_rows": sorted(set(int(r) for r in source_rows if r)),
                "record": record,
                "field": field,
                "detail": detail,
                "rule_ref": rule_ref,
                "treatment": treatment,
                "owner": owner,
                "blocks_payroll": bool(blocks_payroll),
                "scope": scope,
                "row_key": row_key,
                "evidence_amounts": evidence_amounts or {},
                "workbook_ref": workbook_ref,
            }
        )

    roster_file = loaded.sources["roster"].filename
    market_file = loaded.sources["market"].filename
    inc_file = loaded.sources["incentives"].filename
    eq_file = loaded.sources["equity"].filename
    pay_file = loaded.sources["payroll"].filename
    ctrl_file = loaded.sources["controls"].filename

    # 1. SCH — Extra columns & unmatched files & rule warnings
    for warn in loaded.extra_column_warnings:
        add_ex(
            family="SCH",
            code="SCH-EXTRA",
            severity="Warning",
            category="Data quality",
            source_file=warn["file"],
            source_sheet=warn["sheet"],
            source_rows=[1],
            record=warn["source"],
            field=",".join(warn["columns"]),
            detail=f"Extra column(s) ignored: {', '.join(warn['columns'])}.",
            rule_ref="Contract §6.2",
            treatment="Ignored during calculation",
            owner="HRIS" if warn["source"] == "roster" else "COMP",
            blocks_payroll=False,
        )

    for rw in rules.warnings:
        add_ex(
            family=rw["family"],
            code=rw["code"],
            severity=rw["severity"],
            category="Conflict",
            source_file=rw["source_file"],
            source_sheet=rw["source_sheet"],
            source_rows=[],
            record=rw["code"],
            field="Decision Horizon",
            detail=rw["detail"],
            rule_ref=f"{ctrl_file} › CEO Direction › Decision Horizon",
            treatment="Flagged for Finance/Comp confirmation",
            owner="FINANCE",
            blocks_payroll=False,
        )

    # 2. Market / Salary Range checks (STR, DOM, APP-GRD)
    guardrail_buckets: dict[tuple[str, str], list[dict[str, Any]]] = {}
    range_keys_set = {sr["range_key"] for sr in salary_ranges}

    for sr in salary_ranges:
        if not sr["percentile_order_ok"]:
            add_ex(
                family="STR",
                code="STR-PCT-ORDER",
                severity="Warning",
                category="Data quality",
                source_file=market_file,
                source_sheet="Market Reference",
                source_rows=[sr["source_row"]],
                record=sr["range_key"],
                field="P25..P90",
                detail=(
                    f"Market percentiles are not ascending for {sr['range_key']} "
                    f"(P25={sr['p25']}, P50={sr['p50']}, P60={sr['p60']}, P75={sr['p75']}, P90={sr['p90']})."
                ),
                rule_ref="Contract §10.1 (STR)",
                treatment=f"Selected midpoint ({sr['midpoint_pct']}) used as supplied; review required",
                owner="COMP",
                blocks_payroll=False,
                workbook_ref=f"Salary Ranges!row {sr['tab_row']}",
            )
        if sr["low_confidence"]:
            add_ex(
                family="DOM",
                code="DOM-LOW-CONF",
                severity="Info",
                category="Data quality",
                source_file=market_file,
                source_sheet="Market Reference",
                source_rows=[sr["source_row"]],
                record=sr["range_key"],
                field="Data Confidence",
                detail=f"Market survey row {sr['range_key']} has Low data confidence (sample size {sr['sample_size']}).",
                rule_ref="Contract §10.1 (DOM)",
                treatment="Used in range build; flagged for awareness",
                owner="COMP",
                blocks_payroll=False,
                workbook_ref=f"Salary Ranges!row {sr['tab_row']}",
            )
        if sr["missing_family_rule"]:
            add_ex(
                family="REF",
                code="REF-FAMILY",
                severity="Blocking",
                category="Missing",
                source_file=market_file,
                source_sheet="Market Reference",
                source_rows=[sr["source_row"]],
                record=sr["range_key"],
                field="Job Family",
                detail=f"Job Family '{sr['job_family']}' has no Range Midpoint rule in CEO Direction.",
                rule_ref=f"{ctrl_file} › CEO Direction",
                treatment="Range not calculated",
                owner="COMP",
                blocks_payroll=False,
                workbook_ref=f"Salary Ranges!row {sr['tab_row']}",
            )
        if sr["missing_level_factor"]:
            add_ex(
                family="REF",
                code="REF-LEVEL-FACTOR",
                severity="Blocking",
                category="Missing",
                source_file=market_file,
                source_sheet="Market Reference",
                source_rows=[sr["source_row"]],
                record=sr["range_key"],
                field="Level",
                detail=f"Level '{sr['level']}' has no Range Factors rule in CEO Direction.",
                rule_ref=f"{ctrl_file} › CEO Direction",
                treatment="Range not calculated",
                owner="COMP",
                blocks_payroll=False,
                workbook_ref=f"Salary Ranges!row {sr['tab_row']}",
            )
        if sr["min_breached"]:
            guardrail_buckets.setdefault((sr["market"], "MIN"), []).append(sr)
        if sr["max_breached"]:
            guardrail_buckets.setdefault((sr["market"], "MAX"), []).append(sr)

    p4 = policies.get("P4_range_guardrail")
    for (market_name, side), bucket in sorted(guardrail_buckets.items()):
        side_label = "Minimum" if side == "MIN" else "Maximum"
        pct_label = rules.guardrail_min_pct if side == "MIN" else rules.guardrail_max_pct
        action_verb = "raised to" if side == "MIN" else "capped at"
        action_desc = (
            f"{side_label} {action_verb} {pct_label} (P4=CLAMP)"
            if p4 == "CLAMP"
            else f"Breach flagged only (P4=FLAG_ONLY)"
        )
        sample_list = ", ".join(f"{x['job_family']}/{x['level']}" for x in bucket[:6])
        if len(bucket) > 6:
            sample_list += f" (+{len(bucket) - 6} more)"
        add_ex(
            family="POL",
            code="APP-GRD",
            severity="Warning",
            category="Policy",
            source_file=market_file,
            source_sheet="Market Reference",
            source_rows=[x["source_row"] for x in bucket],
            record=f"{market_name}|{side_label}",
            field=f"Guardrail {side_label}",
            detail=(
                f"{len(bucket)} salary range(s) in {market_name} breached the {pct_label} "
                f"{side_label.lower()} guardrail ({sample_list})."
            ),
            rule_ref=f"{ctrl_file} › CEO Direction › {side_label} Guardrail; P4={p4}",
            treatment=action_desc,
            owner="COMP",
            blocks_payroll=False,
            workbook_ref="Salary Ranges",
            key_override=f"POL|market|{market_name}|{side_label}_Guardrail",
        )

    # 3. Structural checks on Incentives & Envelopes (STR)
    # Milestone sheet weight vs Plan Rules weight, weights sum to 1, one Result Version per team.
    for team, ms_list in sorted(rules.milestones_by_team.items()):
        versions = sorted({m["result_version"] for m in ms_list if m["result_version"]})
        if len(versions) > 1:
            add_ex(
                family="STR",
                code="STR-MS-VERSION",
                severity="Warning",
                category="Conflict",
                source_file=inc_file,
                source_sheet="Game Milestones",
                source_rows=[m["source_row"] for m in ms_list],
                record=team,
                field="Result Version",
                detail=f"Multiple milestone Result Versions found for team '{team}': {', '.join(versions)}.",
                rule_ref="Contract §7.6",
                treatment="Calculated using rows as supplied; owner review required",
                owner="GAME",
                blocks_payroll=False,
            )
        weight_sum = sum((m["rule_weight"] for m in ms_list), Decimal("0"))
        if abs(weight_sum - Decimal("1")) > Decimal("0.0001"):
            add_ex(
                family="STR",
                code="STR-MS-WEIGHT-SUM",
                severity="Blocking",
                category="Data quality",
                source_file=inc_file,
                source_sheet="Game Milestones",
                source_rows=[m["source_row"] for m in ms_list],
                record=team,
                field="Weight",
                detail=f"Milestone weights for team '{team}' sum to {weight_sum} instead of 1.0.",
                rule_ref="Contract §10.1 (STR)",
                treatment="Flagged as Blocking structural defect",
                owner="GAME",
                blocks_payroll=True,
            )
        for m in ms_list:
            if m["sheet_weight"] is not None and abs(m["sheet_weight"] - m["rule_weight"]) > Decimal("0.0001"):
                add_ex(
                    family="STR",
                    code="STR-WEIGHT",
                    severity="Warning",
                    category="Conflict",
                    source_file=inc_file,
                    source_sheet="Game Milestones",
                    source_rows=[m["source_row"]],
                    record=f"{team}|{m['milestone']}",
                    field="Weight",
                    detail=(
                        f"Game Milestones weight ({m['sheet_weight']}) differs from "
                        f"Plan Rules ({m['rule_weight']}) for {team} / {m['milestone']}."
                    ),
                    rule_ref=f"{inc_file} › Plan Rules › {m['rule_weight_label']}",
                    treatment="Plan Rules weight used",
                    owner="GAME",
                    blocks_payroll=False,
                )
            if m["multiplier_error"] or m["multiplier"] is None or m["multiplier"] < Decimal("0"):
                add_ex(
                    family="DOM",
                    code="DOM-MS-MULT",
                    severity="Blocking",
                    category="Out of range",
                    source_file=inc_file,
                    source_sheet="Game Milestones",
                    source_rows=[m["source_row"]],
                    record=f"{team}|{m['milestone']}",
                    field="Achievement Multiplier",
                    detail=f"Invalid or negative Achievement Multiplier for {team} / {m['milestone']}.",
                    rule_ref=f"{inc_file} › Game Milestones",
                    treatment="Milestone cannot be safely calculated",
                    owner="GAME",
                    blocks_payroll=True,
                )
            elif m["multiplier"] > rules.milestone_max_achievement:
                add_ex(
                    family="DOM",
                    code="APP-CAP",
                    severity="Info",
                    category="Out of range",
                    source_file=inc_file,
                    source_sheet="Game Milestones",
                    source_rows=[m["source_row"]],
                    record=f"{team}|{m['milestone']}",
                    field="Achievement Multiplier",
                    detail=(
                        f"{team} / {m['milestone']} multiplier {m['multiplier']} exceeds "
                        f"maximum {rules.milestone_max_achievement}."
                    ),
                    rule_ref=f"{inc_file} › Plan Rules › Milestone Maximum Achievement",
                    treatment=f"Capped at {rules.milestone_max_achievement}",
                    owner="GAME",
                    blocks_payroll=False,
                    workbook_ref="Milestone Detail",
                )

            if m["approval_status"] != rules.bonus_approval_status:
                p3 = policies.get("P3_pending_in_forecast")
                affected_usd = sum(
                    (
                        ml["forecast_usd"]
                        for ml in milestone_lines
                        if ml["game_team"] == team
                        and ml["milestone"] == m["milestone"]
                        and ml["forecast_usd"] is not None
                    ),
                    Decimal("0"),
                )
                treat = (
                    "Included provisionally in forecast (P3=INCLUDE_PROVISIONAL); payroll lines placed on Hold"
                    if p3 == "INCLUDE_PROVISIONAL"
                    else "Excluded from forecast and payroll (P3=EXCLUDE)"
                )
                add_ex(
                    family="POL",
                    code="POL-MS-PENDING",
                    severity="Warning",
                    category="Pending",
                    source_file=inc_file,
                    source_sheet="Game Milestones",
                    source_rows=[m["source_row"]],
                    record=f"{team}|{m['milestone']}",
                    field="Approval Status",
                    detail=(
                        f"{team} / {m['milestone']} has Approval Status '{m['approval_status']}' "
                        f"(required: '{rules.bonus_approval_status}')."
                    ),
                    rule_ref=f"{inc_file} › Plan Rules › Annual Bonus Approval Status; P3={p3}",
                    treatment=treat,
                    owner="GAME",
                    blocks_payroll=False,
                    scope=f"GMRP:{m['milestone']}",
                    evidence_amounts={
                        f"milestone.pending_usd.{team}|{m['milestone']}": {
                            "amount": str(_q2(affected_usd)),
                            "currency": rules.reporting_currency,
                            "label": f"Provisional forecast for {team} / {m['milestone']}",
                        }
                    },
                    workbook_ref="Milestone Detail",
                    key_override=f"POL|incentives|{team}:{m['milestone']}|Approval Status",
                )

    # Envelope structural check: country envelopes sum to Global; team envelopes sum to Global.
    known_countries = {m["country"] for m in controls["market_mapping"]}
    known_teams = set(rules.milestones_by_team.keys()) | set(rules.team_factors.keys())
    global_env = rules.envelopes.get("Global", Decimal("0"))
    country_env_sum = sum((v for k, v in rules.envelopes.items() if k in known_countries), Decimal("0"))
    team_env_sum = sum((v for k, v in rules.envelopes.items() if k in known_teams), Decimal("0"))
    if country_env_sum and abs(country_env_sum - global_env) > rules.tolerance_usd:
        add_ex(
            family="STR",
            code="STR-ENV-COUNTRY",
            severity="Warning",
            category="Conflict",
            source_file=ctrl_file,
            source_sheet="Finance Guardrails",
            source_rows=[],
            record="Envelopes|Countries",
            field="Value",
            detail=f"Country envelopes sum to {country_env_sum} vs Global envelope {global_env}.",
            rule_ref=f"{ctrl_file} › Finance Guardrails",
            treatment="Reported as supplied; Finance review required",
            owner="FINANCE",
            blocks_payroll=False,
        )
    if team_env_sum and abs(team_env_sum - global_env) > rules.tolerance_usd:
        add_ex(
            family="STR",
            code="STR-ENV-TEAM",
            severity="Warning",
            category="Conflict",
            source_file=ctrl_file,
            source_sheet="Finance Guardrails",
            source_rows=[],
            record="Envelopes|Game Teams",
            field="Value",
            detail=f"Game-team envelopes sum to {team_env_sum} vs Global envelope {global_env}.",
            rule_ref=f"{ctrl_file} › Finance Guardrails",
            treatment="Reported as supplied; Finance review required",
            owner="FINANCE",
            blocks_payroll=False,
        )

    # 4. Roster / Employee checks (REQ, UNQ, DOM, REF, XFD, POL, OUT, APP-*)
    id_to_emps: dict[str, list[dict[str, Any]]] = {}
    for emp in employees:
        if emp["employee_id"]:
            id_to_emps.setdefault(emp["employee_id"], []).append(emp)

    # Compute medians for OUT checks (base vs market-level median; equity units vs median).
    base_by_mkt_lvl: dict[tuple[str, str], list[Decimal]] = {}
    for emp in employees:
        if emp["market"] and emp["level"] and emp["base_pay"] is not None and emp["pay_currency"] == emp["market_currency"]:
            base_by_mkt_lvl.setdefault((emp["market"], emp["level"]), []).append(emp["base_pay"])
    base_medians = {
        k: Decimal(str(median([float(x) for x in vals])))
        for k, vals in base_by_mkt_lvl.items()
        if len(vals) >= 3
    }

    thresholds = controls["review_thresholds"]
    compa_low = Decimal(str(thresholds["compa_ratio_low"]))
    compa_high = Decimal(str(thresholds["compa_ratio_high"]))
    base_med_factor = Decimal(str(thresholds["base_vs_market_level_median_factor"]))
    worker_type = str(controls["worker_type_default"])
    p1 = policies.get("P1_leaver_eligibility")
    p2 = policies.get("P2_proration_method")

    for emp in employees:
        rk = emp["row_key"]
        eid = emp["employee_id"] or rk
        src_row = emp["source_row"]
        emp_ref = f"Employee Calc!row {emp['tab_row']}"

        # Duplicate Employee ID (UNQ)
        if emp["employee_id"] and len(id_to_emps.get(emp["employee_id"], [])) > 1:
            peers = id_to_emps[emp["employee_id"]]
            peer_rows = [p["source_row"] for p in peers]
            fcst_usd = emp["forecast_incentive_usd"]
            ev_amts: dict[str, Any] = {}
            if fcst_usd is not None:
                ev_amts[f"employee.{rk}.forecast_incentive_usd"] = {
                    "amount": str(_q2(fcst_usd)),
                    "currency": rules.reporting_currency,
                    "label": f"Forecast incentive placed on Hold for {rk} ({eid})",
                }
            add_ex(
                family="UNQ",
                code="UNQ-EMP-ID",
                severity="Blocking",
                category="Duplicate",
                source_file=roster_file,
                source_sheet="",
                source_rows=peer_rows,
                record=f"{rk}:{eid}",
                field="Employee ID",
                detail=(
                    f"Duplicate Employee ID '{eid}' appears on roster rows {peer_rows} "
                    f"for distinct records (this record: row {src_row}, {emp['country']}, {emp['level']})."
                ),
                rule_ref=f"{ctrl_file} › Data Dictionary › Employee ID",
                treatment="Calculated provisionally; all payroll lines placed on Hold; equity unattributed",
                owner="HRIS",
                blocks_payroll=True,
                scope="ALL",
                row_key=rk,
                evidence_amounts=ev_amts,
                workbook_ref=emp_ref,
                key_override=f"UNQ|roster|{rk}:{eid}|Employee ID",
            )

        # Required fields (REQ)
        if not emp["employee_id"]:
            add_ex(
                family="REQ",
                code="REQ-EMP-ID",
                severity="Blocking",
                category="Missing",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=rk,
                field="Employee ID",
                detail=f"Roster row {src_row} is missing Employee ID.",
                rule_ref=f"{ctrl_file} › Data Dictionary › Employee ID",
                treatment="Record blocked from calculation and payroll",
                owner="HRIS",
                blocks_payroll=True,
                row_key=rk,
                workbook_ref=emp_ref,
            )

        if not emp["level"]:
            eq_usd = emp["annualized_equity_usd"] or Decimal("0")
            ev_amts = {}
            if emp["base_usd"] is not None:
                ev_amts[f"employee.{rk}.base_usd"] = {
                    "amount": str(_q2(emp["base_usd"])),
                    "currency": rules.reporting_currency,
                    "label": f"Annual base pay (USD) for blocked record {eid}",
                }
            if eq_usd > 0:
                ev_amts[f"employee.{rk}.annualized_equity_usd"] = {
                    "amount": str(_q2(eq_usd)),
                    "currency": rules.reporting_currency,
                    "label": f"Annualized equity (USD) for {eid}",
                }
            add_ex(
                family="REQ",
                code="REQ-LEVEL",
                severity="Blocking",
                category="Missing",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Compensation Level",
                detail=f"Employee {eid} (row {src_row}) is missing Compensation Level.",
                rule_ref=f"{ctrl_file} › Data Dictionary › Compensation Level",
                treatment="Not calculated (Blocked); no payroll lines generated",
                owner="HRIS",
                blocks_payroll=True,
                row_key=rk,
                evidence_amounts=ev_amts,
                workbook_ref=emp_ref,
                key_override=f"REQ|roster|{rk}:{eid}|Compensation Level",
            )
        elif emp["level"] not in rules.valid_levels:
            add_ex(
                family="DOM",
                code="DOM-LEVEL",
                severity="Blocking",
                category="Out of range",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Compensation Level",
                detail=f"Unknown Compensation Level '{emp['level']}' for {eid} (row {src_row}); not in Plan Rules.",
                rule_ref=f"{inc_file} › Plan Rules",
                treatment="Not calculated (Blocked); unknown value never guessed",
                owner="HRIS",
                blocks_payroll=True,
                row_key=rk,
                workbook_ref=emp_ref,
                key_override=f"DOM|roster|{rk}:{eid}|Compensation Level",
            )

        if emp["base_pay_error"] or emp["base_pay"] is None or emp["base_pay"] <= Decimal("0"):
            add_ex(
                family="REQ" if emp["base_pay"] is None and not emp["base_pay_error"] else "SCH",
                code="REQ-BASE" if emp["base_pay"] is None else "SCH-BASE",
                severity="Blocking",
                category="Missing" if emp["base_pay"] is None else "Out of range",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Base Pay",
                detail=f"Missing or invalid Base Pay for {eid} (row {src_row}): {emp['base_pay_error'] or emp['base_pay']}.",
                rule_ref=f"{ctrl_file} › Data Dictionary › Base Pay",
                treatment="Not calculated (Blocked)",
                owner="HRIS",
                blocks_payroll=True,
                row_key=rk,
                workbook_ref=emp_ref,
            )

        if not emp["pay_currency"]:
            add_ex(
                family="REQ",
                code="REQ-CURRENCY",
                severity="Blocking",
                category="Missing",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Currency",
                detail=f"Missing pay Currency for {eid} (row {src_row}).",
                rule_ref="Contract §10.1 (REQ)",
                treatment="Not calculated (Blocked)",
                owner="HRIS",
                blocks_payroll=True,
                row_key=rk,
                workbook_ref=emp_ref,
            )
        elif emp["fx_rate"] is None:
            add_ex(
                family="REF",
                code="REF-FX",
                severity="Blocking",
                category="Missing",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Currency",
                detail=f"Pay Currency '{emp['pay_currency']}' for {eid} has no FX rate in Finance Guardrails.",
                rule_ref=f"{ctrl_file} › Finance Guardrails › FX Rate",
                treatment="Not calculated (Blocked)",
                owner="FINANCE",
                blocks_payroll=True,
                row_key=rk,
                workbook_ref=emp_ref,
            )

        if not emp["country"] or not emp["city"]:
            add_ex(
                family="REQ",
                code="REQ-LOCATION",
                severity="Blocking",
                category="Missing",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Country/City",
                detail=f"Missing Country or City for {eid} (row {src_row}).",
                rule_ref="Contract §10.1 (REQ)",
                treatment="Market unmapped; payroll lines on Hold",
                owner="HRIS",
                blocks_payroll=True,
                row_key=rk,
                workbook_ref=emp_ref,
            )
        elif emp["market"] is None:
            add_ex(
                family="REF",
                code="REF-MARKET",
                severity="Blocking",
                category="Missing",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Country/City",
                detail=(
                    f"Unmapped location ({emp['country']}, {emp['city']}) for {eid} (row {src_row}); "
                    "not present in config/controls.yaml market_mapping."
                ),
                rule_ref="Assumption A1 (config/controls.yaml › market_mapping)",
                treatment="Range not calculated; payroll lines placed on Hold; never guessed",
                owner="COMP",
                blocks_payroll=True,
                row_key=rk,
                workbook_ref=emp_ref,
                key_override=f"REF|roster|{rk}:{eid}|Country/City",
            )

        if emp["job_family"] and emp["job_family"] not in rules.valid_families:
            add_ex(
                family="DOM",
                code="DOM-FAMILY",
                severity="Blocking",
                category="Out of range",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Job Family",
                detail=f"Unknown Job Family '{emp['job_family']}' for {eid} (row {src_row}).",
                rule_ref=f"{ctrl_file} › CEO Direction",
                treatment="Range not calculated; payroll lines placed on Hold",
                owner="COMP",
                blocks_payroll=True,
                row_key=rk,
                workbook_ref=emp_ref,
            )
        elif emp["market"] and emp["job_family"] and emp["level"] in rules.valid_levels:
            if emp["range_key"] not in range_keys_set:
                add_ex(
                    family="REF",
                    code="REF-RANGE",
                    severity="Blocking",
                    category="Missing",
                    source_file=roster_file,
                    source_sheet="",
                    source_rows=[src_row],
                    record=f"{rk}:{eid}",
                    field="Range Key",
                    detail=f"No salary range exists in Market Reference for {emp['range_key']}.",
                    rule_ref=f"{market_file} › Market Reference",
                    treatment="Range not calculated",
                    owner="COMP",
                    blocks_payroll=True,
                    row_key=rk,
                    workbook_ref=emp_ref,
                )

        # Currency conflict vs market currency (XFD)
        if emp["market_currency"] and emp["pay_currency"] and emp["pay_currency"] != emp["market_currency"]:
            fcst_usd = emp["forecast_incentive_usd"]
            ev_amts = {}
            if fcst_usd is not None:
                ev_amts[f"employee.{rk}.forecast_incentive_usd"] = {
                    "amount": str(_q2(fcst_usd)),
                    "currency": rules.reporting_currency,
                    "label": f"Forecast incentive placed on Hold for {eid} (currency conflict)",
                }
            add_ex(
                family="XFD",
                code="XFD-CURRENCY",
                severity="Blocking",
                category="Conflict",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Currency",
                detail=(
                    f"Employee {eid} (row {src_row}) is paid in {emp['pay_currency']} "
                    f"while market '{emp['market']}' uses {emp['market_currency']}."
                ),
                rule_ref=f"{ctrl_file} › Data Dictionary › Base Pay; Assumption A3",
                treatment="Compa-ratio/penetration not calculated; all payroll lines placed on Hold",
                owner="HRIS",
                blocks_payroll=True,
                scope="ALL",
                row_key=rk,
                evidence_amounts=ev_amts,
                workbook_ref=emp_ref,
                key_override=f"XFD|roster|{rk}:{eid}|Currency",
            )

        # Dates & Worker Status (REQ, SCH, XFD, DOM, POL)
        if emp["hire_date_error"] or emp["hire_date"] is None:
            add_ex(
                family="REQ" if emp["hire_date"] is None and not emp["hire_date_error"] else "SCH",
                code="REQ-HIRE-DATE",
                severity="Blocking",
                category="Missing",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Hire Date",
                detail=f"Missing or invalid Hire Date for {eid} (row {src_row}).",
                rule_ref="Contract §10.1 (REQ)",
                treatment="Blocked from proration and milestone eligibility",
                owner="HRIS",
                blocks_payroll=True,
                row_key=rk,
                workbook_ref=emp_ref,
            )
        elif emp["hire_date"] > rules.plan_year_end:
            add_ex(
                family="XFD",
                code="XFD-HIRE-AFTER-PLAN",
                severity="Warning",
                category="Conflict",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Hire Date",
                detail=f"Hire Date ({emp['hire_date']}) is after Plan Year End ({rules.plan_year_end}).",
                rule_ref="Contract §10.1 (XFD)",
                treatment="Zero proration and ineligible for plan-year milestones",
                owner="HRIS",
                blocks_payroll=False,
                row_key=rk,
                workbook_ref=emp_ref,
            )

        if emp["term_date_error"]:
            add_ex(
                family="SCH",
                code="SCH-TERM-DATE",
                severity="Blocking",
                category="Data quality",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Termination Date",
                detail=f"Unparseable Termination Date for {eid} (row {src_row}): {emp['term_date_error']}.",
                rule_ref="Contract §6.3",
                treatment="Payroll lines placed on Hold",
                owner="HRIS",
                blocks_payroll=True,
                row_key=rk,
                workbook_ref=emp_ref,
            )
        elif emp["hire_date"] and emp["term_date"] and emp["term_date"] < emp["hire_date"]:
            add_ex(
                family="XFD",
                code="XFD-TERM-BEFORE-HIRE",
                severity="Blocking",
                category="Conflict",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Termination Date",
                detail=(
                    f"Termination Date ({emp['term_date']}) precedes Hire Date ({emp['hire_date']}) "
                    f"for {eid} (row {src_row})."
                ),
                rule_ref="Contract §10.1 (XFD)",
                treatment="Proration zeroed; payroll lines placed on Hold",
                owner="HRIS",
                blocks_payroll=True,
                row_key=rk,
                workbook_ref=emp_ref,
                key_override=f"XFD|roster|{rk}:{eid}|Termination Date",
            )

        wstatus = emp["worker_status"] or ""
        if wstatus not in ALLOWED_WORKER_STATUSES:
            add_ex(
                family="DOM",
                code="DOM-STATUS",
                severity="Warning",
                category="Out of range",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Worker Status",
                detail=f"Unrecognized Worker Status '{wstatus}' for {eid} (row {src_row}).",
                rule_ref="Contract §10.1 (DOM)",
                treatment="Flagged for HRIS review",
                owner="HRIS",
                blocks_payroll=False,
                row_key=rk,
                workbook_ref=emp_ref,
            )
        if (wstatus == "Terminated") != (emp["term_date"] is not None):
            add_ex(
                family="XFD",
                code="XFD-STATUS-TERM",
                severity="Warning",
                category="Conflict",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Worker Status",
                detail=(
                    f"Worker Status '{wstatus}' conflicts with Termination Date '{emp['term_date']}' "
                    f"for {eid} (row {src_row})."
                ),
                rule_ref="Contract §10.1 (XFD)",
                treatment="Flagged for HRIS confirmation",
                owner="HRIS",
                blocks_payroll=False,
                row_key=rk,
                workbook_ref=emp_ref,
            )

        # Role Type vs Level prefix (Manager <=> level starts with M)
        if emp["role_type"] and emp["level"]:
            is_mgr_role = "manager" in emp["role_type"].lower()
            is_m_level = emp["level"].startswith("M")
            if is_mgr_role != is_m_level:
                add_ex(
                    family="XFD",
                    code="XFD-ROLE-LEVEL",
                    severity="Warning",
                    category="Conflict",
                    source_file=roster_file,
                    source_sheet="",
                    source_rows=[src_row],
                    record=f"{rk}:{eid}",
                    field="Role Type",
                    detail=(
                        f"Role Type '{emp['role_type']}' does not align with level '{emp['level']}' "
                        f"for {eid} (row {src_row})."
                    ),
                    rule_ref="Contract §10.1 (XFD)",
                    treatment="Calculated using Compensation Level; flagged for HRIS confirmation",
                    owner="HRIS",
                    blocks_payroll=False,
                    row_key=rk,
                    workbook_ref=emp_ref,
                )

        # FTE check (DOM)
        if emp["fte_error"] or emp["fte"] is None or emp["fte"] <= Decimal("0") or emp["fte"] > Decimal("1"):
            add_ex(
                family="DOM",
                code="DOM-FTE",
                severity="Blocking",
                category="Out of range",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="FTE",
                detail=f"Invalid FTE '{emp['fte']}' for {eid} (row {src_row}); must be in (0, 1].",
                rule_ref="Contract §10.1 (DOM)",
                treatment="Payroll lines placed on Hold",
                owner="HRIS",
                blocks_payroll=True,
                row_key=rk,
                workbook_ref=emp_ref,
            )
        elif emp["fte"] != Decimal("1"):
            add_ex(
                family="DOM",
                code="DOM-FTE-PART",
                severity="Warning",
                category="Data quality",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="FTE",
                detail=f"FTE is {emp['fte']} for {eid} (row {src_row}); Base Pay assumed already FTE-adjusted (A4).",
                rule_ref="Assumption A4",
                treatment="Calculated using supplied Base Pay; confirm FTE adjustment",
                owner="HRIS",
                blocks_payroll=False,
                row_key=rk,
                workbook_ref=emp_ref,
            )

        # Bonus Target Override (DOM / APP-OVR)
        if emp["override_error"]:
            add_ex(
                family="DOM",
                code="DOM-OVERRIDE",
                severity="Blocking",
                category="Out of range",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Bonus Target Override",
                detail=f"Invalid Bonus Target Override for {eid} (row {src_row}): {emp['override_error']}.",
                rule_ref="Assumption A8",
                treatment="Bonus blocked until valid override in [0, 1] is supplied",
                owner="PEOPLE_FINANCE",
                blocks_payroll=True,
                scope="BONUS-ANN",
                row_key=rk,
                workbook_ref=emp_ref,
            )
        elif emp["override_pct"] is not None:
            zero_note = " (valid zero preserved)" if emp["override_pct"] == Decimal("0") else ""
            add_ex(
                family="DOM",
                code="APP-OVR",
                severity="Info",
                category="Policy",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Bonus Target Override",
                detail=(
                    f"Bonus Target Override of {emp['override_pct'] * Decimal('100'):.0f}% applied "
                    f"for {eid} (row {src_row}){zero_note}."
                ),
                rule_ref=f"{ctrl_file} › Data Dictionary › Bonus Target Override; Assumption A8",
                treatment="Override used instead of level default target",
                owner="PEOPLE_FINANCE",
                blocks_payroll=False,
                row_key=rk,
                workbook_ref=emp_ref,
            )

        # Missing Team / Individual Factor (REF)
        if emp["missing_team_factor"]:
            add_ex(
                family="REF",
                code="REF-TEAM-FACTOR",
                severity="Blocking",
                category="Missing",
                source_file=inc_file,
                source_sheet="Annual Bonus Factors",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Game Team",
                detail=f"No Game Team bonus factor found for team '{emp['game_team']}' ({eid}, row {src_row}).",
                rule_ref=f"{inc_file} › Annual Bonus Factors; Assumption A7",
                treatment="Bonus not calculated (Blocked); never replaced by default",
                owner="PEOPLE_FINANCE",
                blocks_payroll=True,
                scope="BONUS-ANN",
                row_key=rk,
                workbook_ref=emp_ref,
            )
        if emp["missing_individual_factor"]:
            add_ex(
                family="REF",
                code="REF-INDIV-FACTOR",
                severity="Blocking",
                category="Missing",
                source_file=inc_file,
                source_sheet="Annual Bonus Factors",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Employee ID",
                detail=f"No Individual bonus factor found for {eid} (row {src_row}).",
                rule_ref=f"{inc_file} › Annual Bonus Factors; Assumption A7",
                treatment="Bonus not calculated (Blocked); never replaced by default",
                owner="PEOPLE_FINANCE",
                blocks_payroll=True,
                scope="BONUS-ANN",
                row_key=rk,
                workbook_ref=emp_ref,
                key_override=f"REF|incentives|{rk}:{eid}|Individual Factor",
            )
        if emp["missing_team_milestones"]:
            add_ex(
                family="REF",
                code="REF-TEAM-MILESTONES",
                severity="Blocking",
                category="Missing",
                source_file=inc_file,
                source_sheet="Game Milestones",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Game Team",
                detail=f"No Game Milestones rows found for team '{emp['game_team']}' ({eid}, row {src_row}).",
                rule_ref=f"{inc_file} › Game Milestones",
                treatment="Milestones not calculated; payroll lines placed on Hold",
                owner="GAME",
                blocks_payroll=True,
                row_key=rk,
                workbook_ref=emp_ref,
            )

        # Missing payroll mapping check (REF)
        if emp["country"] and emp["pay_frequency"]:
            has_bonus_map = (emp["country"], worker_type, emp["pay_frequency"], "BONUS-ANN") in rules.payroll_mapping
            has_ms_map = (emp["country"], worker_type, emp["pay_frequency"], "GMRP-MILESTONE") in rules.payroll_mapping
            if not has_bonus_map or not has_ms_map:
                add_ex(
                    family="REF",
                    code="REF-PAYROLL-MAP",
                    severity="Blocking",
                    category="Missing",
                    source_file=pay_file,
                    source_sheet="Payroll Mapping",
                    source_rows=[src_row],
                    record=f"{rk}:{eid}",
                    field="Payroll Mapping",
                    detail=(
                        f"Missing Payroll Mapping for ({emp['country']}, {worker_type}, {emp['pay_frequency']}) "
                        f"for {eid} (row {src_row})."
                    ),
                    rule_ref=f"{pay_file} › Payroll Mapping",
                    treatment="Affected payroll lines marked Rejected",
                    owner="PAYROLL",
                    blocks_payroll=True,
                    row_key=rk,
                    workbook_ref="Payroll Draft",
                )

        # Leaver policy P1 (POL)
        if emp["is_leaver"]:
            fcst_usd = emp["forecast_incentive_usd"]
            ev_amts = {}
            if fcst_usd is not None:
                ev_amts[f"employee.{rk}.forecast_incentive_usd"] = {
                    "amount": str(_q2(fcst_usd)),
                    "currency": rules.reporting_currency,
                    "label": f"Prorated forecast incentive for leaver {eid} (P1={p1})",
                }
            treat_map = {
                "HOLD": "Prorated bonus and eligible milestones calculated; all payroll lines placed on Hold (P1=HOLD)",
                "PAY_PRORATED": "Prorated bonus and eligible milestones included as Ready (P1=PAY_PRORATED)",
                "FORFEIT": "Bonus and milestones forfeited; zero payroll lines generated (P1=FORFEIT)",
            }
            add_ex(
                family="POL",
                code="POL-LEAVER",
                severity="Warning",
                category="Policy",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Termination Date",
                detail=(
                    f"Employee {eid} (row {src_row}) terminated on {emp['term_date']} before payment date; "
                    f"policy P1={p1} applied."
                ),
                rule_ref=f"Policy P1 ({p1}); P2 ({p2})",
                treatment=treat_map[p1],
                owner="PEOPLE_FINANCE",
                blocks_payroll=False,
                row_key=rk,
                evidence_amounts=ev_amts,
                workbook_ref=emp_ref,
                key_override=f"POL|roster|{rk}:{eid}|P1_leaver_eligibility",
            )

        # Mid-year hire proration traceability (APP-PRO)
        if emp["hire_date"] and emp["hire_date"] > rules.plan_year_start and emp["hire_date"] <= rules.plan_year_end:
            add_ex(
                family="POL",
                code="APP-PRO",
                severity="Info",
                category="Policy",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Hire Date",
                detail=(
                    f"Employee {eid} (row {src_row}) hired on {emp['hire_date']} within plan year; "
                    f"proration factor {emp['proration']:.4f} applied (P2={p2})."
                ),
                rule_ref=f"Policy P2 ({p2})",
                treatment=f"Prorated annual bonus using P2={p2}",
                owner="PEOPLE_FINANCE",
                blocks_payroll=False,
                row_key=rk,
                workbook_ref=emp_ref,
            )

        # Milestone ineligibility traceability (APP-ELG — consolidated per employee)
        inelig_ms = [ml["milestone"] for ml in milestone_lines if ml["row_key"] == rk and not ml["eligible"]]
        if inelig_ms:
            add_ex(
                family="DOM",
                code="APP-ELG",
                severity="Info",
                category="Policy",
                source_file=roster_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{rk}:{eid}",
                field="Milestone Eligibility",
                detail=(
                    f"Employee {eid} (row {src_row}) ineligible for {len(inelig_ms)} milestone(s) "
                    f"({', '.join(inelig_ms)}) under service/active rules."
                ),
                rule_ref=f"{inc_file} › Plan Rules › Milestone Service & Active Employment Requirements",
                treatment="Ineligible milestone lines set to 0 and omitted from payroll",
                owner="PEOPLE_FINANCE",
                blocks_payroll=False,
                row_key=rk,
                workbook_ref="Milestone Detail",
            )

        # Outliers (OUT) — review triggers only
        if emp["compa_ratio"] is not None:
            if emp["compa_ratio"] < compa_low or emp["compa_ratio"] > compa_high:
                add_ex(
                    family="OUT",
                    code="OUT-COMPA",
                    severity="Warning",
                    category="Out of range",
                    source_file=roster_file,
                    source_sheet="",
                    source_rows=[src_row],
                    record=f"{rk}:{eid}",
                    field="Base Pay",
                    detail=(
                        f"Compa-ratio {emp['compa_ratio']:.3f} for {eid} (row {src_row}) "
                        f"is outside review threshold [{compa_low}, {compa_high}]."
                    ),
                    rule_ref="config/controls.yaml › review_thresholds",
                    treatment="Review trigger only; calculation unchanged",
                    owner="COMP",
                    blocks_payroll=False,
                    row_key=rk,
                    workbook_ref=emp_ref,
                )
        if emp["market"] and emp["level"] and emp["base_pay"] is not None and emp["pay_currency"] == emp["market_currency"]:
            med = base_medians.get((emp["market"], emp["level"]))
            if med and med > 0 and (emp["base_pay"] / med) >= base_med_factor:
                add_ex(
                    family="OUT",
                    code="OUT-BASE-MEDIAN",
                    severity="Warning",
                    category="Out of range",
                    source_file=roster_file,
                    source_sheet="",
                    source_rows=[src_row],
                    record=f"{rk}:{eid}",
                    field="Base Pay",
                    detail=(
                        f"Base Pay for {eid} (row {src_row}) exceeds {base_med_factor}x "
                        f"market/level median ({med})."
                    ),
                    rule_ref="config/controls.yaml › review_thresholds",
                    treatment="Review trigger only; calculation unchanged",
                    owner="COMP",
                    blocks_payroll=False,
                    row_key=rk,
                    workbook_ref=emp_ref,
                )

    # 5. Equity checks (UNQ, REF, XFD, DOM, POL, APP-EXC, OUT)
    grant_hire_before_rows: dict[str, list[dict[str, Any]]] = {}
    grant_vest_before_rows: dict[str, list[dict[str, Any]]] = {}
    grant_unattributed_rows: dict[str, list[dict[str, Any]]] = {}
    grant_cancelled_rows: dict[str, list[dict[str, Any]]] = {}
    grant_forfeited_rows: dict[str, list[dict[str, Any]]] = {}

    valid_units = [
        eq["units"]
        for eq in equity_rows
        if eq["units"] is not None and eq["units"] > 0 and not eq["is_exact_duplicate"]
    ]
    eq_units_median = Decimal(str(median([float(u) for u in valid_units]))) if len(valid_units) >= 3 else None
    eq_units_factor = Decimal(str(thresholds["equity_units_vs_median_factor"]))

    for eq in equity_rows:
        src_row = eq["source_row"]
        gid = eq["grant_id"] or f"EQ-R{src_row}"
        eid = eq["employee_id"] or ""
        eq_ref = f"Equity Detail!row {eq['tab_row']}"

        if eq["is_exact_duplicate"]:
            add_ex(
                family="UNQ",
                code="UNQ-EQ-DUP",
                severity="Warning",
                category="Duplicate",
                source_file=eq_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{gid}|row:{src_row}",
                field="Equity Row",
                detail=f"Equity row {src_row} ({eid}, {gid}) is an exact duplicate of an earlier row.",
                rule_ref="Contract §9.3 (rule 1)",
                treatment="Excluded from totals; counted once",
                owner="EQUITY",
                blocks_payroll=False,
                workbook_ref=eq_ref,
                key_override=f"UNQ|equity|{gid}:row{src_row}|Duplicate",
            )
            continue

        if eq["units_error"] or eq["units"] is None or eq["units"] <= 0:
            add_ex(
                family="DOM",
                code="DOM-EQ-UNITS",
                severity="Blocking",
                category="Out of range",
                source_file=eq_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{gid}|row:{src_row}",
                field="Units",
                detail=f"Invalid or non-positive equity Units on row {src_row} ({gid}).",
                rule_ref="Contract §9.3 (rule 2)",
                treatment="Row excluded from equity totals",
                owner="EQUITY",
                blocks_payroll=False,
                workbook_ref=eq_ref,
            )

        if eq["reporting_currency"] != rules.reporting_currency:
            add_ex(
                family="DOM",
                code="DOM-EQ-CCY",
                severity="Blocking",
                category="Conflict",
                source_file=eq_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{gid}|row:{src_row}",
                field="Reporting Currency",
                detail=(
                    f"Equity row {src_row} ({gid}) uses currency '{eq['reporting_currency']}' "
                    f"instead of reporting currency '{rules.reporting_currency}'."
                ),
                rule_ref="Contract §9.3 (rule 3)",
                treatment="Row excluded from equity totals",
                owner="EQUITY",
                blocks_payroll=False,
                workbook_ref=eq_ref,
            )

        if eq["vesting_status"] not in ALLOWED_EQUITY_STATUSES:
            add_ex(
                family="POL",
                code="POL-EQ-STATUS",
                severity="Blocking",
                category="Policy",
                source_file=eq_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{gid}|row:{src_row}",
                field="Vesting Status",
                detail=f"Unknown equity Vesting Status '{eq['vesting_status']}' on row {src_row} ({gid}).",
                rule_ref="Contract §9.3 (rule 5)",
                treatment="Row excluded (Policy gap)",
                owner="EQUITY",
                blocks_payroll=False,
                workbook_ref=eq_ref,
            )

        if eq["grant_date"] and eq["vesting_date"] and eq["vesting_date"] <= eq["grant_date"]:
            add_ex(
                family="XFD",
                code="XFD-VEST-GRANT",
                severity="Warning",
                category="Conflict",
                source_file=eq_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{gid}|row:{src_row}",
                field="Vesting Date",
                detail=f"Vesting Date ({eq['vesting_date']}) is not after Grant Date ({eq['grant_date']}) on row {src_row}.",
                rule_ref="Contract §10.1 (XFD)",
                treatment="Flagged for Equity Admin review",
                owner="EQUITY",
                blocks_payroll=False,
                workbook_ref=eq_ref,
            )

        if (eq["vesting_status"] == "Cancelled") != (eq["cancellation_date"] is not None):
            add_ex(
                family="XFD",
                code="XFD-CXL-STATUS",
                severity="Warning",
                category="Conflict",
                source_file=eq_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{gid}|row:{src_row}",
                field="Cancellation Date",
                detail=f"Vesting Status '{eq['vesting_status']}' conflicts with Cancellation Date '{eq['cancellation_date']}'.",
                rule_ref="Contract §10.1 (XFD)",
                treatment="Flagged for Equity Admin review",
                owner="EQUITY",
                blocks_payroll=False,
                workbook_ref=eq_ref,
            )

        if eq["reason"] == "Not in roster":
            add_ex(
                family="REF",
                code="REF-EQ-ROSTER",
                severity="Blocking",
                category="Missing",
                source_file=eq_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{gid}|{eid}",
                field="Employee ID",
                detail=f"Equity row {src_row} ({gid}) references Employee ID '{eid}' not present in roster.",
                rule_ref="Contract §9.3 (rule 7)",
                treatment="Row excluded from equity totals",
                owner="EQUITY",
                blocks_payroll=False,
                workbook_ref=eq_ref,
            )
        elif eq["reason"] == "Ambiguous ID":
            grant_unattributed_rows.setdefault(gid, []).append(eq)
        elif eq["reason"] == "Vesting before hire":
            grant_vest_before_rows.setdefault(gid, []).append(eq)
        elif eq["reason"] == "Cancelled":
            grant_cancelled_rows.setdefault(gid, []).append(eq)
        elif eq["reason"] == "Forfeited after termination":
            grant_forfeited_rows.setdefault(gid, []).append(eq)

        # Grant date before hire date (Warning, consolidated per grant)
        if eq.get("grant_before_hire") and eq["reason"] != "Cancelled":
            grant_hire_before_rows.setdefault(gid, []).append(eq)

        # Outlier units check (OUT)
        if eq_units_median and eq["units"] is not None and eq["units"] > eq_units_median * eq_units_factor:
            add_ex(
                family="OUT",
                code="OUT-EQ-UNITS",
                severity="Warning",
                category="Out of range",
                source_file=eq_file,
                source_sheet="",
                source_rows=[src_row],
                record=f"{gid}|row:{src_row}",
                field="Units",
                detail=f"Equity Units ({eq['units']}) exceed {eq_units_factor}x median ({eq_units_median}).",
                rule_ref="config/controls.yaml › review_thresholds",
                treatment="Review trigger only; calculation unchanged",
                owner="EQUITY",
                blocks_payroll=False,
                workbook_ref=eq_ref,
            )

    # Consolidated equity exceptions per grant
    for gid, rows in sorted(grant_unattributed_rows.items()):
        eid = rows[0]["employee_id"]
        val_usd = sum((r["value_usd"] or Decimal("0") for r in rows), Decimal("0"))
        add_ex(
            family="REF",
            code="REF-EQ-AMBIGUOUS",
            severity="Blocking",
            category="Duplicate",
            source_file=eq_file,
            source_sheet="",
            source_rows=[r["source_row"] for r in rows],
            record=f"{gid}|{eid}",
            field="Employee ID",
            detail=(
                f"Grant {gid} ({eid}) cannot be attributed to a single employee because "
                f"Employee ID '{eid}' is duplicated in the roster."
            ),
            rule_ref="Contract §9.3 (rule 8); Assumption A15",
            treatment="Included as unattributed equity; excluded from individual employee TDC",
            owner="EQUITY",
            blocks_payroll=False,
            evidence_amounts={
                f"equity.unattributed.{gid}": {
                    "amount": str(_q2(val_usd)),
                    "currency": rules.reporting_currency,
                    "label": f"Unattributed plan-year equity for {gid}",
                }
            },
            workbook_ref="Equity Detail",
            key_override=f"REF|equity|{gid}|Employee ID",
        )

    for gid, rows in sorted(grant_vest_before_rows.items()):
        eid = rows[0]["employee_id"]
        rk = rows[0].get("matched_row_key")
        val_usd = sum((r["value_usd"] or Decimal("0") for r in rows), Decimal("0"))
        add_ex(
            family="XFD",
            code="XFD-VEST-HIRE",
            severity="Blocking",
            category="Conflict",
            source_file=eq_file,
            source_sheet="",
            source_rows=[r["source_row"] for r in rows],
            record=f"{gid}|{eid}",
            field="Vesting Date",
            detail=(
                f"Grant {gid} for {eid} has {len(rows)} tranche(s) with Vesting Date "
                f"earlier than Hire Date ({rows[0].get('hire_date')})."
            ),
            rule_ref="Contract §9.3 (rule 9)",
            treatment="Tranche(s) excluded from annualized equity; Equity Admin review required",
            owner="EQUITY",
            blocks_payroll=False,
            scope="EQUITY",
            row_key=rk,
            evidence_amounts={
                f"equity.excluded_vest_before_hire.{gid}": {
                    "amount": str(_q2(val_usd)),
                    "currency": rules.reporting_currency,
                    "label": f"Excluded vesting-before-hire equity for {gid}",
                }
            },
            workbook_ref="Equity Detail",
            key_override=f"XFD|equity|{gid}|Vesting Date",
        )

    for gid, rows in sorted(grant_hire_before_rows.items()):
        eid = rows[0]["employee_id"]
        add_ex(
            family="XFD",
            code="XFD-GRANT-HIRE",
            severity="Warning",
            category="Conflict",
            source_file=eq_file,
            source_sheet="",
            source_rows=[r["source_row"] for r in rows],
            record=f"{gid}|{eid}",
            field="Grant Date",
            detail=(
                f"Grant {gid} for {eid} has Grant Date ({rows[0]['grant_date']}) "
                f"earlier than Hire Date ({rows[0].get('hire_date')})."
            ),
            rule_ref="Contract §10.1 (XFD)",
            treatment="Valid post-hire tranches calculated; confirm grant/hire date with Equity Admin",
            owner="EQUITY",
            blocks_payroll=False,
            workbook_ref="Equity Detail",
            key_override=f"XFD|equity|{gid}|Grant Date",
        )

    for gid, rows in sorted(grant_cancelled_rows.items()):
        eid = rows[0]["employee_id"]
        add_ex(
            family="DOM",
            code="APP-EXC",
            severity="Info",
            category="Policy",
            source_file=eq_file,
            source_sheet="",
            source_rows=[r["source_row"] for r in rows],
            record=f"{gid}|{eid}",
            field="Vesting Status",
            detail=f"Grant {gid} ({eid}) is Cancelled ({len(rows)} tranche(s)).",
            rule_ref="Contract §9.3 (rule 4)",
            treatment="Excluded from annualized equity",
            owner="EQUITY",
            blocks_payroll=False,
            workbook_ref="Equity Detail",
            key_override=f"DOM|equity|{gid}|Cancelled",
        )

    for gid, rows in sorted(grant_forfeited_rows.items()):
        eid = rows[0]["employee_id"]
        add_ex(
            family="DOM",
            code="APP-EXC",
            severity="Info",
            category="Policy",
            source_file=eq_file,
            source_sheet="",
            source_rows=[r["source_row"] for r in rows],
            record=f"{gid}|{eid}",
            field="Vesting Date",
            detail=f"Grant {gid} ({eid}) has {len(rows)} tranche(s) vesting after Termination Date.",
            rule_ref="Contract §9.3 (rule 10)",
            treatment="Forfeited after termination; excluded from annualized equity",
            owner="EQUITY",
            blocks_payroll=False,
            workbook_ref="Equity Detail",
            key_override=f"DOM|equity|{gid}|Forfeited",
        )

    # Stable sort and sequential ID assignment (EX-001 ...)
    raw_exceptions.sort(key=lambda e: (SEVERITY_RANK.get(e["severity"], 9), e["family"], e["key"]))
    for idx, ex in enumerate(raw_exceptions, start=1):
        ex["exception_id"] = f"EX-{idx:03d}"
        if not ex["workbook_ref"]:
            ex["workbook_ref"] = f"Exceptions!A{idx + 1}"

    return raw_exceptions


EXCEPTIONS_CSV_COLUMNS = [
    "Exception ID",
    "Key",
    "Family",
    "Code",
    "Severity",
    "Category",
    "Source File",
    "Source Sheet",
    "Source Rows",
    "Record",
    "Field",
    "Detail",
    "Rule Ref",
    "Treatment",
    "Owner",
    "Blocks Payroll",
    "Scope",
    "Workbook Ref",
]


def write_exceptions_csv(exceptions: list[dict[str, Any]], output_path: Path) -> None:
    """Write exceptions.csv without employee names."""
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(EXCEPTIONS_CSV_COLUMNS)
        for ex in exceptions:
            writer.writerow(
                [
                    ex["exception_id"],
                    ex["key"],
                    ex["family"],
                    ex["code"],
                    ex["severity"],
                    ex["category"],
                    ex["source_file"],
                    ex["source_sheet"],
                    ",".join(str(r) for r in ex["source_rows"]),
                    ex["record"],
                    ex["field"],
                    ex["detail"],
                    ex["rule_ref"],
                    ex["treatment"],
                    ex["owner"],
                    "Yes" if ex["blocks_payroll"] else "No",
                    ex["scope"],
                    ex["workbook_ref"],
                ]
            )
